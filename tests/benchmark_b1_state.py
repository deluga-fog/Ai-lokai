"""Measure five read-only snapshots of 300 messages and 100/500 synthetic chats.

--baseline runs the exact same workload against committed B1 checkpoint 342f4ad
in an isolated temporary source copy. No real chats or provider are accessed.
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]


def baseline():
    files = ('agent.py', 'web_app.py', 'runtime_paths.py', 'workspace_ops.py',
             'workspace_metrics.py', 'arena_security.py',
             'windows_app/backend/__init__.py', 'windows_app/backend/adapter.py',
             'tests/test_b1_adapter.py')
    with tempfile.TemporaryDirectory(prefix='b1-baseline-source-') as temp:
        root = Path(temp)
        for name in files:
            dest = root / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(subprocess.check_output(['git', 'show', '342f4ad:' + name], cwd=ROOT))
        script = root / 'tests/benchmark_b1_state.py'
        script.write_bytes(Path(__file__).read_bytes())
        env = {k:v for k,v in os.environ.items() if k.upper() in {'PATH', 'SYSTEMROOT', 'WINDIR', 'TEMP', 'TMP'}}
        env.update({'PYTHONDONTWRITEBYTECODE':'1', 'HOME':str(root)})
        subprocess.run([sys.executable, str(script), '--label', 'before'], cwd=root, env=env, check=True)


def measure(label):
    sys.path.insert(0, str(ROOT))
    sys.path.insert(0, str(ROOT / 'tests'))
    import test_b1_adapter
    for count in (100, 500):
        case = test_b1_adapter.AdapterTests('test_two_sequential_sessions_and_events')
        case.setUp()
        try:
            directory = Path(case.tmp.name) / 'chats'
            directory.mkdir(exist_ok=True)
            for i in range(count):
                data = {'id': f'test_{i:04}', 'updated':'2026-01-01',
                        'messages':[{'role':'user', 'content':'synthetic'}] * 10}
                (directory / f'test_{i:04}.json').write_text(json.dumps(data), encoding='utf-8')
            case.manager.session['messages'] = [{'role':'system','content':'s'}] + [
                {'role':'user' if i % 2 == 0 else 'assistant', 'content':'text '+str(i)} for i in range(300)]
            original = Path.read_text
            reads = [0]
            def counted(path, *args, **kwargs):
                if path.suffix == '.json': reads[0] += 1
                return original(path, *args, **kwargs)
            with mock.patch.object(Path, 'read_text', counted):
                start = time.perf_counter()
                for _ in range(5):
                    assert len(case.manager.b1_snapshot()['state']['messages']) == 300
                duration = (time.perf_counter() - start) * 1000
            print(json.dumps({'mode':label, 'chats':count, 'messages':300, 'snapshots':5,
                              'json_reads':reads[0], 'elapsed_ms':round(duration,2)}), flush=True)
        finally:
            case.tearDown()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline', action='store_true')
    parser.add_argument('--label', default='after')
    options = parser.parse_args()
    if options.baseline: baseline()
    else: measure(options.label)
