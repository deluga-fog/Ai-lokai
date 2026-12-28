"""Performance invariants; isolated temporary chats, no provider or real data."""
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock
import agent
import test_b1_adapter


class MetadataIndexTests(unittest.TestCase):
    def test_100_and_500_chats_read_only_changed_files(self):
        for count in (100, 500):
            with self.subTest(count=count), tempfile.TemporaryDirectory(prefix='b1-index-') as tmp, \
                 mock.patch.dict('os.environ', {'AI_CHAT_DIR': tmp}):
                root = Path(tmp)
                for i in range(count):
                    (root / f'{i:04}.json').write_text(json.dumps({'id':f'{i:04}','updated':'1','messages':[{'role':'user','content':'synthetic'}]}), encoding='utf-8')
                corrupt = root / 'broken.json'; corrupt.write_text('{', encoding='utf-8')
                real_read = Path.read_text
                reads=[]
                def counted(path, *args, **kwargs):
                    if path.suffix == '.json': reads.append(path.name)
                    return real_read(path,*args,**kwargs)
                with mock.patch.object(Path, 'read_text', counted):
                    self.assertEqual(len(agent.list_sessions()), count)
                    self.assertEqual(len(reads), count + 1)
                    for _ in range(5): self.assertEqual(len(agent.list_sessions()), count)
                    self.assertEqual(len(reads), count + 1, 'unchanged files were reparsed')
                    changed=root/'0000.json'
                    changed.write_text(json.dumps({'id':'0000','updated':'2','messages':[{'role':'user','content':'changed text'}]}), encoding='utf-8')
                    self.assertEqual(agent.list_sessions()[0]['preview'], 'changed text')
                    self.assertEqual(len(reads), count + 2)
                    (root/'0001.json').unlink()
                    self.assertEqual(len(agent.list_sessions()), count - 1)
                    self.assertEqual(len(reads), count + 2)
                    replacement = root / 'replacement.tmp'
                    replacement.write_text(json.dumps({'id':'0002','updated':'3','messages':[]}),encoding='utf-8')
                    replacement.replace(root/'0002.json')
                    self.assertEqual(agent.list_sessions()[0]['updated'], '3')
                    self.assertEqual(len(reads), count + 3)

    def test_snapshot_does_not_hold_manager_lock_during_session_scan(self):
        case = test_b1_adapter.AdapterTests('test_two_sequential_sessions_and_events')
        case.setUp()
        entered, release = threading.Event(), threading.Event()
        try:
            def slow_scan():
                entered.set(); release.wait(3); return []
            with mock.patch.object(agent, 'list_sessions', side_effect=slow_scan):
                thread = threading.Thread(target=case.manager.b1_snapshot, daemon=True)
                thread.start()
                self.assertTrue(entered.wait(2))
                acquired = case.manager.lock.acquire(timeout=1)
                if acquired: case.manager.lock.release()
                release.set(); thread.join(3)
                self.assertTrue(acquired, 'snapshot held generation lock during filesystem scan')
                self.assertFalse(thread.is_alive())
        finally:
            release.set(); case.tearDown()


if __name__ == '__main__': unittest.main()
