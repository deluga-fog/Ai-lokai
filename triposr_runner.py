#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Managed TripoSR launcher for the Windows agent and local model weights.

This standard-library wrapper keeps long inference jobs outside the agent's
300-second shell-command limit. It invokes the official TripoSR run.py with the
local config.yaml/model.ckpt folder and stores job state/logs under 3d_output/.
"""
from __future__ import annotations

import argparse
import ctypes
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DEFAULT_MODEL_DIR = ROOT / "models" / "TripoSR"
DEFAULT_REPO_DIR = ROOT / "tools" / "TripoSR"
OUTPUT_ROOT = ROOT / "3d_output"
JOBS_ROOT = OUTPUT_ROOT / "jobs"
MAX_STATUS_WAIT = 240  # stays below the agent's unchanged 300-second command limit
TERMINAL_STATES = {"succeeded", "failed", "cancelled"}
JOB_ID_RE = re.compile(r"^[0-9a-f]{32}$")


def _configure_stdio_utf8() -> None:
    """Keep help/errors readable in Windows consoles and in the agent's UTF-8 pipes."""
    os.environ["PYTHONUTF8"] = "1"
    os.environ["PYTHONIOENCODING"] = "utf-8"
    for stream_name in ("stdout", "stderr"):
        stream = getattr(sys, stream_name, None)
        try:
            if stream is not None and hasattr(stream, "reconfigure"):
                stream.reconfigure(encoding="utf-8", errors="replace")
        except (OSError, ValueError):
            pass


_configure_stdio_utf8()


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _path(value: str | os.PathLike[str]) -> Path:
    text = os.path.expandvars(os.path.expanduser(str(value).strip().strip('"')))
    result = Path(text)
    if not result.is_absolute():
        result = Path.cwd() / result
    return result.resolve()


def _job_dir(job_id: str) -> Path:
    if not JOB_ID_RE.fullmatch(job_id or ""):
        raise ValueError("некорректный job_id; нужен полный идентификатор из команды start")
    return JOBS_ROOT / job_id


def _state_path(job_id: str) -> Path:
    return _job_dir(job_id) / "job.json"


def _read_state(job_id: str) -> dict:
    path = _state_path(job_id)
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ValueError(f"задание {job_id} не найдено: {path}") from exc
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"не удалось прочитать состояние {job_id}: {exc}") from exc
    if not isinstance(state, dict) or state.get("job_id") != job_id:
        raise ValueError(f"повреждён файл состояния задания {job_id}")
    return state


def _write_state(job_id: str, **updates) -> dict:
    path = _state_path(job_id)
    state = _read_state(job_id)
    state.update(updates)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    return state


def _candidate_python_paths(repo_dir: Path) -> list[Path]:
    if os.name == "nt":
        return [
            repo_dir / ".venv" / "Scripts" / "python.exe",
            repo_dir / "venv" / "Scripts" / "python.exe",
            ROOT / "triposr_venv" / "Scripts" / "python.exe",
        ]
    return [
        repo_dir / ".venv" / "bin" / "python",
        repo_dir / "venv" / "bin" / "python",
        ROOT / "triposr_venv" / "bin" / "python",
    ]


def _select_python(explicit: str | None, repo_dir: Path) -> Path:
    value = explicit or os.environ.get("TRIPOSR_PYTHON", "").strip()
    if value:
        expanded = os.path.expandvars(os.path.expanduser(value.strip().strip('"')))
        candidate = Path(expanded)
        if candidate.is_file():
            return candidate.resolve()
        found = shutil.which(expanded)
        if found:
            return Path(found).resolve()
        raise ValueError(f"Python для TripoSR не найден: {expanded}; настрой TRIPOSR_PYTHON или --python")
    for candidate in _candidate_python_paths(repo_dir):
        if candidate.is_file():
            return candidate.resolve()
    current = Path(sys.executable).resolve()
    if current.is_file():
        return current
    raise ValueError("не удалось определить Python для TripoSR")


def _find_repo(explicit: str | None, model_dir: Path) -> Path:
    configured = explicit or os.environ.get("TRIPOSR_REPO_DIR", "").strip()
    if configured:
        return _path(configured)
    candidates = [
        DEFAULT_REPO_DIR,
        ROOT / "TripoSR",
        ROOT / "third_party" / "TripoSR",
        model_dir,
    ]
    for candidate in candidates:
        if (candidate / "run.py").is_file() and (candidate / "tsr" / "system.py").is_file():
            return candidate.resolve()
    return DEFAULT_REPO_DIR.resolve()


def _safe_stem(text: str) -> str:
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", text).strip("._-")
    return (stem[:64] or "image")


def _validate_options(args: argparse.Namespace) -> None:
    if args.chunk_size < 0:
        raise ValueError("--chunk-size должен быть 0 или положительным числом")
    if not 32 <= args.mc_resolution <= 1024:
        raise ValueError("--mc-resolution должен быть от 32 до 1024")
    if args.bake_texture and not 128 <= args.texture_resolution <= 8192:
        raise ValueError("--texture-resolution должен быть от 128 до 8192")


def _validate_local_inputs(args: argparse.Namespace) -> tuple[Path, Path, Path, Path]:
    image = _path(args.image)
    model_dir = _path(args.model_dir or os.environ.get("TRIPOSR_MODEL_DIR", str(DEFAULT_MODEL_DIR)))
    repo_dir = _find_repo(args.repo_dir, model_dir)
    python_path = _select_python(args.python, repo_dir)

    if not image.is_file() or image.stat().st_size <= 0:
        raise ValueError(f"входное изображение не найдено или пустое: {image}")
    for name in ("config.yaml", "model.ckpt"):
        model_file = model_dir / name
        if not model_file.is_file() or model_file.stat().st_size <= 0:
            raise ValueError(f"не найден локальный файл модели или он пустой: {model_file}")
    if not (repo_dir / "run.py").is_file() or not (repo_dir / "tsr" / "system.py").is_file():
        raise ValueError(
            "не найден официальный код TripoSR (нужны run.py и tsr/system.py) в "
            f"{repo_dir}; веса в {model_dir} не содержат исходный код"
        )
    if not python_path.is_file():
        raise ValueError(f"Python для TripoSR не найден: {python_path}")
    return image, model_dir, repo_dir, python_path


def _build_run_command(state: dict) -> list[str]:
    command = [
        state["python"],
        state["run_script"],
        state["image"],
        "--pretrained-model-name-or-path",
        state["model_dir"],
        "--device",
        state["device"],
        "--chunk-size",
        str(state["chunk_size"]),
        "--mc-resolution",
        str(state["mc_resolution"]),
        "--output-dir",
        state["output_dir"],
        "--model-save-format",
        state["format"],
    ]
    if not state["remove_bg"]:
        # TripoSR's default rembg session may fetch its own weights on first use.
        command.append("--no-remove-bg")
    if state["render"]:
        command.append("--render")
    if state["bake_texture"]:
        command += ["--bake-texture", "--texture-resolution", str(state["texture_resolution"])]
    return command


def _offline_environment() -> dict[str, str]:
    env = os.environ.copy()
    # The model path is local; fail closed rather than letting Hugging Face download a fallback.
    env["HF_HUB_OFFLINE"] = "1"
    env["TRANSFORMERS_OFFLINE"] = "1"
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def start_job(args: argparse.Namespace) -> int:
    _validate_options(args)
    image, model_dir, repo_dir, python_path = _validate_local_inputs(args)
    job_id = uuid.uuid4().hex
    job_dir = _job_dir(job_id)
    log_path = job_dir / "run.log"

    if args.output_dir:
        output_dir = _path(args.output_dir)
    else:
        output_dir = OUTPUT_ROOT / "models" / f"{_safe_stem(image.stem)}_{job_id[:8]}"
    mesh_path = output_dir / "0" / f"mesh.{args.format}"
    if output_dir.exists() and any(output_dir.iterdir()):
        raise ValueError(f"папка результата должна быть пустой, чтобы не перезаписать файлы: {output_dir}")
    output_dir.mkdir(parents=True, exist_ok=True)
    # Official run.py creates output_dir/0 only on the background-removal branch.
    # Create it here as well so --no-remove-bg can export mesh.glb/mesh.obj safely.
    (output_dir / "0").mkdir(parents=True, exist_ok=True)
    job_dir.mkdir(parents=True, exist_ok=False)

    device = "cuda:0" if args.device == "auto" else args.device
    state = {
        "schema_version": 1,
        "job_id": job_id,
        "status": "queued",
        "created_at": _utc_now(),
        "started_at": None,
        "finished_at": None,
        "message": "Задание поставлено в очередь.",
        "worker_pid": 0,
        "run_pid": 0,
        "return_code": None,
        "image": str(image),
        "model_dir": str(model_dir),
        "repo_dir": str(repo_dir),
        "run_script": str(repo_dir / "run.py"),
        "python": str(python_path),
        "output_dir": str(output_dir.resolve()),
        "mesh_path": str(mesh_path.resolve()),
        "log_path": str(log_path.resolve()),
        "format": args.format,
        "device": device,
        "chunk_size": args.chunk_size,
        "mc_resolution": args.mc_resolution,
        "remove_bg": bool(args.remove_bg),
        "render": bool(args.render),
        "bake_texture": bool(args.bake_texture),
        "texture_resolution": args.texture_resolution,
    }
    state["command"] = _build_run_command(state)
    _state_path(job_id).write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    log_path.write_text("", encoding="utf-8")

    worker_command = [str(python_path), str(Path(__file__).resolve()), "_worker", "--job-id", job_id]
    popen_options = {
        "cwd": str(ROOT),
        "stdin": subprocess.DEVNULL,
        "env": _offline_environment(),
        "close_fds": True,
    }
    if os.name == "nt":
        popen_options["creationflags"] = (
            getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
        )
    else:
        popen_options["start_new_session"] = True

    try:
        with log_path.open("a", encoding="utf-8", errors="replace") as log_file:
            proc = subprocess.Popen(worker_command, stdout=log_file, stderr=subprocess.STDOUT, **popen_options)
    except OSError as exc:
        _write_state(job_id, status="failed", finished_at=_utc_now(), message=f"Не удалось запустить worker: {exc}")
        print(f"Не удалось запустить TripoSR worker: {exc}", file=sys.stderr)
        return 1

    # The worker may already have updated status; merge instead of overwriting it.
    current = _read_state(job_id)
    if not current.get("worker_pid"):
        _write_state(job_id, worker_pid=proc.pid)
    print(f"TripoSR job_id={job_id}")
    print(f"Статус: {_read_state(job_id).get('status', 'queued')}")
    print(f"Модель: {model_dir} (локальные config.yaml и model.ckpt)")
    print(f"Результат: {mesh_path.resolve()}")
    print(f"Лог: {log_path.resolve()}")
    if args.remove_bg:
        print("Предупреждение: --remove-bg включает rembg; при первом запуске он может отдельно загрузить веса удаления фона.")
    else:
        print("Удаление фона выключено; запуск не просит TripoSR/rembg скачивать дополнительные веса.")
    print("Inference выполняется отдельным процессом; опрос: status <job_id> --wait 240; остановка: stop <job_id>.")
    return 0


def _worker(job_id: str) -> int:
    state = _read_state(job_id)
    _write_state(job_id, status="running", started_at=_utc_now(), worker_pid=os.getpid(),
                 message="TripoSR выполняет inference.")
    log_path = Path(state["log_path"])
    run_process = None
    try:
        with log_path.open("a", encoding="utf-8", errors="replace") as log_file:
            log_file.write(f"\n[TripoSR] Запуск: {_utc_now()}\n")
            log_file.write("[TripoSR] Команда: " + subprocess.list2cmdline(state["command"]) + "\n")
            log_file.flush()
            run_process = subprocess.Popen(
                state["command"],
                cwd=state["repo_dir"],
                stdin=subprocess.DEVNULL,
                stdout=log_file,
                stderr=subprocess.STDOUT,
                env=_offline_environment(),
                close_fds=True,
            )
            _write_state(job_id, run_pid=run_process.pid)
            return_code = run_process.wait()
        mesh = Path(state["mesh_path"])
        if return_code == 0 and mesh.is_file() and mesh.stat().st_size > 0:
            status = "succeeded"
            message = f"3D-модель создана: {mesh}"
        elif return_code == 0:
            status = "failed"
            message = f"TripoSR завершился без ошибки, но mesh не найден: {mesh}"
        else:
            status = "failed"
            message = f"TripoSR завершился с кодом {return_code}; подробности в run.log"
        _write_state(job_id, status=status, finished_at=_utc_now(), return_code=return_code, message=message)
        return 0 if status == "succeeded" else 1
    except Exception as exc:  # worker records failures for the status command
        _write_state(job_id, status="failed", finished_at=_utc_now(),
                     return_code=(run_process.returncode if run_process else None),
                     message=f"Ошибка worker: {type(exc).__name__}: {exc}")
        try:
            with log_path.open("a", encoding="utf-8", errors="replace") as log_file:
                log_file.write(f"\n[worker error] {type(exc).__name__}: {exc}\n")
        except OSError:
            pass
        return 1


def _process_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        try:
            kernel32 = ctypes.windll.kernel32
            kernel32.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
            kernel32.OpenProcess.restype = ctypes.c_void_p
            kernel32.GetExitCodeProcess.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]
            kernel32.GetExitCodeProcess.restype = ctypes.c_int
            kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
            handle = kernel32.OpenProcess(0x1000, False, pid)
            if not handle:
                return False
            code = ctypes.c_ulong()
            ok = kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
            kernel32.CloseHandle(handle)
            return bool(ok and code.value == 259)
        except Exception:
            try:
                result = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"],
                                        capture_output=True, text=True, timeout=5)
                return str(pid) in result.stdout
            except Exception:
                return False
    try:
        os.kill(pid, 0)
        stat = Path(f"/proc/{pid}/stat")
        if stat.exists():
            try:
                if stat.read_text(encoding="ascii").split()[2] == "Z":
                    return False
            except (OSError, IndexError):
                pass
        return True
    except OSError:
        return False


def _refresh_stale_state(job_id: str) -> dict:
    state = _read_state(job_id)
    if state.get("status") in {"queued", "running", "stopping"}:
        pid = int(state.get("worker_pid") or 0)
        if pid and not _process_alive(pid):
            if state.get("status") == "stopping":
                new_status = "cancelled"
                message = "Worker остановлен."
            else:
                new_status = "failed"
                message = "Worker завершился без итогового состояния; смотри run.log."
            state = _write_state(job_id, status=new_status, finished_at=_utc_now(), message=message)
    return state


def _tail_log(path: Path, lines: int) -> list[str]:
    if lines <= 0:
        return []
    try:
        content = path.read_text(encoding="utf-8", errors="replace").splitlines()
        return content[-lines:]
    except OSError:
        return []


def status_job(args: argparse.Namespace) -> int:
    if not 0 <= args.wait <= MAX_STATUS_WAIT:
        raise ValueError(f"--wait должен быть от 0 до {MAX_STATUS_WAIT} секунд")
    if not 0 <= args.tail <= 200:
        raise ValueError("--tail должен быть от 0 до 200 строк")
    started = time.monotonic()
    next_note = 15
    state = _refresh_stale_state(args.job_id)
    while args.wait and state.get("status") not in TERMINAL_STATES:
        elapsed = time.monotonic() - started
        if elapsed >= args.wait:
            break
        if elapsed >= next_note:
            print(f"Задание {args.job_id} ещё выполняется ({int(elapsed)} с).", flush=True)
            next_note += 15
        time.sleep(min(1.0, max(0.05, args.wait - elapsed)))
        state = _refresh_stale_state(args.job_id)
    state = _refresh_stale_state(args.job_id)
    print(f"job_id={args.job_id}")
    print(f"status={state.get('status', 'unknown')}")
    print(f"message={state.get('message', '')}")
    print(f"mesh={state.get('mesh_path', '')}")
    print(f"log={state.get('log_path', '')}")
    if state.get("return_code") is not None:
        print(f"return_code={state['return_code']}")
    if state.get("status") not in TERMINAL_STATES:
        print(f"Опрос окончен; задание остаётся запущенным. Можно повторить status {args.job_id} --wait 240.")
    tail = _tail_log(Path(state.get("log_path", "")), args.tail)
    if tail:
        print("--- последние строки run.log ---")
        print("\n".join(tail))
    return 0 if state.get("status") in {"succeeded", "queued", "running", "stopping"} else 1


def stop_job(job_id: str) -> int:
    state = _refresh_stale_state(job_id)
    if state.get("status") in TERMINAL_STATES:
        print(f"Задание {job_id} уже завершено: {state.get('status')}")
        return 0
    pid = int(state.get("worker_pid") or 0)
    if pid <= 0:
        raise ValueError("у задания ещё нет worker_pid; повтори status через пару секунд")
    _write_state(job_id, status="stopping", message="Получена команда остановки.")
    if not _process_alive(pid):
        state = _refresh_stale_state(job_id)
        print(f"Задание {job_id}: {state.get('status')} — {state.get('message', '')}")
        return 0
    if os.name == "nt":
        try:
            result = subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"],
                                    capture_output=True, text=True, timeout=15)
            if result.returncode != 0 and _process_alive(pid):
                _write_state(job_id, status="running", message="Не удалось остановить worker.")
                print((result.stderr or result.stdout or "taskkill завершился с ошибкой").strip(), file=sys.stderr)
                return 1
        except (OSError, subprocess.TimeoutExpired) as exc:
            _write_state(job_id, status="running", message=f"Не удалось остановить worker: {exc}")
            print(f"Не удалось остановить worker: {exc}", file=sys.stderr)
            return 1
    else:
        try:
            os.killpg(pid, signal.SIGTERM)
        except OSError as exc:
            if _process_alive(pid):
                _write_state(job_id, status="running", message=f"Не удалось остановить worker: {exc}")
                raise ValueError(f"не удалось остановить worker PID {pid}: {exc}") from exc
        deadline = time.monotonic() + 5
        while _process_alive(pid) and time.monotonic() < deadline:
            time.sleep(0.2)
        if _process_alive(pid):
            try:
                os.killpg(pid, signal.SIGKILL)
            except OSError:
                pass
    _write_state(job_id, status="cancelled", finished_at=_utc_now(), message="Задание остановлено пользователем.")
    print(f"Задание {job_id} остановлено. Частичные файлы оставлены в {state.get('output_dir', '')}.")
    return 0


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Локальный TripoSR runner: start/status/stop для долгой 3D-реконструкции."
    )
    sub = parser.add_subparsers(dest="action", required=True)

    start = sub.add_parser("start", help="проверить локальные файлы и запустить inference в фоне")
    start.add_argument("--image", "--input", dest="image", required=True, help="локальный путь к одному изображению")
    start.add_argument("--model-dir", default=None, help=f"папка с config.yaml и model.ckpt (по умолчанию {DEFAULT_MODEL_DIR})")
    start.add_argument("--repo-dir", default=None, help=f"папка официального TripoSR с run.py (по умолчанию {DEFAULT_REPO_DIR})")
    start.add_argument("--python", default=None, help="Python TripoSR-окружения; также читается TRIPOSR_PYTHON")
    start.add_argument("--output-dir", default=None, help="пустая папка для результата; иначе создаётся уникальная в 3d_output/models")
    start.add_argument("--format", choices=("glb", "obj"), default="glb", help="формат меша; по умолчанию GLB")
    start.add_argument("--device", choices=("auto", "cuda:0", "cpu"), default="auto", help="auto выбирает CUDA, если доступна; официальный run.py иначе переключится на CPU")
    start.add_argument("--chunk-size", type=int, default=8192, help="меньше = меньше VRAM, но медленнее; 0 выключает chunking")
    start.add_argument("--mc-resolution", type=int, default=256, help="разрешение marching cubes, 32..1024")
    start.add_argument("--remove-bg", action="store_true", help="включить rembg; при первом запуске он может загрузить отдельные веса")
    start.add_argument("--render", action="store_true", help="дополнительно сохранить turntable-видео")
    start.add_argument("--bake-texture", action="store_true", help="запечь UV-текстуру вместо vertex colors")
    start.add_argument("--texture-resolution", type=int, default=2048, help="разрешение атласа при --bake-texture")

    status = sub.add_parser("status", help="показать состояние/лог задания")
    status.add_argument("job_id")
    status.add_argument("--wait", type=int, default=0, help=f"ждать до N секунд (максимум {MAX_STATUS_WAIT}, чтобы не менять таймаут shell-команд)")
    status.add_argument("--tail", type=int, default=24, help="показать последние строки лога, 0..200")

    stop = sub.add_parser("stop", help="остановить только worker, принадлежащий этому job_id")
    stop.add_argument("job_id")

    return parser


def main(argv: list[str] | None = None) -> int:
    actual_argv = list(sys.argv[1:] if argv is None else argv)
    if actual_argv and actual_argv[0] == "_worker":
        worker_parser = argparse.ArgumentParser(add_help=False)
        worker_parser.add_argument("--job-id", required=True)
        try:
            worker_args = worker_parser.parse_args(actual_argv[1:])
            return _worker(worker_args.job_id)
        except (ValueError, OSError) as exc:
            print(f"Ошибка worker: {exc}", file=sys.stderr)
            return 2

    parser = _build_parser()
    args = parser.parse_args(actual_argv)
    try:
        if args.action == "start":
            return start_job(args)
        if args.action == "status":
            return status_job(args)
        if args.action == "stop":
            return stop_job(args.job_id)
        parser.error("неизвестная команда")
    except (ValueError, OSError) as exc:
        print(f"Ошибка: {exc}", file=sys.stderr)
        return 2
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
