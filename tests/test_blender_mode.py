import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import agent
import blender_tools


class BlenderModeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.exe = self.root / 'blender.exe'
        self.exe.write_text('fake blender', encoding='utf-8')
        (self.root / 'blender_path.txt').write_text(str(self.exe), encoding='utf-8')
        self.blend = self.root / 'scene.blend'
        self.blend.write_bytes(b'BLENDER')

    def tearDown(self):
        self.tmp.cleanup()

    def test_render_validation_and_relative_scene(self):
        plan = blender_tools.prepare({'action': 'render', 'blend': 'scene.blend', 'level': 'eevee',
                                      'views': 'front,back,top,front'}, self.root, self.exe)
        self.assertEqual(plan['blend'], self.blend)
        self.assertEqual(plan['views'], ['front', 'back', 'top'])
        self.assertEqual(plan['level'], 'eevee')
        for invalid in ('/etc', 'other'):
            with self.assertRaises(ValueError):
                blender_tools.prepare({'action': 'render', 'blend': 'scene.blend', 'views': invalid}, self.root, self.exe)
        with self.assertRaises(ValueError):
            blender_tools.prepare({'action': 'render', 'blend': 'scene.blend', 'level': 'gpu'}, self.root, self.exe)

    def test_preview_and_final_use_only_user_owned_render_settings(self):
        configured = {
            'preview': {'width':640,'height':360,'samples':24,'time_limit_seconds':120},
            'final': {'width':1600,'height':900,'samples':96,'time_limit_seconds':900,'device':'GPU'},
        }
        preview = blender_tools.prepare({'action':'render','blend':'scene.blend','level':'cycles'},
                                        self.root, self.exe, render_settings=configured)
        final = blender_tools.prepare({'action':'final_render','blend':'scene.blend','level':'cycles'},
                                      self.root, self.exe, render_settings=configured)
        self.assertEqual(preview['render_settings']['width'], 640)
        self.assertEqual(preview['render_settings']['samples'], 24)
        self.assertEqual(final['render_settings']['width'], 1600)
        self.assertEqual(final['render_settings']['samples'], 96)
        self.assertEqual(final['render_settings']['device'], 'GPU')
        for args in (
            {'action':'render','blend':'scene.blend','samples':4096},
            {'action':'final_render','blend':'scene.blend','device':'GPU'},
        ):
            with self.subTest(args=args), self.assertRaisesRegex(ValueError, 'качества'):
                blender_tools.prepare(args, self.root, self.exe, render_settings=configured)
        with self.assertRaisesRegex(ValueError, 'активную камеру'):
            blender_tools.prepare({'action':'final_render','blend':'scene.blend','views':'front'},
                                  self.root, self.exe, render_settings=configured)

    def test_activity_status_is_green_only_for_success_and_distinguishes_cancel(self):
        self.assertEqual(agent._tool_event_status('blender', 'exit_code=0\\nАтлас: /workspace/atlas.png'), 'done')
        self.assertEqual(agent._tool_event_status('blender', 'exit_code=1\\nАтлас не создан.'), 'error')
        self.assertEqual(agent._tool_event_status('blender', 'exit_code=0\\nФинальный рендер не создан.'), 'error')
        self.assertEqual(agent._tool_event_status('blender', 'Операция Blender отменена пользователем; исходная сцена не сохранена.'), 'stopped')
        self.assertEqual(agent._tool_event_status('write_file', 'Файл не изменён.'), 'error')
        self.assertEqual(agent._tool_event_status('write_file', 'Файл записан: result.txt (5 байт UTF-8). Код не запускался.'), 'done')
        self.assertEqual(agent._tool_event_status('run_command', 'Действие не выполнено: подтверждение отклонено.'), 'blocked')

    def test_tool_is_visible_only_in_blender_mode(self):
        with mock.patch.object(agent, 'BLENDER_MODE', True):
            self.assertIn('blender', [(x['function']['name']) for x in agent._tools_schema_for_mode()])
        with mock.patch.object(agent, 'BLENDER_MODE', False):
            self.assertNotIn('blender', [(x['function']['name']) for x in agent._tools_schema_for_mode()])
            self.assertIn('только в режиме Blender', agent.tool_blender({'action': 'python'}, self.root))

    def test_approval_required_even_with_yolo_and_code_shown(self):
        args = {'action': 'python', 'code': 'print("hello")'}
        with mock.patch.object(agent, 'BLENDER_MODE', True), mock.patch.object(agent, 'AGENT_DIR', self.root), \
             mock.patch.object(agent, '_load_policy', return_value={'deny': [], 'allow': ['class:exec'], 'ask': []}), \
             mock.patch.object(agent, 'ask_permission', return_value='denied') as ask, \
             mock.patch.object(blender_tools, 'execute') as execute:
            result = agent.run_tool({'name': 'blender', 'args': args}, yolo=True, workspace_dir=self.root)
        self.assertIn('не запущен', result)
        execute.assert_not_called()
        self.assertIn('print("hello")', ask.call_args.args[0])
        self.assertTrue(ask.call_args.args[1]['external_write_requires_once'])

    def test_description_cannot_be_truncated_at_confirmation(self):
        args = {'action': 'python', 'code': 'x' * 9000}
        with mock.patch.object(agent, 'BLENDER_MODE', True), mock.patch.object(agent, 'AGENT_DIR', self.root), \
             mock.patch.object(agent, 'ask_permission') as ask:
            result = agent.tool_blender(args, self.root)
        self.assertIn('слишком длинное', result)
        ask.assert_not_called()

    def test_desktop_b1_agent_uses_separate_saved_settings_and_chat_mode_denies_tool(self):
        from types import SimpleNamespace
        from windows_app.backend.blender_lifecycle import LocalBlenderLifecycle
        data = self.root / 'desktop-data'
        binary = self.root / 'Blender' / 'blender.exe'
        binary.parent.mkdir()
        binary.write_bytes(b'synthetic Blender placeholder; never executed')
        blend = self.root / 'scene.blend'
        blend.write_bytes(b'BLENDER fixture')
        workspace = self.root / 'desktop-workspace'
        workspace.mkdir()
        lifecycle = LocalBlenderLifecycle(data, None)
        lifecycle.set_executable(str(binary))
        settings = {
            'preview': {'width':640,'height':360,'resolution_percentage':80,'samples':24,
                        'denoise':True,'device':'CPU','time_limit_seconds':345},
            'final': {'width':1280,'height':720,'resolution_percentage':100,'samples':96,
                      'denoise':False,'device':'GPU','time_limit_seconds':900},
        }
        lifecycle.set_render_settings(settings)
        events = []
        with (mock.patch.object(agent, 'BLENDER_MODE', False),
              mock.patch.object(agent, 'WEB_MODE', True),
              mock.patch.object(agent, 'RUNTIME_PATHS', SimpleNamespace(data=data)),
              mock.patch.object(agent, 'WEB_EVENT_HOOK', events.append),
              mock.patch.dict(os.environ, {'AI_DESKTOP_B1':'1'}),
              mock.patch.object(agent, '_load_policy', return_value={'deny':[], 'ask':[], 'allow':[]}),
              mock.patch.object(agent, '_analysis_rule_hits', return_value=False),
              mock.patch.object(agent, 'ask_permission', return_value='allowed') as ask,
              mock.patch.object(agent, '_workspace_cancelled', return_value=False),
              mock.patch.object(blender_tools, 'execute', return_value='synthetic Blender output') as execute):
            with agent.session_tool_scope({'interaction_mode':'Agent'}):
                schemas = agent._tools_schema_for_mode()
                schema = next(item for item in schemas if item['function']['name'] == 'blender')
                properties = schema['function']['parameters']['properties']
                self.assertIn('final_render', properties['action']['enum'])
                for key in ('width','height','resolution_percentage','samples','denoise','device','time_limit_seconds'):
                    self.assertNotIn(key, properties)
                self.assertEqual(agent.run_tool({'name':'blender','args':{
                    'action':'render','blend':str(blend),'level':'cycles'}}, False, workspace), 'synthetic Blender output')
                self.assertEqual(agent.run_tool({'name':'blender','args':{
                    'action':'final_render','blend':str(blend),'level':'cycles'}}, False, workspace), 'synthetic Blender output')
                self.assertEqual(execute.call_count, 2)
                self.assertEqual(execute.call_args_list[0].args[0]['render_settings'], settings['preview'])
                self.assertEqual(execute.call_args_list[1].args[0]['render_settings'], settings['final'])
                self.assertIn(json.dumps(settings['final'], ensure_ascii=False), ask.call_args.args[0])
            with agent.session_tool_scope({'interaction_mode':'Chat'}):
                blocked = agent.run_tool({'name':'blender','args':{'action':'final_render','blend':str(blend)}}, False, workspace)
                self.assertIn('режиме Chat', blocked)
            self.assertEqual(execute.call_count, 2, 'Chat mode must reject the server-side tool dispatch')
        ends = [event for event in events if event.get('type') == 'tool_end']
        self.assertEqual([event['status'] for event in ends], ['done','done'])

    def test_native_and_text_tool_arguments_survive(self):
        args = {'action': 'render', 'blend': 'a.blend', 'level': 'cycles', 'views': 'top,left'}
        encoded = agent._tool_calls_to_text([{'function': {'name': 'blender', 'arguments': json.dumps(args)}}])
        self.assertEqual(agent.parse_tool_call(encoded)['args'], args)
        self.assertEqual(agent.parse_tool_call('blender ' + json.dumps(args))['args'], args)

    def test_confirmed_python_and_denied_policy(self):
        args = {'action': 'python', 'code': 'print(123)'}
        policy = {'deny': [], 'allow': [], 'ask': []}
        with mock.patch.object(agent, 'BLENDER_MODE', True), mock.patch.object(agent, 'AGENT_DIR', self.root), \
             mock.patch.object(agent, '_load_policy', return_value=policy), \
             mock.patch.object(agent, 'ask_permission', return_value='allowed'), \
             mock.patch.object(agent, '_workspace_cancelled', return_value=False), \
             mock.patch.object(blender_tools, 'execute', return_value='ok') as execute:
            self.assertEqual(agent.tool_blender(args, self.root), 'ok')
            self.assertEqual(execute.call_args.args[0]['code'], 'print(123)')
        policy['deny'] = ['class:exec']
        with mock.patch.object(agent, 'BLENDER_MODE', True), mock.patch.object(agent, 'AGENT_DIR', self.root), \
             mock.patch.object(agent, '_load_policy', return_value=policy), \
             mock.patch.object(agent, 'ask_permission') as ask:
            self.assertIn('ЗАПРЕЩЕНО', agent.tool_blender(args, self.root))
            ask.assert_not_called()

    def test_python_action_auto_saves_a_new_blend_in_the_chat_workspace(self):
        plan = blender_tools.prepare({'action':'python', 'code':'print("scene built")'}, self.root, self.exe)
        launched = []

        def fake_popen(args, *, cwd, stdout, **_kwargs):
            self.assertIn('--factory-startup', args)
            self.assertIn('--disable-autoexec', args)
            wrapper = Path(args[args.index('--python') + 1])
            wrapper_text = wrapper.read_text(encoding='utf-8')
            self.assertIn('exec(compile(', wrapper_text)
            self.assertIn('bpy.ops.wm.save_as_mainfile', wrapper_text)
            self.assertEqual((wrapper.parent / 'agent_script.py').read_text(encoding='utf-8'),
                             'print("scene built")')
            directories = list((Path(cwd) / 'blender_scenes').glob('*'))
            self.assertEqual(len(directories), 1)
            scene_file = directories[0] / 'scene.blend'
            self.assertIn(repr(str(scene_file)), wrapper_text)
            scene_file.write_bytes(b'BLENDER saved scene')
            stdout.write(b'BLENDER_FAKE_SUCCESS\\n')
            launched.append(scene_file)
            process = mock.Mock()
            process.wait.return_value = 0
            return process

        with mock.patch.object(blender_tools.subprocess, 'Popen', side_effect=fake_popen):
            result = blender_tools.execute(plan, self.root, self.exe, lambda:False, lambda p:p.kill())

        self.assertEqual(len(launched), 1)
        self.assertTrue(launched[0].is_file())
        self.assertIn('Новая сцена: исходного .blend нет', result)
        self.assertIn(f'Сцена сохранена в новый файл: {launched[0]}', result)
        self.assertIn('BLENDER_FAKE_SUCCESS', result)

    def test_python_action_failure_does_not_publish_a_scene_file(self):
        plan = blender_tools.prepare({'action':'python', 'code':'node_tree.nodes.new("ShaderNodeBsdf")'},
                                     self.root, self.exe)

        def fake_popen(_args, *, stdout, **_kwargs):
            stdout.write(b"RuntimeError: Node type ShaderNodeBsdf undefined\\n")
            process = mock.Mock()
            process.wait.return_value = 1
            return process

        with mock.patch.object(blender_tools.subprocess, 'Popen', side_effect=fake_popen):
            result = blender_tools.execute(plan, self.root, self.exe, lambda:False, lambda p:p.kill())

        self.assertIn('Ошибка Blender', result)
        self.assertIn('ShaderNodeBsdf undefined', result)
        self.assertFalse(list((self.root / 'blender_scenes').rglob('*.blend')))
        self.assertEqual(list((self.root / 'blender_scenes').iterdir()), [])

    def test_python_action_saves_a_new_result_without_overwriting_input(self):
        plan = blender_tools.prepare({'action':'python', 'blend':'scene.blend', 'code':'print("edit")'},
                                     self.root, self.exe)
        scene_files = []

        def fake_popen(_args, *, cwd, **_kwargs):
            directories = list((Path(cwd) / 'blender_scenes').glob('*'))
            self.assertEqual(len(directories), 1)
            scene_file = directories[0] / 'scene.blend'
            scene_file.write_bytes(b'BLENDER edited copy')
            scene_files.append(scene_file)
            process = mock.Mock()
            process.wait.return_value = 0
            return process

        with mock.patch.object(blender_tools.subprocess, 'Popen', side_effect=fake_popen):
            result = blender_tools.execute(plan, self.root, self.exe, lambda:False, lambda p:p.kill())

        self.assertEqual(self.blend.read_bytes(), b'BLENDER')
        self.assertEqual(len(scene_files), 1)
        self.assertIn(str(scene_files[0]), result)
        snapshots = list((self.root / 'blender_versions').glob('*/snapshot.blend'))
        self.assertEqual(len(snapshots), 1)
        self.assertEqual(snapshots[0].read_bytes(), b'BLENDER')

    def test_interrupted_process_is_killed(self):
        plan = blender_tools.prepare({'action':'python', 'code':'print(1)'}, self.root, self.exe)
        proc = mock.Mock(pid=123)
        proc.wait.side_effect = [KeyboardInterrupt(), 0]
        proc.poll.return_value = None
        with mock.patch.object(blender_tools.subprocess, 'Popen', return_value=proc), \
             mock.patch('blender_tools.time.monotonic', return_value=0):
            killer = mock.Mock()
            with self.assertRaises(KeyboardInterrupt):
                blender_tools.execute(plan, self.root, self.exe, lambda:False, killer)
            killer.assert_called_once_with(proc)

    @unittest.skipIf(os.name == 'nt', 'POSIX fake executable test')
    def test_one_process_receives_all_views_and_cameras(self):
        self.exe.write_text('#!' + sys.executable + '\n' + '''
import json, pathlib, sys
args = sys.argv[1:]
assert '--factory-startup' in args and '--disable-autoexec' in args
cfg = json.loads(args[args.index('--') + 1])
out = pathlib.Path(cfg['output'])
(out / 'atlas.png').write_bytes(b'fake')
print('ATLAS C001 = Main camera')
print('VIEWS=' + ','.join(cfg['views']))
''', encoding='utf-8')
        self.exe.chmod(0o755)
        plan = blender_tools.prepare({'action':'render', 'blend':'scene.blend', 'level':'solid',
                                      'views':'front,back'}, self.root, self.exe)
        result = blender_tools.execute(plan, self.root, self.exe, lambda:False, lambda p:p.kill(), timeout=10)
        self.assertIn('кодом 0', result)
        self.assertIn('atlas.png', result)
        self.assertIn('ATLAS C001 = Main camera', result)
        self.assertEqual(len(list((self.root / 'blender_renders').rglob('*.png'))), 1)
        self.assertIn('VIEWS=front,back', result)
        self.assertEqual(self.blend.read_bytes(), b'BLENDER')

    def test_render_cancel_kills_child_without_publishing_output_or_changing_scene(self):
        import subprocess
        plan = blender_tools.prepare({'action':'render','blend':'scene.blend','level':'solid'},
                                     self.root, self.exe)
        proc = mock.Mock(pid=123)
        proc.wait.side_effect = [subprocess.TimeoutExpired(cmd='blender', timeout=0.25), -9]
        proc.poll.return_value = None
        killer = mock.Mock()
        with mock.patch.object(blender_tools.subprocess, 'Popen', return_value=proc) as start:
            result = blender_tools.execute(plan, self.root, self.exe, lambda:True, killer, timeout=10)
        self.assertIn('отменена пользователем', result)
        self.assertIn('исходная сцена не сохранена', result)
        start.assert_called_once()
        killer.assert_called_once_with(proc)
        proc.wait.assert_any_call(timeout=0.25)
        self.assertEqual([path for path in (self.root / 'blender_renders').rglob('*.png')], [])
        self.assertEqual(self.blend.read_bytes(), b'BLENDER')

    def test_render_process_error_is_reported_without_atlas_or_scene_overwrite(self):
        plan = blender_tools.prepare({'action':'render','blend':'scene.blend','level':'solid'},
                                     self.root, self.exe)
        proc = mock.Mock(pid=123)
        proc.wait.return_value = 2
        with mock.patch.object(blender_tools.subprocess, 'Popen', return_value=proc):
            result = blender_tools.execute(plan, self.root, self.exe, lambda:False, lambda p:p.kill(), timeout=10)
        self.assertIn('Ошибка Blender', result)
        self.assertIn('exit_code=2', result)
        self.assertIn('Атлас не создан', result)
        self.assertEqual([path for path in (self.root / 'blender_renders').rglob('*.png')], [])
        self.assertEqual(self.blend.read_bytes(), b'BLENDER')

    @unittest.skipIf(os.name == 'nt', 'symlink test')
    def test_output_rejects_link_outside_workspace(self):
        outside = self.root / 'outside'
        outside.mkdir()
        work = self.root / 'chat'
        work.mkdir()
        (work / 'blender_renders').symlink_to(outside, target_is_directory=True)
        plan = blender_tools.prepare({'action':'render','blend':str(self.blend)}, work, self.exe)
        with self.assertRaises(ValueError):
            blender_tools.execute(plan, work, self.exe, lambda:False, lambda p:p.kill(), timeout=1)
        self.assertEqual(list(outside.iterdir()), [])


class BlenderVersionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.work = Path(self.tmp.name)
        self.source = self.work / 'scene.blend'
        self.source.write_bytes(b'original geometry')
        self.exe = self.work / 'blender.exe'
        self.exe.write_bytes(b'fake')

    def tearDown(self):
        self.tmp.cleanup()

    def test_list_versions_empty_and_saved(self):
        plan = blender_tools.prepare({'action': 'versions'}, self.work, Path('.'))
        empty = blender_tools.execute(plan, self.work, Path('.'), lambda: False, lambda p: p.kill())
        self.assertIn('пока нет', empty)
        version = blender_tools.snapshot(self.work, self.source, lambda: False)
        result = blender_tools.execute(plan, self.work, Path('.'), lambda: False, lambda p: p.kill())
        self.assertIn(version['id'], result)
        self.assertIn(str(self.source), result)

    @unittest.skipIf(os.name == 'nt', 'POSIX fake executable test')
    def test_packed_snapshot_keeps_original_and_restores_copy(self):
        self.exe.write_text('#!' + sys.executable + "\n" + """
import pathlib, re, sys, ast
args = sys.argv[1:]
assert '--disable-autoexec' in args and '--factory-startup' in args
script = pathlib.Path(args[args.index('--python') + 1]).read_text(encoding='utf-8')
assert 'bpy.ops.file.pack_all()' in script and 'copy=True' in script
path = ast.literal_eval(re.search(r'filepath=(.*), copy=True', script).group(1))
pathlib.Path(path).write_bytes(b'packed resources')
""", encoding='utf-8')
        self.exe.chmod(0o755)
        plan = blender_tools.prepare({'action':'snapshot_packed', 'blend':'scene.blend'}, self.work, self.exe)
        result = blender_tools.execute(plan, self.work, self.exe, lambda:False, lambda p:p.kill(), timeout=10)
        self.assertIn('Упакованная версия сохранена:', result)
        version = result.split('Упакованная версия сохранена: ')[1].splitlines()[0]
        meta = json.loads((self.work / 'blender_versions' / version / 'version.json').read_text(encoding='utf-8'))
        self.assertTrue(meta['packed_resources'])
        self.assertEqual(meta['source'], str(self.source))
        self.assertEqual(self.source.read_bytes(), b'original geometry')
        self.assertEqual(blender_tools.restore(self.work, version, lambda:False).read_bytes(), b'packed resources')
        self.assertIn('упаковано', blender_tools.list_versions(self.work))

    @unittest.skipIf(os.name == 'nt', 'POSIX fake executable test')
    def test_packed_snapshot_failure_does_not_publish_version(self):
        self.exe.write_text('#!' + sys.executable + "\nimport sys; sys.exit(1)\n", encoding='utf-8')
        self.exe.chmod(0o755)
        plan = blender_tools.prepare({'action':'snapshot_packed', 'blend':'scene.blend'}, self.work, self.exe)
        result = blender_tools.execute(plan, self.work, self.exe, lambda:False, lambda p:p.kill(), timeout=10)
        self.assertIn('не сохранена', result)
        self.assertIn('пока нет', blender_tools.list_versions(self.work))
        self.assertEqual(self.source.read_bytes(), b'original geometry')

    def test_snapshot_restore_creates_separate_verified_copy(self):
        plan = blender_tools.prepare({'action':'snapshot', 'blend':'scene.blend'}, self.work, self.exe)
        result = blender_tools.execute(plan, self.work, self.exe, lambda:False, lambda p:p.kill())
        version = result.split('Версия сохранена: ')[1].splitlines()[0]
        self.source.write_bytes(b'changed geometry')
        restore_plan = blender_tools.prepare({'action':'restore', 'version':version}, self.work, Path('.'))
        restored = blender_tools.execute(restore_plan, self.work, Path('.'), lambda:False, lambda p:p.kill())
        copies = list((self.work / 'blender_restored').rglob('restored.blend'))
        self.assertEqual(len(copies), 1)
        self.assertEqual(copies[0].read_bytes(), b'original geometry')
        self.assertEqual(self.source.read_bytes(), b'changed geometry')
        self.assertIn(str(copies[0]), restored)
        with self.assertRaises(ValueError):
            blender_tools.prepare({'action':'restore', 'version':'../outside'}, self.work, self.exe)

    def test_auto_snapshot_before_python_even_if_blender_fails_to_start(self):
        plan = blender_tools.prepare({'action':'python', 'blend':'scene.blend', 'code':'print(1)'}, self.work, self.exe)
        with mock.patch.object(blender_tools.subprocess, 'Popen', side_effect=OSError('not executable')):
            result = blender_tools.execute(plan, self.work, self.exe, lambda:False, lambda p:p.kill())
        copies = list((self.work / 'blender_versions').rglob('snapshot.blend'))
        self.assertEqual(len(copies), 1)
        self.assertEqual(copies[0].read_bytes(), b'original geometry')
        self.assertIn(copies[0].parent.name, result)
        self.assertIn('не запущен', result)

    def test_failed_snapshot_prevents_blender_execution(self):
        plan = blender_tools.prepare({'action':'python', 'blend':'scene.blend', 'code':'print(1)'}, self.work, self.exe)
        with mock.patch.object(blender_tools, 'snapshot', side_effect=OSError('disk full')), \
             mock.patch.object(blender_tools.subprocess, 'Popen') as popen:
            with self.assertRaises(OSError):
                blender_tools.execute(plan, self.work, self.exe, lambda:False, lambda p:p.kill())
            popen.assert_not_called()
        self.assertEqual(self.source.read_bytes(), b'original geometry')

    def test_corrupt_version_cannot_be_restored(self):
        version = blender_tools.snapshot(self.work, self.source, lambda:False)['id']
        (self.work / 'blender_versions' / version / 'snapshot.blend').write_bytes(b'corrupt')
        with self.assertRaisesRegex(ValueError, 'контрольная сумма'):
            blender_tools.restore(self.work, version, lambda:False)
        self.assertFalse(list((self.work / 'blender_restored').rglob('restored.blend')))
        self.assertEqual(self.source.read_bytes(), b'original geometry')

    def test_copy_does_not_delete_preexisting_destination(self):
        destination = self.work / 'existing.blend'
        destination.write_bytes(b'keep')
        with self.assertRaises(FileExistsError):
            blender_tools._copy_checked(self.source, destination, lambda:False)
        self.assertEqual(destination.read_bytes(), b'keep')

    @unittest.skipIf(os.name == 'nt', 'symlink test')
    def test_version_directory_rejects_external_link(self):
        external = self.work / 'elsewhere'
        external.mkdir()
        (self.work / 'blender_versions').symlink_to(external, target_is_directory=True)
        with self.assertRaises(ValueError):
            blender_tools.snapshot(self.work, self.source, lambda:False)
        self.assertEqual(list(external.iterdir()), [])

    @unittest.skipIf(os.name == 'nt', 'POSIX fake executable test')
    def test_inspect_does_not_render_and_returns_report(self):
        self.exe.write_text('#!' + sys.executable + '\n' + """
import json, pathlib, sys
args = sys.argv[1:]
assert any(x.endswith('blender_inspect.py') for x in args)
assert '--render' not in args
cfg = json.loads(args[args.index('--') + 1])
(pathlib.Path(cfg['output']) / 'scene.json').write_text('{"objects": []}', encoding='utf-8')
print('BLENDER_INFO_JSON=' + json.dumps({'base_mesh_vertices': 8, 'base_mesh_edges': 12}))
""", encoding='utf-8')
        self.exe.chmod(0o755)
        plan = blender_tools.prepare({'action':'inspect','blend':'scene.blend'}, self.work, self.exe)
        result = blender_tools.execute(plan, self.work, self.exe, lambda:False, lambda p:p.kill(), timeout=10)
        self.assertIn('base_mesh_vertices', result)
        self.assertIn('scene.json', result)
        self.assertFalse((self.work / 'blender_renders').exists())
        self.assertEqual(self.source.read_bytes(), b'original geometry')


class BlenderRenderScriptTests(unittest.TestCase):
    def test_final_render_writes_one_png_from_active_camera_with_final_user_settings(self):
        import runpy
        import types
        camera = types.SimpleNamespace(type='CAMERA', name='Scene Camera')
        enum_items = [types.SimpleNamespace(identifier=value) for value in ('CYCLES','BLENDER_WORKBENCH')]
        render = types.SimpleNamespace(image_settings=types.SimpleNamespace(),
            bl_rna=types.SimpleNamespace(properties={'engine':types.SimpleNamespace(enum_items=enum_items)}))
        scene = types.SimpleNamespace(objects=[], camera=camera, render=render, cycles=types.SimpleNamespace())
        calls = []
        def render_still(**kwargs):
            calls.append((kwargs, scene.camera, scene.render.filepath))
            Path(scene.render.filepath).write_bytes(b'synthetic final PNG')
        bpy = types.SimpleNamespace(context=types.SimpleNamespace(scene=scene, preferences=types.SimpleNamespace(addons={})),
            app=types.SimpleNamespace(version=(4,2,0)), ops=types.SimpleNamespace(render=types.SimpleNamespace(render=render_still)))
        settings = {'width':640,'height':360,'resolution_percentage':75,'samples':23,
                    'denoise':False,'device':'CPU','time_limit_seconds':500}
        with tempfile.TemporaryDirectory() as tmp:
            cfg = {'action':'final_render','level':'cycles','render_settings':settings,
                   'output':tmp,'temp':tmp}
            with (mock.patch.dict(sys.modules, {'bpy':bpy, 'mathutils':types.SimpleNamespace(Vector=lambda value:value)}),
                  mock.patch.object(sys, 'argv', ['blender','--',json.dumps(cfg)])):
                with self.assertRaises(SystemExit) as exit_signal:
                    runpy.run_path(str(Path(__file__).resolve().parents[1] / 'blender_render.py'))
            self.assertEqual(exit_signal.exception.code, 0)
            outputs = list(Path(tmp).iterdir())
            self.assertEqual([path.name for path in outputs], ['final.png'])
            self.assertEqual(outputs[0].read_bytes(), b'synthetic final PNG')
            self.assertEqual(calls, [({'write_still':True}, camera, str(Path(tmp) / 'final.png'))])
            self.assertEqual(scene.camera, camera)
            self.assertEqual(scene.render.engine, 'CYCLES')
            self.assertEqual((scene.render.resolution_x,scene.render.resolution_y,scene.render.resolution_percentage), (640,360,75))
            self.assertEqual(scene.cycles.samples, 23)
            self.assertFalse(scene.cycles.use_denoising)
            self.assertEqual(scene.cycles.device, 'CPU')
            self.assertEqual(scene.render.image_settings.file_format, 'PNG')

    def test_final_render_fails_closed_without_camera_or_supported_engine_or_gpu(self):
        import runpy
        import types
        script = str(Path(__file__).resolve().parents[1] / 'blender_render.py')
        with tempfile.TemporaryDirectory() as tmp:
            render = types.SimpleNamespace(image_settings=types.SimpleNamespace(),
                bl_rna=types.SimpleNamespace(properties={'engine':types.SimpleNamespace(enum_items=[
                    types.SimpleNamespace(identifier='BLENDER_WORKBENCH')])}))
            scene = types.SimpleNamespace(objects=[], camera=None, render=render,
                display=types.SimpleNamespace(shading=types.SimpleNamespace()), cycles=types.SimpleNamespace())
            bpy = types.SimpleNamespace(context=types.SimpleNamespace(scene=scene),
                app=types.SimpleNamespace(version=(4,2,0)), ops=types.SimpleNamespace(render=types.SimpleNamespace(render=mock.Mock())))
            cfg = {'action':'final_render','level':'solid','output':tmp,'temp':tmp}
            with (mock.patch.dict(sys.modules, {'bpy':bpy, 'mathutils':types.SimpleNamespace(Vector=lambda value:value)}),
                  mock.patch.object(sys, 'argv', ['blender','--',json.dumps(cfg)])):
                with self.assertRaisesRegex(RuntimeError, 'active scene camera'):
                    runpy.run_path(script)
            bpy.ops.render.render.assert_not_called()

            cfg['level'] = 'eevee'
            with (mock.patch.dict(sys.modules, {'bpy':bpy, 'mathutils':types.SimpleNamespace(Vector=lambda value:value)}),
                  mock.patch.object(sys, 'argv', ['blender','--',json.dumps(cfg)])):
                with self.assertRaisesRegex(RuntimeError, 'Eevee engine is not supported'):
                    runpy.run_path(script)

            enum_items = [types.SimpleNamespace(identifier='CYCLES')]
            scene.camera = types.SimpleNamespace(type='CAMERA',name='Camera')
            scene.render.bl_rna.properties['engine'].enum_items = enum_items
            bpy.context.preferences = types.SimpleNamespace(addons={
                'cycles':types.SimpleNamespace(preferences=types.SimpleNamespace(devices=[]))})
            cfg.update({'action':'render','level':'cycles','views':[],
                        'render_settings':{'device':'GPU'}})
            with (mock.patch.dict(sys.modules, {'bpy':bpy, 'mathutils':types.SimpleNamespace(Vector=lambda value:value)}),
                  mock.patch.object(sys, 'argv', ['blender','--',json.dumps(cfg)])):
                with self.assertRaisesRegex(RuntimeError, 'no supported Cycles GPU'):
                    runpy.run_path(script)
            bpy.ops.render.render.assert_not_called()

    def test_selected_views_and_existing_cameras_all_render_in_one_run(self):
        import math
        import runpy
        import types

        class Vec:
            def __init__(self, values): self.v = tuple(values)
            def __getitem__(self, i): return self.v[i]
            def __add__(self, other): return Vec(a + b for a, b in zip(self.v, other.v))
            def __sub__(self, other): return Vec(a - b for a, b in zip(self.v, other.v))
            def __mul__(self, n): return Vec(x * n for x in self.v)
            @property
            def length(self): return math.sqrt(sum(x*x for x in self.v))
            def normalized(self): return self * (1 / self.length)
            def to_track_quat(self, *_): return types.SimpleNamespace(to_euler=lambda: (0, 0, 0))

        class Matrix:
            def __matmul__(self, vector): return vector

        for level, version, engine in [('solid', (4, 2, 0), 'BLENDER_WORKBENCH'),
                                       ('eevee', (4, 2, 0), 'BLENDER_EEVEE_NEXT'),
                                       ('eevee', (3, 6, 0), 'BLENDER_EEVEE'),
                                       ('cycles', (4, 2, 0), 'CYCLES')]:
            with self.subTest(level=level, version=version):
                mesh = types.SimpleNamespace(type='MESH', hide_render=False,
                    matrix_world=Matrix(), bound_box=[(-1, -1, -1), (1, 1, 1)])
                cameras = [types.SimpleNamespace(type='CAMERA', name='Cam A', hide_render=True),
                           types.SimpleNamespace(type='CAMERA', name='Cam B', hide_render=False)]
                shading = types.SimpleNamespace()
                render = types.SimpleNamespace(image_settings=types.SimpleNamespace())
                scene = types.SimpleNamespace(objects=[mesh, *cameras], render=render,
                    display=types.SimpleNamespace(shading=shading), cycles=types.SimpleNamespace(),
                    collection=types.SimpleNamespace(objects=types.SimpleNamespace(link=lambda obj:None)))
                seen = []
                from array import array
                class FakePixels:
                    def __init__(self, owner): self.owner = owner
                    def foreach_get(self, target):
                        target[:] = array('f', [0.3, 0.4, 0.5, 1.0]) * (self.owner.width * self.owner.height)
                    def foreach_set(self, values):
                        self.owner.pixel_count = len(values)
                        self.owner.has_white = any(v == 1.0 for v in values[0::4])
                class FakeImage:
                    def __init__(self, width=512, height=512):
                        self.width, self.height = width, height
                        self.pixels = FakePixels(self)
                    def scale(self, width, height): self.width, self.height = width, height
                    def update(self): pass
                    def save(self): Path(self.filepath_raw).write_bytes(b'atlas')
                created = []
                def new_image(_name, width, height, alpha):
                    image = FakeImage(width, height)
                    created.append(image)
                    return image
                images = types.SimpleNamespace(load=lambda *_args, **_kw:FakeImage(), new=new_image, remove=lambda _image:None)
                data = types.SimpleNamespace(cameras=types.SimpleNamespace(new=lambda _:types.SimpleNamespace()),
                    objects=types.SimpleNamespace(new=lambda *_:types.SimpleNamespace()), images=images)
                def fake_render(**_):
                    seen.append((scene.camera, render.filepath))
                    Path(render.filepath).write_bytes(b'tile')
                bpy = types.SimpleNamespace(context=types.SimpleNamespace(scene=scene), app=types.SimpleNamespace(version=version), data=data,
                    ops=types.SimpleNamespace(render=types.SimpleNamespace(render=fake_render)))
                with tempfile.TemporaryDirectory() as tmp:
                    config = {'level':level, 'views':['front', 'top'], 'output':tmp, 'temp':tmp}
                    with mock.patch.dict(sys.modules, {'bpy':bpy, 'mathutils':types.SimpleNamespace(Vector=Vec)}), \
                         mock.patch.object(sys, 'argv', ['blender', '--', json.dumps(config)]):
                        runpy.run_path(str(Path(__file__).resolve().parents[1] / 'blender_render.py'))
                    self.assertEqual([p.name for p in Path(tmp).glob('*.png')], ['atlas.png'])
                    labels = json.loads((Path(tmp) / 'atlas_labels.json').read_text(encoding='utf-8'))
                    self.assertEqual([item['label'] for item in labels], ['V01', 'V02', 'C001', 'C002'])
                    self.assertEqual(labels[2]['camera'], 'Cam A')
                self.assertEqual(scene.render.engine, engine)
                self.assertEqual(scene.render.resolution_x, 512)
                self.assertEqual(scene.render.resolution_y, 512)
                self.assertEqual(scene.render.resolution_percentage, 100)
                self.assertEqual(scene.render.image_settings.file_format, 'PNG')
                if level == 'cycles':
                    self.assertEqual(scene.cycles.samples, 16)
                    self.assertFalse(scene.cycles.use_denoising)
                    self.assertEqual(scene.cycles.device, 'CPU')
                self.assertEqual(len(seen), 4)
                self.assertEqual([item[0] for item in seen[-2:]], cameras)
                self.assertTrue(seen[0][1].endswith('tile_0000.png'))
                self.assertTrue(seen[1][1].endswith('tile_0001.png'))
                self.assertTrue(created[0].has_white, 'atlas must contain white label pixels')
                self.assertEqual(created[0].pixel_count, created[0].width * created[0].height * 4)
                if level == 'solid':
                    self.assertFalse(shading.show_shadows)
                    self.assertEqual(shading.light, 'FLAT')


class BlenderInspectionScriptTests(unittest.TestCase):
    def test_base_geometry_counts_and_complete_report_without_render(self):
        import runpy
        import types
        mesh = types.SimpleNamespace(vertices=[0] * 8, edges=[0] * 12, polygons=[0] * 6,
            loop_triangles=[0] * 12, materials=[types.SimpleNamespace(name='Mat')],
            calc_loop_triangles=mock.Mock())
        def obj(name, kind, data=None):
            return types.SimpleNamespace(name=name, type=kind, data=data, hide_render=False,
                location=(0, 0, 0), dimensions=(1, 2, 3), modifiers=[])
        scene = types.SimpleNamespace(name='Scene', frame_current=1,
            objects=[obj('Cube A', 'MESH', mesh), obj('Cube B', 'MESH', mesh), obj('Camera', 'CAMERA')])
        bpy = types.SimpleNamespace(context=types.SimpleNamespace(scene=scene),
                                    app=types.SimpleNamespace(version_string='test'))
        with tempfile.TemporaryDirectory() as tmp, \
             mock.patch.dict(sys.modules, {'bpy': bpy}), \
             mock.patch.object(sys, 'argv', ['blender', '--', json.dumps({'output': tmp})]):
            runpy.run_path(str(Path(__file__).resolve().parents[1] / 'blender_inspect.py'))
            info = json.loads((Path(tmp) / 'scene.json').read_text(encoding='utf-8'))
        self.assertEqual(info['objects_total'], 3)
        self.assertEqual(info['types']['CAMERA'], 1)
        self.assertEqual(info['base_mesh_vertices'], 16)
        self.assertEqual(info['base_mesh_edges'], 24)
        self.assertEqual(info['base_mesh_faces'], 12)
        self.assertEqual(info['base_mesh_triangles'], 24)
        self.assertEqual(len(info['objects']), 3)
        self.assertEqual(mesh.calc_loop_triangles.call_count, 2)

    def test_restore_version_is_retained_in_native_and_text_calls(self):
        args = {'action': 'restore', 'version': 'a' * 32}
        encoded = agent._tool_calls_to_text([{'function': {'name': 'blender', 'arguments': json.dumps(args)}}])
        self.assertEqual(agent.parse_tool_call(encoded)['args'], args)
        self.assertEqual(agent.parse_tool_call('blender ' + json.dumps(args))['args'], args)


if __name__ == '__main__':
    unittest.main()
