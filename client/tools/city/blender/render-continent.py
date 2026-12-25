"""Render the saved world without rebuilding or regenerating any asset."""
import bpy
import os
import sys
from mathutils import Vector
sys.path.insert(0, os.path.dirname(__file__))
from vertex_preview import apply_vertex_colors
apply_vertex_colors()
args=sys.argv[sys.argv.index('--')+1:] if '--' in sys.argv else []
out=args[0] if args else os.path.join(os.path.dirname(bpy.data.filepath),'continent-overview.png')
scene=bpy.context.scene
colliders=bpy.data.collections.get('colliders')
if colliders: colliders.hide_render=True
scene.render.engine='CYCLES'; scene.cycles.samples=24; scene.cycles.use_denoising=True
scene.render.resolution_x=1920; scene.render.resolution_y=1440; scene.render.resolution_percentage=100
if scene.world is None: scene.world=bpy.data.worlds.new('Mountain sea daylight')
scene.world.use_nodes=True
scene.world.node_tree.nodes['Background'].inputs['Color'].default_value=(.55,.67,.8,1)
scene.world.node_tree.nodes['Background'].inputs['Strength'].default_value=.6
sun=next((o for o in scene.objects if o.type=='LIGHT' and o.data.type=='SUN'),None)
if sun is None:
    bpy.ops.object.light_add(type='SUN',location=(0,0,2000))
    sun=bpy.context.object
sun.rotation_euler=(.4,-.5,-.35); sun.data.energy=2.6; sun.data.angle=.12
camera=scene.camera
if camera is None:
    bpy.ops.object.camera_add(location=(280,-3850,4300))
    camera=bpy.context.object
camera.location=(280,-3850,4300)
camera.rotation_euler=(Vector((0,0,40))-camera.location).to_track_quat('-Z','Y').to_euler()
camera.data.type='ORTHO'; camera.data.ortho_scale=5350; camera.data.clip_end=20000; scene.camera=camera
scene.view_settings.view_transform='Standard'
scene.render.image_settings.file_format='PNG'; scene.render.filepath=out
bpy.ops.wm.save_as_mainfile(filepath=bpy.data.filepath)
bpy.ops.render.render(write_still=True)
