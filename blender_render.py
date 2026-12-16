"""Blender background script: one labelled atlas, no changes saved to the scene."""
import json
import math
import os
import sys
from array import array

import bpy
from mathutils import Vector

# 5x7 bitmap lettering: self-contained, works in background without GPU/font APIs.
FONT = {
    'A':('01110','10001','10001','11111','10001','10001','10001'),
    'B':('11110','10001','10001','11110','10001','10001','11110'),
    'C':('01111','10000','10000','10000','10000','10000','01111'),
    'D':('11110','10001','10001','10001','10001','10001','11110'),
    'E':('11111','10000','10000','11110','10000','10000','11111'),
    'F':('11111','10000','10000','11110','10000','10000','10000'),
    'G':('01111','10000','10000','10111','10001','10001','01111'),
    'H':('10001','10001','10001','11111','10001','10001','10001'),
    'I':('11111','00100','00100','00100','00100','00100','11111'),
    'J':('00111','00010','00010','00010','10010','10010','01100'),
    'K':('10001','10010','10100','11000','10100','10010','10001'),
    'L':('10000','10000','10000','10000','10000','10000','11111'),
    'M':('10001','11011','10101','10101','10001','10001','10001'),
    'N':('10001','11001','10101','10011','10001','10001','10001'),
    'O':('01110','10001','10001','10001','10001','10001','01110'),
    'P':('11110','10001','10001','11110','10000','10000','10000'),
    'Q':('01110','10001','10001','10001','10101','10010','01101'),
    'R':('11110','10001','10001','11110','10100','10010','10001'),
    'S':('01111','10000','10000','01110','00001','00001','11110'),
    'T':('11111','00100','00100','00100','00100','00100','00100'),
    'U':('10001','10001','10001','10001','10001','10001','01110'),
    'V':('10001','10001','10001','10001','10001','01010','00100'),
    'W':('10001','10001','10001','10101','10101','10101','01010'),
    'X':('10001','10001','01010','00100','01010','10001','10001'),
    'Y':('10001','10001','01010','00100','00100','00100','00100'),
    'Z':('11111','00001','00010','00100','01000','10000','11111'),
    '0':('01110','10001','10011','10101','11001','10001','01110'),
    '1':('00100','01100','00100','00100','00100','00100','01110'),
    '2':('01110','10001','00001','00010','00100','01000','11111'),
    '3':('11110','00001','00001','01110','00001','00001','11110'),
    '4':('00010','00110','01010','10010','11111','00010','00010'),
    '5':('11111','10000','10000','11110','00001','00001','11110'),
    '6':('01110','10000','10000','11110','10001','10001','01110'),
    '7':('11111','00001','00010','00100','01000','01000','01000'),
    '8':('01110','10001','10001','01110','10001','10001','01110'),
    '9':('01110','10001','10001','01111','00001','00001','01110'),
    '_':('00000','00000','00000','00000','00000','00000','11111'),
    ' ':('00000',)*7,
}


def draw_label(pixels, width, height, x, y, text):
    """Draw upward from y, clipping within the atlas; Blender pixels start at bottom left."""
    scale = 2
    for index, char in enumerate(text.upper()):
        glyph = FONT.get(char, FONT[' '])
        for row, bits in enumerate(glyph):
            for col, bit in enumerate(bits):
                if bit != '1':
                    continue
                for dy in range(scale):
                    for dx in range(scale):
                        px = x + index * 6 * scale + col * scale + dx
                        py = y + (6 - row) * scale + dy
                        if 0 <= px < width and 0 <= py < height:
                            start = (py * width + px) * 4
                            pixels[start:start + 4] = array('f', (1, 1, 1, 1))


config = json.loads(sys.argv[sys.argv.index('--') + 1])
scene = bpy.context.scene
level = config['level']
if level == 'solid':
    scene.render.engine = 'BLENDER_WORKBENCH'
    scene.display.shading.light = 'FLAT'
    scene.display.shading.show_shadows = False
    scene.display.shading.show_cavity = False
elif level == 'eevee':
    scene.render.engine = 'BLENDER_EEVEE_NEXT' if bpy.app.version >= (4, 2, 0) else 'BLENDER_EEVEE'
elif level == 'cycles':
    scene.render.engine = 'CYCLES'
else:
    raise ValueError('Unknown renderer')
scene.render.resolution_x = 512
scene.render.resolution_y = 512
scene.render.resolution_percentage = 100
scene.render.image_settings.file_format = 'PNG'

points = []
for obj in scene.objects:
    if obj.type in {'MESH', 'CURVE', 'SURFACE', 'FONT', 'META'} and not obj.hide_render:
        points.extend(obj.matrix_world @ Vector(corner) for corner in obj.bound_box)
views = config['views']
cameras = [obj for obj in scene.objects if obj.type == 'CAMERA']
if views and not points:
    print('No renderable objects: standard views skipped.', flush=True)
    views = []
count = len(views) + len(cameras)
if not count:
    raise RuntimeError('No renderable objects or scene cameras found')
if count > 256:
    raise RuntimeError('Atlas supports at most 256 views and scene cameras')
cols = math.ceil(math.sqrt(count))
rows = math.ceil(count / cols)
label_height = 20
tile = min(384, 1536 // cols, 1536 // rows - label_height)
if tile < 32:
    raise RuntimeError('Too many views for a readable atlas')
width, height = cols * tile, rows * (tile + label_height)
atlas = array('f', (0.06, 0.07, 0.09, 1.0)) * (width * height)
labels = []


def render_tile(index, label):
    path = os.path.join(config['temp'], f'tile_{index:04d}.png')
    scene.render.filepath = path
    bpy.ops.render.render(write_still=True)
    image = bpy.data.images.load(path, check_existing=False)
    try:
        image.scale(tile, tile)
        pixels = array('f', [0.0]) * (tile * tile * 4)
        image.pixels.foreach_get(pixels)
        col, row = index % cols, index // cols
        x = col * tile
        # The first rendered view is shown in the upper-left corner.
        y = height - (row + 1) * (tile + label_height)
        for line in range(tile):
            start = ((y + line) * width + x) * 4
            atlas[start:start + tile * 4] = pixels[line * tile * 4:(line + 1) * tile * 4]
        draw_label(atlas, width, height, x + 4, y + tile + 3, label[:max(1, (tile - 8) // 12)])
    finally:
        bpy.data.images.remove(image)
    os.unlink(path)


if points:
    low = Vector(tuple(min(p[i] for p in points) for i in range(3)))
    high = Vector(tuple(max(p[i] for p in points) for i in range(3)))
    center = (low + high) * 0.5
    radius = max((high - low).length * 0.5, 0.5)
    directions = {
        'front': (0, -1, 0), 'back': (0, 1, 0),
        'left': (-1, 0, 0), 'right': (1, 0, 0),
        'top': (0, 0, 1), 'bottom': (0, 0, -1),
        'front_left': (-1, -1, 0.6), 'front_right': (1, -1, 0.6),
        'back_left': (-1, 1, 0.6), 'back_right': (1, 1, 0.6),
    }
    data = bpy.data.cameras.new('Agent temporary camera')
    temp = bpy.data.objects.new('Agent temporary camera', data)
    scene.collection.objects.link(temp)
    data.type = 'ORTHO'
    data.ortho_scale = radius * 2.5
    data.clip_end = max(1000, radius * 20)
    for index, view in enumerate(views):
        direction = Vector(directions[view]).normalized()
        temp.location = center + direction * radius * 4
        temp.rotation_euler = (center - temp.location).to_track_quat('-Z', 'Y').to_euler()
        scene.camera = temp
        render_tile(index, f'V{index + 1:02d} {view}')
        labels.append({'label': f'V{index + 1:02d}', 'view': view})
        print(f'ATLAS V{index + 1:02d} = {view.upper()}', flush=True)
for index, camera in enumerate(cameras):
    scene.camera = camera
    render_tile(len(views) + index, f'C{index + 1:03d}')
    labels.append({'label': f'C{index + 1:03d}', 'camera': camera.name})
    print(f'ATLAS C{index + 1:03d} = {camera.name}', flush=True)
image = bpy.data.images.new('Agent atlas', width=width, height=height, alpha=True)
try:
    image.pixels.foreach_set(atlas)
    image.update()
    image.filepath_raw = os.path.join(config['output'], 'atlas.png')
    image.file_format = 'PNG'
    image.save()
finally:
    bpy.data.images.remove(image)
with open(os.path.join(config['output'], 'atlas_labels.json'), 'w', encoding='utf-8') as manifest:
    json.dump(labels, manifest, ensure_ascii=False, indent=2)
print('ATLAS ' + os.path.join(config['output'], 'atlas.png'), flush=True)
