# -*- coding: utf-8 -*-
"""Launch the local web agent with the official Arena API, without writing a key to disk."""
import getpass
import json
import urllib.request
import os
import subprocess
import sys
from pathlib import Path

import arena_security
from runtime_paths import RuntimePaths

ROOT = Path(__file__).resolve().parent
RUNTIME_PATHS = RuntimePaths.plan(ROOT)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def list_models(key):
    request = urllib.request.Request('https://api.arena.ai/v1/models',
        headers={'Accept': 'application/json', 'Authorization': 'Bearer ' + key})
    with urllib.request.build_opener(NoRedirect()).open(request, timeout=15) as response:
        data = json.loads(response.read().decode('utf-8'))
    return sorted({item['id'] for item in data.get('data', [])
                   if isinstance(item, dict) and isinstance(item.get('id'), str) and item['id']})


def main():
    print('Arena API: облачный сервис. История текущего чата и результаты инструментов')
    print('будут передаваться выбранной модели через Arena. Запросы могут быть платными.')
    print('ВНИМАНИЕ: учёт стоимости и лимиты расходов ещё не реализованы!')
    print('Проверяй расходы в кабинете Arena. Стоимость прерванных запросов может быть неизвестна.')
    print('Ключ вводится скрыто и действует только до закрытия этого окна.')
    if input('Продолжить? [y/N]: ').strip().lower() not in ('y', 'yes', 'д', 'да'):
        return 0
    print('Режим: 1 — обычный чат, 2 — Blender, 3 — только промты Animagine')
    mode = input('Выбор [1]: ').strip() or '1'
    modes = {'1': 'chat', '2': 'blender', '3': 'animagine_prompt'}
    if mode not in modes:
        print('Неизвестный режим.')
        return 1
    if mode == '2':
        try:
            path = (RUNTIME_PATHS.legacy_file('blender_path.txt')).read_text(encoding='utf-8').strip()
        except OSError:
            path = ''
        if not path or not Path(path).is_file() or Path(path).name.lower() != 'blender.exe':
            print('Сначала настрой путь к blender.exe через обычный выбор режима Blender.')
            return 1
    key = arena_security.take_key_from_environment() or getpass.getpass('Ключ Arena API (скрытый ввод): ').strip()
    if not key or any(ord(c) < 33 or ord(c) > 126 for c in key):
        print('Ключ пустой или содержит недопустимые символы.')
        return 1
    try:
        models = list_models(key)
        print('Доступные модели:', ', '.join(models) if models else '(пустой список)')
    except (OSError, ValueError, TypeError, KeyError):
        print('Не удалось получить список моделей. Проверь сеть, ключ и права доступа.')
        return 1
    model = input('ID модели Arena [arena-auto]: ').strip() or 'arena-auto'
    if any(ord(c) < 32 for c in model) or len(model) > 200:
        print('Некорректный ID модели.')
        return 1
    if model not in models and input('ID отсутствует в списке API. Продолжить? [y/N]: ').strip().lower() not in ('y', 'yes', 'д', 'да'):
        return 0
    env = arena_security.scrub_child_env(os.environ)
    env.update(ARENA_KEY_STDIN='1', LLM_BASE_URL='https://api.arena.ai/v1',
               LLM_MODEL=model, AI_WORK_MODE=modes[mode])
    # Never fall back to an unrelated generic API credential.
    env.pop('LLM_API_KEY', None)
    print('Запускаю локальный веб-интерфейс. Оставь окно открытым; ключ в файл не записывается.')
    try:
        proc = subprocess.Popen([sys.executable, str(ROOT / 'web_app.py')], cwd=str(ROOT), env=env,
                                stdin=subprocess.PIPE)
        try:
            proc.stdin.write((key + '\n').encode('ascii'))
            proc.stdin.close()
        except (BrokenPipeError, OSError):
            proc.wait()
            print('Не удалось передать ключ в веб-процесс.')
            return 1
        key = None
        return proc.wait()
    except OSError as exc:
        print(f'Не удалось запустить интерфейс: {exc}')
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
