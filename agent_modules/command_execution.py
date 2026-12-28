# Source section executed in agent.__dict__ by agent_modules.loader.
from __future__ import annotations

def _kill_command_tree(proc) -> None:
    """Остановить оболочку и её дочерние процессы (насколько позволяет ОС)."""
    try:
        if os.name == "nt":
            quiet_flags = ({"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}
                           if os.environ.get("AI_DESKTOP_WINDOWED") == "1" else {})
            result = subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                                    capture_output=True, text=True, timeout=10, **quiet_flags)
            if result.returncode != 0:
                proc.kill()
        else:
            os.killpg(proc.pid, signal.SIGKILL)
    except (OSError, subprocess.SubprocessError):
        try:
            proc.kill()
        except OSError:
            pass

def _run_live(command: str, env: dict, workspace_dir: Path | str | None = None):
    """Запускает команду и показывает её живой UTF-8 вывод. Возвращает CompletedProcess.
    При таймауте 300 с процесс убивается и поднимается TimeoutExpired."""
    global _WEB_CURRENT_COMMAND
    shell_command = command
    env = arena_security.scrub_child_env(env)
    if os.name == "nt":
        env = env.copy()
        env["PYTHONUTF8"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        # cmd.exe и его встроенные команды иначе выводят текст в OEM-кодировке,
        # а pipe ниже читает UTF-8. Переключаем кодовую страницу только у дочерней команды.
        shell_command = "chcp 65001 >nul & " + command
    workspace = Path(workspace_dir).expanduser().resolve() if workspace_dir else ensure_agent_workspace()
    workspace.mkdir(parents=True, exist_ok=True)
    proc = subprocess.Popen(shell_command, shell=True, cwd=str(workspace),
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            env=env, encoding="utf-8", errors="replace",
                            start_new_session=(os.name != "nt"),
                            creationflags=(getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.environ.get("AI_DESKTOP_WINDOWED") == "1" and os.name == "nt" else 0))
    if WEB_MODE:
        with _WEB_IO_LOCK:
            _WEB_CURRENT_COMMAND = proc
    out_lines: list = []
    err_lines: list = []
    recent: list = []
    lock = threading.Lock()
    LIVE_CMD["lines"] = []
    LIVE_CMD["on"] = True
    keys = _KeyWatch().start()

    def pump(stream, sink):
        for line in iter(stream.readline, ""):
            line = line.rstrip("\r\n")
            with lock:
                sink.append(line)
                LIVE_CMD["lines"].append(line)
                recent.append(line)
                del recent[:-LIVE_TAIL * 4]
            _ui_event("command_line", text=line)
        stream.close()

    threads = [threading.Thread(target=contextvars.copy_context().run, args=(pump, stream, sink), daemon=True)
               for stream, sink in ((proc.stdout, out_lines), (proc.stderr, err_lines))]
    for t in threads:
        t.start()
    started = time.perf_counter()
    web_cancel_sent = False
    try:
        while True:
            if (WEB_MODE and not web_cancel_sent
                    and (WEB_CANCEL_EVENT.is_set() or _restart_requested()) and proc.poll() is None):
                web_cancel_sent = True
                reason = "restart" if _restart_requested() else "user"
                _INTERRUPTED["flag"] = True
                _INTERRUPTED["reason"] = reason
                _kill_command_tree(proc)
            try:
                proc.wait(timeout=0.3)
                break
            except subprocess.TimeoutExpired:
                elapsed = time.perf_counter() - started
                if elapsed > 300:
                    _kill_command_tree(proc)
                    proc.wait()
                    raise subprocess.TimeoutExpired(command, 300, output="\n".join(out_lines),
                                                    stderr="\n".join(err_lines))
                with lock:
                    rows = list(recent)
                if PANEL.is_open():
                    PANEL.refresh()
                else:
                    LIVE_AREA.show(_live_rows(rows, f"▶ выполняется: {elapsed:.0f} с"))
    finally:
        keys.stop()
        PANEL.close_panel()
        LIVE_CMD["on"] = False
        LIVE_CMD["lines"] = []
        LIVE_AREA.clear()
        if WEB_MODE:
            with _WEB_IO_LOCK:
                if _WEB_CURRENT_COMMAND is proc:
                    _WEB_CURRENT_COMMAND = None
        for t in threads:
            t.join(timeout=1)
    return subprocess.CompletedProcess(command, proc.returncode, "\n".join(out_lines), "\n".join(err_lines))

def tool_run_command(command: str, yolo: bool, file_changes_out: list | None = None,
                     workspace_dir: Path | str | None = None) -> str:
    workspace = Path(workspace_dir).expanduser().resolve() if workspace_dir else ensure_agent_workspace()
    workspace.mkdir(parents=True, exist_ok=True)
    print(f"\n[ТЕРМИНАЛ] Модель хочет выполнить:\n  {command}")
    verdict, an, why = permission_decision(command, workspace)
    if verdict == "deny":
        print(_paint(f"{_status_icon(False)} Запрещено правилом: {why}", "31"), flush=True)
        return (f"ЗАПРЕЩЕНО правилом безопасности ({why}). Команда не выполнена и не будет выполнена "
                "даже в режиме --yolo. Предложи безопасную альтернативу текстом.")
    if ((verdict == "ask" and (not yolo or an.get("safe_workspace_action")))
            or an.get("external_write_requires_once") or an.get("external_read_requires_once")):
        permission = ask_permission(command, an, why)
        if permission in ("timed_out", "timeout"):
            return _permission_timeout_result("Команда")
        if permission == "cancelled":
            return "Запрос подтверждения остановлен. Команда НЕ выполнена."
        if permission == "unavailable":
            return "Нет доступного ввода для подтверждения; пользователь не ответил, команда НЕ выполнена. Попробуй другой безопасный путь."
        if permission != "allowed":
            _print_command_rejected()
            return "Пользователь ОТКЛОНИЛ выполнение команды. Не настаивай, предложи альтернативу текстом."
    if WEB_MODE and (WEB_CANCEL_EVENT.is_set() or _restart_requested()):
        return "Ход остановлен; команда НЕ выполнена."
    snapshot_id = ""
    klass = an.get("klass", "")
    safe_action = an.get("safe_workspace_action")
    track_ui_changes = file_changes_out is not None and (
        klass == "write" or bool(safe_action) or (klass == "exec" and bool(UI_WRITE_HINT_RE.search(command)))
    )
    snapshot_class = "write" if safe_action or (track_ui_changes and klass == "exec") else klass
    try:
        if safe_action:
            root, path_parts = workspace_ops.workspace_relative_path(workspace, safe_action["path"])
            snap_note = _snapshot_before(command, snapshot_class, workspace,
                                         targets=[(root.joinpath(*path_parts), True)])
        else:
            snap_note = _snapshot_before(command, snapshot_class, workspace)
        if track_ui_changes:
            match = re.search(r"снимок (\d+):", snap_note)
            if match:
                snapshot_id = match.group(1)
    except Exception as e:  # noqa: BLE001
        snap_note = f"откат недоступен: {e}"

    def collect_file_changes():
        if file_changes_out is None or not snapshot_id or WEB_CANCEL_EVENT.is_set() or _restart_requested():
            return
        try:
            file_changes_out.extend(_ui_file_changes_from_snapshot(snapshot_id, workspace))
        except Exception:  # noqa: BLE001 - previews must never affect command completion
            pass

    if snap_note:
        print(_paint(f"[откат] {snap_note}", "90"), flush=True)
    if safe_action:
        # Revalidate the destination and perform the narrow action internally;
        # the model's command string is never handed to a shell in this branch.
        started = time.perf_counter()
        print("[файл] Простая операция внутри папки чата, без запуска оболочки.", flush=True)
        try:
            message = _perform_workspace_action(safe_action, workspace)
        except workspace_ops.WorkspaceCancelled:
            return "Операция остановлена; файл НЕ изменён."
        except (workspace_ops.WorkspaceError, _PublicFetchError, OSError, ValueError) as exc:
            _print_command_status(False, time.perf_counter() - started, str(exc), error_label="операция файла")
            return f"exit_code=1\nОперация не выполнена: {exc}"
        _print_command_status(True, time.perf_counter() - started, message)
        collect_file_changes()
        return f"exit_code=0\n{message}"
    # Папка Python агента первой в PATH: команда "python" в терминале работает,
    # даже если системного Python в машине нет (портативная установка).
    env = arena_security.scrub_child_env(os.environ)
    env["PATH"] = str(Path(sys.executable).resolve().parent) + os.pathsep + env.get("PATH", "")
    env["AGENT_WORKSPACE_DIR"] = str(AGENT_WORKSPACE_DIR)
    env["AGENT_CHAT_WORKSPACE_DIR"] = str(workspace)
    started = time.perf_counter()
    try:
        r = _run_live(command, env, workspace)
        elapsed = time.perf_counter() - started
        out = (r.stdout or "") + (("\n[stderr]\n" + r.stderr) if r.stderr else "")
        _print_command_status(
            r.returncode == 0,
            elapsed,
            out,
            exit_code=(r.returncode if r.returncode != 0 else None),
        )
        body = f"exit_code={r.returncode}\n{out.strip() or '(без вывода)'}"
        collect_file_changes()
        return body
    except subprocess.TimeoutExpired as e:
        elapsed = time.perf_counter() - started
        out = _as_text(e.stdout) + (("\n[stderr]\n" + _as_text(e.stderr)) if e.stderr else "")
        _print_command_status(False, elapsed, out, error_label="таймаут 300 с")
        collect_file_changes()
        return "Команда не уложилась в 300 секунд и была остановлена."
    except Exception as e:  # noqa: BLE001
        elapsed = time.perf_counter() - started
        _print_command_status(False, elapsed, str(e), error_label=type(e).__name__)
        collect_file_changes()
        return f"Ошибка выполнения: {e}"

def _detect_test_cmd(base: Path):
    py = f'"{sys.executable}" -m pytest -q'
    if ((base / "pytest.ini").exists() or (base / "tests").is_dir()
            or any(base.glob("test_*.py"))
            or ((base / "pyproject.toml").exists() and "[tool.pytest" in (base / "pyproject.toml").read_text(encoding="utf-8", errors="replace"))):
        return py
    pkg = base / "package.json"
    if pkg.exists():
        try:
            scripts = json.loads(pkg.read_text(encoding="utf-8")).get("scripts", {})
            if scripts.get("test") and "no test specified" not in scripts["test"]:
                return "npm test"
        except (OSError, ValueError):
            pass
    if (base / "Cargo.toml").exists():
        return "cargo test"
    if (base / "go.mod").exists():
        return "go test ./..."
    mk = base / "Makefile"
    if mk.exists() and re.search(r"(?m)^test\s*:", mk.read_text(encoding="utf-8", errors="replace")):
        return "make test"
    return None

def tool_run_tests(path: str = "", yolo: bool = False,
                   workspace_dir: Path | str | None = None) -> str:
    workspace = Path(workspace_dir).expanduser().resolve() if workspace_dir else ensure_agent_workspace()
    workspace.mkdir(parents=True, exist_ok=True)
    raw_path = path.strip().strip('"')
    base = Path(raw_path).expanduser() if raw_path else workspace
    if not base.is_absolute():
        base = workspace / base
    if base.is_file():
        base = base.parent
    if not base.is_dir():
        return f"Папка не найдена: {base}. Укажи путь проекта."
    base = base.resolve()
    cmd = _detect_test_cmd(base)
    if not cmd:
        return ("Не нашёл, как запускать тесты: нет pytest.ini/tests, package.json со scripts.test, "
                "Cargo.toml, go.mod или Makefile с целью test. Запусти тесты вручную через run_command.")
    print(f"\n[ТЕСТЫ] {base}: {cmd}")
    verdict, an, why = permission_decision(cmd, workspace)
    if not _path_is_within_workspace(base, workspace):
        an["external_write_requires_once"] = True
        an["external_write_targets"] = list(dict.fromkeys(
            [str(base)] + an.get("external_write_targets", [])
        ))[:12]
        why = "папка тестов вне рабочей папки; запуск тестов требует отдельного подтверждения"
    if verdict == "deny":
        return f"ЗАПРЕЩЕНО правилом безопасности ({why}). Тесты не запущены."
    if (not yolo and verdict == "ask") or an.get("external_write_requires_once"):
        permission = ask_permission(cmd, an, why)
        if permission in ("timed_out", "timeout"):
            return _permission_timeout_result("Запуск тестов")
        if permission == "cancelled":
            return "Запрос подтверждения остановлен. Тесты НЕ запущены."
        if permission == "unavailable":
            return "Нет доступного ввода для подтверждения; пользователь не ответил, тесты НЕ запущены."
        if permission != "allowed":
            _print_command_rejected()
            return "Пользователь ОТКЛОНИЛ запуск тестов."
    if WEB_MODE and (WEB_CANCEL_EVENT.is_set() or _restart_requested()):
        return "Ход остановлен; тесты НЕ запущены."
    env = arena_security.scrub_child_env(os.environ)
    env["PATH"] = str(Path(sys.executable).resolve().parent) + os.pathsep + env.get("PATH", "")
    env["AGENT_WORKSPACE_DIR"] = str(AGENT_WORKSPACE_DIR)
    env["AGENT_CHAT_WORKSPACE_DIR"] = str(workspace)
    started = time.perf_counter()
    try:
        r = subprocess.run(cmd, shell=True, cwd=str(base), env=env, capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=TEST_TIMEOUT,
                           creationflags=(getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.environ.get("AI_DESKTOP_WINDOWED") == "1" and os.name == "nt" else 0))
    except subprocess.TimeoutExpired:
        _print_command_status(False, time.perf_counter() - started, "", error_label="таймаут тестов")
        return f"ТЕСТЫ НЕ ЗАВЕРШИЛИСЬ за {TEST_TIMEOUT} с. Считать их пройденными НЕЛЬЗЯ."
    elapsed = time.perf_counter() - started
    out = (r.stdout or "") + (("\n[stderr]\n" + r.stderr) if r.stderr else "")
    _print_command_status(r.returncode == 0, elapsed, out,
                          exit_code=(r.returncode if r.returncode != 0 else None))
    tail = "\n".join(out.strip().splitlines()[-40:]) or "(без вывода)"
    if r.returncode == 0:
        head = "ТЕСТЫ ПРОШЛИ (код 0)."
    else:
        head = (f"ТЕСТЫ УПАЛИ (код {r.returncode}). Говорить «готово» НЕЛЬЗЯ: "
                "найди причину по выводу и исправь.")
    return f"{head}\nКоманда: {cmd}\n{tail}"

