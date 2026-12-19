"""Best-effort Arena secret handling; this is not an operating-system sandbox."""
import os
import sys


def scrub_child_env(source):
    """Remove Arena credentials and WSLENV propagation instructions, case-insensitively."""
    env = dict(source)
    for name in list(env):
        if name.upper() in {'ARENA_API_KEY', 'ARENA_KEY_STDIN'}:
            del env[name]
        elif name.upper() == 'WSLENV':
            entries = [entry for entry in env[name].split(':')
                       if entry.split('/', 1)[0].upper() != 'ARENA_API_KEY']
            if entries:
                env[name] = ':'.join(entries)
            else:
                del env[name]
    return env


def take_key_from_environment():
    """Move the key into process memory before children are spawned."""
    key = ''
    if os.environ.pop('ARENA_KEY_STDIN', '') == '1':
        key = sys.stdin.readline(8193).strip()
        if not key or len(key) > 8192 or any(ord(c) < 33 or ord(c) > 126 for c in key):
            raise ValueError('Некорректный ключ Arena на защищённом канале запуска')
    for name in list(os.environ):
        if name.upper() == 'ARENA_API_KEY':
            value = os.environ.pop(name, '')
            if not key:
                key = value.strip()
    cleaned = scrub_child_env(os.environ)
    for name in list(os.environ):
        if name.upper() == 'WSLENV' and name not in cleaned:
            del os.environ[name]
    for name, value in cleaned.items():
        if name.upper() == 'WSLENV':
            os.environ[name] = value
    return key
