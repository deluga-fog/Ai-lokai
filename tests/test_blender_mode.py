import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import agent
import blender_tools
import pick_model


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

    def test_choose_mode_remembers_path_and_reprompts_if_missing(self):
        self.assertEqual(pick_model.parse_work_mode('3'), 'blender')
        config = self.root / 'blender_path.txt'
        with mock.patch.object(pick_model, 'BLENDER_PATH_FILE', config), mock.patch('builtins.input') as prompt:
            self.assertEqual(pick_model.ensure_blender_path(), self.exe)
            prompt.assert_not_called()
            config.unlink()
            prompt.return_value = '"' + str(self.exe) + '"'
            self.assertEqual(pick_model.ensure_blender_path(), self.exe)
            self.assertEqual(config.read_text(encoding='utf-8'), str(self.exe))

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

    def test_tool_is_visible_only_in_blender_mode(self):
        with mock.patch.object(agent, 'PROMPT_MODE', False), mock.patch.object(agent, 'BLENDER_MODE', True):
            self.assertIn('blender', [(x['function']['name']) for x in agent._tools_schema_for_mode()])
        with mock.patch.object(agent, 'PROMPT_MODE', False), mock.patch.object(agent, 'BLENDER_MODE', False):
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
                    display=types.SimpleNamespace(shading=shading),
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
