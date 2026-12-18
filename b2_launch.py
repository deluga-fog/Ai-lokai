"""Start an isolated Desktop copy against an already running local KoboldCpp.

No installer, model download, or model-server process is invoked.
"""
from __future__ import annotations

import os
from pathlib import Path
import runpy
import sys


def b2_environment(root: Path, environ: dict[str, str]) -> dict[str, str]:
    root = root.resolve()
    data = root / 'B2_DATA'
    if data.resolve() != data:
        raise ValueError('B2_DATA must not redirect outside the separate copy')
    env = {key: value for key, value in environ.items()
           if not key.upper().startswith(('AI_', 'LLM_', 'ARENA_', 'PYTHON'))}
    env.update({
        'PYTHONDONTWRITEBYTECODE': '1',
        'PYTHONIOENCODING': 'utf-8',
        'AI_DATA_DIR': str(data),
        'AI_CHAT_DIR': str(data / 'chats'),
        'AGENT_WORKSPACE_DIR': str(data / 'workspaces'),
        'AI_PERMISSIONS': str(data / 'permissions.json'),
        'AI_WORK_MODE': 'chat',
        'AI_IDLE_COMPACT': '0',
        'AI_DESKTOP_B1': '1',
        'AI_WEB_PORT': '18765',
        'AI_WEB_EXACT_PORT': '1',
        'LLM_BASE_URL': 'http://127.0.0.1:5001/v1',
        'LLM_MODEL': 'local-model',
    })
    return env


def main() -> int:
    root = Path(__file__).resolve().parent
    if os.name == 'nt':
        old = Path(r'D:\AI').resolve()
        if root == old or old in root.parents:
            print('B2 must run from a separate folder, for example D:\\AI_B2, not D:\\AI.')
            return 2
    data = root / 'B2_DATA'
    try:
        env = b2_environment(root, dict(os.environ))
        data.mkdir(exist_ok=True)
    except (OSError, ValueError) as exc:
        print(f'Cannot prepare B2 data directory: {exc}')
        return 2
    print('Desktop: http://127.0.0.1:18765/desktop/', flush=True)
    print('KoboldCpp: http://127.0.0.1:5001/v1 (existing server only)', flush=True)
    print(f'B2 data: {data}', flush=True)
    # Run the server in this process: closing the launcher cannot leave a child
    # server behind, and paths/environment are fixed before agent.py is imported.
    os.environ.clear()
    os.environ.update(env)
    os.chdir(root)
    sys.dont_write_bytecode = True
    sys.argv = [str(root / 'web_app.py')]
    runpy.run_path(str(root / 'web_app.py'), run_name='__main__')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
