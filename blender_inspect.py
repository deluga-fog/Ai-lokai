"""Blender background script: report scene/mesh data without rendering or saving."""
import json
import os
import sys
from collections import Counter

import bpy

scene = bpy.context.scene
counts = Counter()
vertices = edges = faces = triangles = 0
objects = []
for obj in scene.objects:
    counts[obj.type] += 1
    item = {'name': obj.name[:160], 'type': obj.type,
            'visible_in_render': not obj.hide_render,
            'location': [round(float(v), 4) for v in obj.location],
            'dimensions': [round(float(v), 4) for v in obj.dimensions]}
    if obj.type == 'MESH' and obj.data is not None:
        mesh = obj.data
        mesh.calc_loop_triangles()
        verts, eds, polys, tris = len(mesh.vertices), len(mesh.edges), len(mesh.polygons), len(mesh.loop_triangles)
        vertices += verts
        edges += eds
        faces += polys
        triangles += tris
        item.update(vertices=verts, edges=eds, faces=polys, triangles=tris,
                    materials=[m.name[:160] if m else '' for m in list(mesh.materials)[:20]],
                    modifiers=[{'name': m.name[:160], 'type': m.type} for m in list(obj.modifiers)[:20]])
    objects.append(item)
result = {
    'scene': scene.name, 'blender_version': bpy.app.version_string,
    'frame': scene.frame_current, 'objects_total': len(scene.objects),
    'types': dict(counts), 'base_mesh_vertices': vertices, 'base_mesh_edges': edges,
    'base_mesh_faces': faces, 'base_mesh_triangles': triangles,
    'counting': 'base mesh per object; shared meshes count per object; excludes modifier evaluation and instances',
    'objects': objects,
}
config = json.loads(sys.argv[sys.argv.index('--') + 1])
with open(os.path.join(config['output'], 'scene.json'), 'w', encoding='utf-8') as report:
    json.dump(result, report, ensure_ascii=False, indent=2)
summary = {k: v for k, v in result.items() if k != 'objects'}
summary['objects_preview'] = [{'name': x['name'][:60], 'type': x['type']} for x in objects[:5]]
summary['objects_omitted'] = max(0, len(objects) - 5)
print('BLENDER_INFO_JSON=' + json.dumps(summary, ensure_ascii=True, separators=(',', ':')), flush=True)
