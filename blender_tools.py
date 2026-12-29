"""Blender jobs and explicit versions. Not a sandbox; caller must obtain consent."""
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import workspace_ops
import arena_security

VIEWS = {'front', 'back', 'left', 'right', 'top', 'bottom',
         'front_left', 'front_right', 'back_left', 'back_right'}
LEVELS = {'solid', 'eevee', 'cycles'}
DEFAULT_RENDER_SETTINGS = {
    'preview': {
        'width': 512, 'height': 512, 'resolution_percentage': 100,
        'samples': 16, 'denoise': False, 'device': 'CPU', 'time_limit_seconds': 300,
    },
    'final': {
        'width': 1920, 'height': 1080, 'resolution_percentage': 100,
        'samples': 64, 'denoise': True, 'device': 'CPU', 'time_limit_seconds': 1800,
    },
}
_RENDER_SETTING_KEYS = {'width', 'height', 'resolution_percentage', 'samples',
                        'denoise', 'device', 'time_limit_seconds'}


def normalize_render_settings(value=None):
    """Validate module-owned render budgets; model tool arguments never set these."""
    if value is None:
        value = {}
    if not isinstance(value, dict) or set(value) - {'preview', 'final'}:
        raise ValueError('Ожидались отдельные настройки preview и final.')
    normalized = {}
    for mode in ('preview', 'final'):
        supplied = value.get(mode, {})
        if not isinstance(supplied, dict) or set(supplied) - _RENDER_SETTING_KEYS:
            raise ValueError(f'Некорректные настройки Blender {mode}.')
        settings = {**DEFAULT_RENDER_SETTINGS[mode], **supplied}
        dimension_min, dimension_max = ((128, 2048) if mode == 'preview' else (256, 8192))
        for key in ('width', 'height'):
            number = settings[key]
            if not isinstance(number, int) or isinstance(number, bool) or not dimension_min <= number <= dimension_max:
                raise ValueError(f'{mode}.{key} должен быть целым числом от {dimension_min} до {dimension_max}.')
        max_pixels = 4_194_304 if mode == 'preview' else 33_554_432
        if settings['width'] * settings['height'] > max_pixels:
            raise ValueError(f'Суммарное разрешение {mode} превышает безопасный предел.')
        for key, low, high in (('resolution_percentage', 10, 100), ('samples', 1, 4096),
                               ('time_limit_seconds', 15, 1800)):
            number = settings[key]
            if not isinstance(number, int) or isinstance(number, bool) or not low <= number <= high:
                raise ValueError(f'{mode}.{key} должен быть целым числом от {low} до {high}.')
        if not isinstance(settings['denoise'], bool):
            raise ValueError(f'{mode}.denoise должен быть логическим значением.')
        if not isinstance(settings['device'], str) or settings['device'] not in {'CPU', 'GPU'}:
            raise ValueError(f'{mode}.device должен быть CPU или GPU.')
        normalized[mode] = settings
    return normalized


def prepare(args, workspace: Path, executable: Path, render_settings=None):
    if not isinstance(args, dict):
        raise ValueError('Ожидался объект параметров Blender.')
    allowed = {'action', 'blend', 'code', 'version', 'level', 'views'}
    if set(args) - allowed:
        raise ValueError('Параметры качества и устройства задаются только в настройках модуля Blender.')
    action = args.get('action')
    if action not in ('python', 'render', 'final_render', 'inspect', 'snapshot', 'snapshot_packed', 'restore', 'versions'):
        raise ValueError('action должен быть python, render, final_render, inspect, snapshot, snapshot_packed, restore или versions')
    if action in ('python', 'render', 'final_render', 'inspect', 'snapshot_packed') and (
            not executable.is_absolute() or executable.name.lower() != 'blender.exe' or not executable.is_file()):
        raise ValueError('Blender не найден: заново выбери режим и укажи путь к blender.exe')
    if action == 'versions':
        return {'action': action, 'blend': None}
    if action == 'restore':
        version = args.get('version', '')
        if not isinstance(version, str) or not re.fullmatch(r'[0-9a-f]{32}', version):
            raise ValueError('укажи ID сохранённой версии из этого чата')
        return {'action': action, 'version': version, 'blend': None}
    blend = args.get('blend', '')
    if not isinstance(blend, str):
        raise ValueError('blend должен быть строкой')
    blend_path = None
    if blend.strip():
        blend_path = Path(blend).expanduser()
        if not blend_path.is_absolute():
            blend_path = workspace / blend_path
        blend_path = blend_path.resolve()
        if blend_path.suffix.lower() != '.blend' or not blend_path.is_file():
            raise ValueError('файл .blend не найден')
    if action == 'python':
        code = args.get('code', '')
        if not isinstance(code, str) or not code.strip() or len(code) > 12000:
            raise ValueError('нужен Python-код длиной до 12000 символов')
        return {'action': action, 'blend': blend_path, 'code': code}
    if not blend_path:
        raise ValueError('укажи существующий файл .blend')
    if action in ('inspect', 'snapshot', 'snapshot_packed'):
        return {'action': action, 'blend': blend_path}
    level = args.get('level', 'solid')
    if level not in LEVELS:
        raise ValueError('level: solid, eevee или cycles')
    settings = normalize_render_settings(render_settings)
    if action == 'final_render':
        if 'views' in args:
            raise ValueError('Финальный рендер использует только активную камеру сцены; ракурсы не задаются.')
        return {'action': action, 'blend': blend_path, 'level': level,
                'render_settings': settings['final']}
    raw_views = args.get('views', 'front,back,left,right,top')
    if not isinstance(raw_views, str):
        raise ValueError('views должен быть строкой с именами ракурсов через запятую')
    views = list(dict.fromkeys(x.strip().lower() for x in raw_views.split(',') if x.strip()))
    if any(view not in VIEWS for view in views) or len(views) > 10:
        raise ValueError('неизвестный ракурс; разрешены: ' + ', '.join(sorted(VIEWS)))
    return {'action': action, 'blend': blend_path, 'level': level, 'views': views,
            'render_settings': settings['preview']}


def _new_directory(workspace: Path, category: str):
    ident = uuid.uuid4().hex
    relative = category + '/' + ident
    root, parts = workspace_ops.workspace_relative_path(workspace, relative)
    path = root.joinpath(*parts)
    path.mkdir(parents=True, exist_ok=False)
    workspace_ops.workspace_relative_path(workspace, relative)
    return ident, path


def _remove_empty_scene_directory(scene_output: Path | None) -> None:
    if scene_output is None:
        return
    try:
        scene_output.parent.rmdir()
    except OSError:
        pass  # Keep partial files or any other content; never clean user data here.


def _copy_checked(source: Path, dest: Path, cancel, expected_hash=None):
    """Stream to a new file and remove it on errors; never overwrite an existing file."""
    digest = hashlib.sha256()
    before = source.stat()
    written = 0
    created = False
    try:
        with source.open('rb') as src, dest.open('xb') as dst:
            created = True
            while True:
                if cancel():
                    raise workspace_ops.WorkspaceCancelled()
                chunk = src.read(1024 * 1024)
                if not chunk:
                    break
                dst.write(chunk)
                digest.update(chunk)
                written += len(chunk)
        after = source.stat()
        if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns) or written != before.st_size:
            raise ValueError('файл изменился во время копирования; версия не сохранена')
        if expected_hash and digest.hexdigest() != expected_hash:
            raise ValueError('контрольная сумма версии не совпадает')
    except BaseException:
        if created:
            dest.unlink(missing_ok=True)
        raise
    return written, digest.hexdigest()


def snapshot(workspace: Path, source: Path, cancel):
    ident, directory = _new_directory(workspace, 'blender_versions')
    target = directory / 'snapshot.blend'
    size, digest = _copy_checked(source, target, cancel)
    info = {'id': ident, 'source': str(source), 'bytes': size, 'sha256': digest,
            'created_utc': datetime.now(timezone.utc).isoformat()}
    try:
        (directory / 'version.json').write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding='utf-8')
    except BaseException:
        target.unlink(missing_ok=True)
        raise
    return info


def restore(workspace: Path, version: str, cancel):
    relative = 'blender_versions/' + version + '/snapshot.blend'
    root, parts = workspace_ops.workspace_relative_path(workspace, relative)
    source = root.joinpath(*parts)
    meta_relative = 'blender_versions/' + version + '/version.json'
    root, parts = workspace_ops.workspace_relative_path(workspace, meta_relative)
    info = json.loads(root.joinpath(*parts).read_text(encoding='utf-8'))
    digest = info.get('sha256', '')
    if info.get('id') != version or not isinstance(digest, str) or not re.fullmatch(r'[0-9a-f]{64}', digest):
        raise ValueError('повреждён файл описания версии')
    _, directory = _new_directory(workspace, 'blender_restored')
    target = directory / 'restored.blend'
    _copy_checked(source, target, cancel, expected_hash=digest)
    return target


def list_versions(workspace: Path):
    root, parts = workspace_ops.workspace_relative_path(workspace, 'blender_versions')
    folder = root.joinpath(*parts)
    if not folder.exists():
        return 'Сохранённых версий Blender в этом чате пока нет.'
    items = []
    for entry in folder.iterdir():
        if not re.fullmatch(r'[0-9a-f]{32}', entry.name):
            continue
        try:
            relative = 'blender_versions/' + entry.name + '/version.json'
            meta_root, meta_parts = workspace_ops.workspace_relative_path(workspace, relative)
            info = json.loads(meta_root.joinpath(*meta_parts).read_text(encoding='utf-8'))
            check_root, check_parts = workspace_ops.workspace_relative_path(
                workspace, 'blender_versions/' + entry.name + '/snapshot.blend')
            if isinstance(info, dict) and info.get('id') == entry.name and check_root.joinpath(*check_parts).is_file():
                items.append(info)
        except (OSError, ValueError, TypeError):
            continue
    items.sort(key=lambda x: str(x.get('created_utc', '')), reverse=True)
    if not items:
        return 'Сохранённых версий Blender в этом чате пока нет.'
    lines = [f"{v['id']} | {str(v.get('created_utc', ''))[:40]} | {str(v.get('source', ''))[:160]} | {'упаковано' if v.get('packed_resources') else 'обычная копия'}" for v in items[:20]]
    if len(items) > 20:
        lines.append(f'Показаны 20 последних из {len(items)} версий.')
    return 'Версии Blender (новые сначала):\n' + '\n'.join(lines)


def execute(plan, workspace: Path, executable: Path, cancel, kill_tree, timeout=1800):
    workspace = workspace.resolve()
    action = plan['action']
    if action == 'versions':
        return list_versions(workspace)
    if action == 'snapshot':
        version = snapshot(workspace, plan['blend'], cancel)
        return f"Версия сохранена: {version['id']}\nФайл: {workspace / 'blender_versions' / version['id'] / 'snapshot.blend'}"
    if action == 'restore':
        target = restore(workspace, plan['version'], cancel)
        return f'Версия восстановлена в новую копию: {target}. Исходный файл не перезаписан.'
    version = None
    if action == 'python' and plan['blend']:
        # Save before executing user-approved arbitrary code; abort on copy failure.
        version = snapshot(workspace, plan['blend'], cancel)
    scene_output = None
    if action == 'python':
        _, scene_directory = _new_directory(workspace, 'blender_scenes')
        scene_output = scene_directory / 'scene.blend'
    prefix = (f"Версия до изменения: {version['id']}\n" if version else
              'Новая сцена: исходного .blend нет, резервная копия не требуется.\n'
              if action == 'python' else '')
    with tempfile.TemporaryDirectory(prefix='.blender_job_', dir=workspace) as tmp:
        tmp = Path(tmp)
        args = [str(executable), '--background', '--factory-startup', '--disable-autoexec']
        if plan['blend']:
            args.append(str(plan['blend']))
        args += ['--python-exit-code', '1']
        output = None
        if action == 'python':
            script = tmp / 'agent_script.py'
            script.write_text(plan['code'], encoding='utf-8')
            wrapper = tmp / 'agent_wrapper.py'
            wrapper.write_text(
                'import bpy\n'
                'from pathlib import Path\n'
                f'_LOKAI_USER_SCRIPT = {str(script)!r}\n'
                f'_LOKAI_SCENE_OUTPUT = {str(scene_output)!r}\n'
                '_lokai_scope = {"__name__": "__main__", "__file__": _LOKAI_USER_SCRIPT}\n'
                '_lokai_source = Path(_LOKAI_USER_SCRIPT).read_text(encoding="utf-8")\n'
                'exec(compile(_lokai_source, _LOKAI_USER_SCRIPT, "exec"), _lokai_scope, _lokai_scope)\n'
                '_lokai_saved = bpy.ops.wm.save_as_mainfile(filepath=_LOKAI_SCENE_OUTPUT, copy=True)\n'
                'if "FINISHED" not in _lokai_saved:\n'
                '    raise RuntimeError("saving the generated scene failed")\n',
                encoding='utf-8')
            args += ['--python', str(wrapper)]
        elif action == 'snapshot_packed':
            script = tmp / 'pack.py'
            packed = tmp / 'packed.blend'
            script.write_text("import bpy\n"
                "result = bpy.ops.file.pack_all()\n"
                "if 'FINISHED' not in result: raise RuntimeError('pack_all failed')\n"
                "result = bpy.ops.wm.save_as_mainfile(filepath=" + repr(str(packed)) +                 ", copy=True)\n"
                "if 'FINISHED' not in result: raise RuntimeError('save failed')\n", encoding='utf-8')
            args += ['--python', str(script)]
        elif action == 'inspect':
            _, output = _new_directory(workspace, 'blender_reports')
            args += ['--python', str(Path(__file__).resolve().with_name('blender_inspect.py')),
                     '--', json.dumps({'output': str(output)}, ensure_ascii=True)]
        elif action in {'render', 'final_render'}:
            _, output = _new_directory(workspace, 'blender_renders')
            script = Path(__file__).resolve().with_name('blender_render.py')
            config = {
                'action': action, 'level': plan['level'],
                'render_settings': plan['render_settings'],
                'output': str(output), 'temp': str(tmp),
            }
            if action == 'render':
                config['views'] = plan['views']
            args += ['--python', str(script), '--', json.dumps(config, ensure_ascii=True)]
            timeout = min(timeout, plan['render_settings']['time_limit_seconds'])
        log_path = tmp / 'blender.log'
        with log_path.open('w+b') as log:
            try:
                proc = subprocess.Popen(args, cwd=str(workspace), stdout=log, stderr=subprocess.STDOUT,
                                        env=arena_security.scrub_child_env(os.environ), start_new_session=(os.name != 'nt'))
            except OSError as exc:
                _remove_empty_scene_directory(scene_output)
                return prefix + f'Blender не запущен: {exc}'
            started = time.monotonic()
            try:
                while True:
                    try:
                        code = proc.wait(timeout=0.25)
                        break
                    except subprocess.TimeoutExpired:
                        if cancel():
                            kill_tree(proc)
                            proc.wait()
                            _remove_empty_scene_directory(scene_output)
                            stopped = ('Операция Blender отменена пользователем; новая версия сцены не сохранена.'
                                       if action == 'python' else
                                       'Операция Blender отменена пользователем; исходная сцена не сохранена.')
                            return prefix + stopped
                        if time.monotonic() - started > timeout:
                            kill_tree(proc)
                            proc.wait()
                            _remove_empty_scene_directory(scene_output)
                            return prefix + f'Лимит времени Blender ({timeout} с) превышен; процесс остановлен.'
            except BaseException:
                if proc.poll() is None:
                    kill_tree(proc)
                    proc.wait()
                _remove_empty_scene_directory(scene_output)
                raise
            log.flush()
            log.seek(0, os.SEEK_END)
            size = log.tell()
            log.seek(max(0, size - 24000))
            tail = log.read().decode('utf-8', 'replace')
        if action == 'snapshot_packed':
            if code != 0 or not packed.is_file() or packed.stat().st_size == 0:
                return f'Упакованная версия не сохранена: Blender завершился с кодом {code}.\n' + tail[-12000:]
            if cancel():
                raise workspace_ops.WorkspaceCancelled()
            version = snapshot(workspace, packed, cancel)
            # Record the original source, not the temporary packed file.
            version.update(source=str(plan['blend']), packed_resources=True)
            meta = workspace / 'blender_versions' / version['id'] / 'version.json'
            try:
                meta.write_text(json.dumps(version, ensure_ascii=False, indent=2), encoding='utf-8')
            except BaseException:
                meta.unlink(missing_ok=True)
                (meta.parent / 'snapshot.blend').unlink(missing_ok=True)
                raise
            return (f"Упакованная версия сохранена: {version['id']}\n"
                    f"Файл: {meta.parent / 'snapshot.blend'}\n"
                    'Blender упаковывает только поддерживаемые доступные ресурсы; проверь журнал и комплектность.\n' + tail[-12000:])
        if action == 'inspect' and code == 0:
            info = next((line[len('BLENDER_INFO_JSON='):] for line in tail.splitlines()
                         if line.startswith('BLENDER_INFO_JSON=')), '')
            report = output / 'scene.json'
            if not info or not report.is_file():
                return 'Ошибка: Blender не вернул данные сцены или отчёт.'
            return prefix + 'Данные сцены без рендера:\n' + info + f'\nПолный отчёт: {report}'
        if action == 'python' and (code != 0 or scene_output is None or not scene_output.is_file()):
            _remove_empty_scene_directory(scene_output)
        if action == 'python' and code == 0:
            if scene_output is not None and scene_output.is_file() and scene_output.stat().st_size > 0:
                result = prefix + f'Сцена сохранена в новый файл: {scene_output}\nexit_code=0\nBlender завершился с кодом 0.'
            else:
                result = prefix + f'Ошибка Blender: файл результата сцены не сохранён: {scene_output}\nexit_code=0'
        else:
            result = prefix + f'exit_code={code}\nBlender завершился с кодом {code}.'
        if output and action == 'render':
            atlas = output / 'atlas.png'
            result += f'\nАтлас: {atlas}' if code == 0 and atlas.is_file() else f'\nАтлас не создан. Папка: {output}'
            labels = output / 'atlas_labels.json'
            if code == 0 and labels.is_file():
                result += f'\nМетки камер и видов: {labels}'
        elif output and action == 'final_render':
            image = output / 'final.png'
            result += f'\nФинальный рендер с активной камеры сцены: {image}' if code == 0 and image.is_file() else f'\nФинальный рендер не создан. Папка: {output}'
        if code != 0:
            result = 'Ошибка Blender: ' + result
        return result + '\n' + tail[-12000:]
