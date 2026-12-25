"""Make Blender's saved viewport/render match glTF's vertex-colour multiply."""
import bpy


def apply_vertex_colors():
    for obj in bpy.data.objects:
        if obj.type != 'MESH' or not obj.data.color_attributes:
            continue
        attribute = obj.data.color_attributes.active_color
        if attribute is None:
            continue
        for mat in obj.data.materials:
            if mat is None or not mat.use_nodes:
                continue
            nodes, links = mat.node_tree.nodes, mat.node_tree.links
            if nodes.get('Preview vertex colour'):
                continue
            bsdf = nodes.get('Principled BSDF')
            if bsdf is None:
                continue
            base = bsdf.inputs['Base Color']
            previous = base.links[0].from_socket if base.is_linked else None
            colour = nodes.new('ShaderNodeVertexColor')
            colour.layer_name = attribute.name
            multiply = nodes.new('ShaderNodeMixRGB')
            multiply.name = 'Preview vertex colour'
            multiply.blend_type = 'MULTIPLY'
            multiply.inputs[0].default_value = 1
            if previous:
                links.new(previous, multiply.inputs[1])
            else:
                multiply.inputs[1].default_value = base.default_value
            links.new(colour.outputs['Color'], multiply.inputs[2])
            links.new(multiply.outputs['Color'], base)
