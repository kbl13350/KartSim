# Shared Blender mesh/material/Tripo helpers, extracted from the v3 builder.
# Importing this module resets Blender and creates the scene collections.
# Coordinates: x east, y north, z up, metres, centred on the main fountain.
# Layout and terrain belong to continent.py / continent_scene.py. Materials carry
# properties the importer reads: kr_texture/kr_theme (official texture by
# name), kr_road (collision attributes as JSON), kr_alpha, kr_cull,
# kr_collider (invisible solid), kr_source (track folder of a texture).
import bpy
import json
import math
import os
import sys

from mathutils import Vector

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []


def opt(name, default=None):
    return argv[argv.index(name) + 1] if name in argv else default


PROPS_DIR = opt("--props")
TRIPO_DIR = opt("--tripo")
OUT_DIR = opt("--out", ".")
ASSETS_FILE = opt("--assets", os.path.join(os.path.dirname(TRIPO_DIR or "."), "assets.json"))

# ---------------------------------------------------------------- textures per theme
TEX = {
    "ground": {"village": "tilegrass", "forest": "F_tilegrass03", "ice": "ice_glacial terrain_A", "desert": "sand", "beach": "bc_sand01_j", "city": "cement_12"},
    "street": {"village": "cement04", "forest": "F_road01", "ice": "ice_mr_road01", "desert": "de_road02", "beach": "bc_road05", "city": "cement_12"},
    "fence": {"village": "fence12", "forest": "F_fence01", "ice": "fence_A", "desert": "fence_woodB", "beach": "bc_fence_01", "city": "fence12"},
}
TEX_THEME = {}  # texture name → theme folder it lives in
for _kind, _map in TEX.items():
    for _theme, _name in _map.items():
        TEX_THEME.setdefault(_name, _theme)
TEX_THEME.update({"cement08": "village", "cement_17": "village", "cement_16": "village", "cement_15": "village", "bc_road04": "beach", "b_side": "village", "fence01": "village", "fence00": "village",
                  "F_water00": "forest", "bc_sea03": "beach", "cement_14": "village", "F_grass09": "forest", "tilegrass": "village"})

# ---------------------------------------------------------------- scene reset
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.unit_settings.system = "METRIC"
scene.unit_settings.scale_length = 1.0


def collection(name, parent=None, hide=False):
    col = bpy.data.collections.new(name)
    (parent or scene.collection).children.link(col)
    if hide:
        col.hide_viewport = True
        col.hide_render = True
    return col


COL = {name: collection(name) for name in ["ground", "roads", "plaza", "props", "colliders", "water", "markers"]}
LIBRARY = collection("library", hide=True)

# ---------------------------------------------------------------- materials
_images = {}
_texture_files = {}
if PROPS_DIR and os.path.exists(os.path.join(PROPS_DIR, "textures.json")):
    for entry in json.load(open(os.path.join(PROPS_DIR, "textures.json"))):
        _texture_files[entry["name"]] = os.path.join(PROPS_DIR, "textures", entry["stem"] + ".png")


def load_image(path):
    if path in _images:
        return _images[path]
    if not os.path.exists(path):
        _images[path] = None
        return None
    image = bpy.data.images.load(path)
    image.colorspace_settings.name = "sRGB"
    _images[path] = image
    return image


def new_material(name, image=None, props=None, alpha=None, viewport=None):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    links = mat.node_tree.links
    bsdf = nodes.get("Principled BSDF")
    bsdf.inputs["Roughness"].default_value = 1.0
    bsdf.inputs["Specular IOR Level"].default_value = 0.0
    if image is not None:
        tex = nodes.new("ShaderNodeTexImage")
        tex.image = image
        tex.location = (-400, 200)
        links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
        if alpha:
            links.new(tex.outputs["Alpha"], bsdf.inputs["Alpha"])
    if viewport is not None:
        mat.diffuse_color = viewport
    if alpha:
        mat.surface_render_method = "BLENDED" if alpha == "blend" else "DITHERED"
    for key, value in (props or {}).items():
        mat[key] = value
    return mat


_theme_materials = {}


def theme_material(texture, road=None, alpha=None, cull=None, theme=None, source=None):
    """A material that the importer resolves to the official texture `texture`."""
    theme = theme or TEX_THEME.get(texture, "village")
    key = (texture, json.dumps(road, sort_keys=True) if road is not None else "", alpha or "", cull if cull is not None else -1, source or "")
    if key in _theme_materials:
        return _theme_materials[key]
    image = load_image(_texture_files.get(texture, os.path.join(PROPS_DIR or ".", "textures", texture + ".png")))
    props = {"kr_texture": texture, "kr_theme": theme, "kr_road": json.dumps(road) if road is not None else "", "kr_alpha": alpha or "", "kr_cull": cull if cull is not None else -1}
    if source:
        props["kr_source"] = source
    mat = new_material(f"{texture}{'#road' if road is not None else ''}{'#' + alpha if alpha else ''}", image, props, alpha)
    _theme_materials[key] = mat
    return mat


COLLIDER_MAT = new_material("kr_collider", None, {"kr_collider": 1}, None, (1.0, 0.0, 1.0, 0.25))
COLLIDER_MAT.surface_render_method = "BLENDED"
COLLIDER_MAT.node_tree.nodes["Principled BSDF"].inputs["Alpha"].default_value = 0.25

# ---------------------------------------------------------------- mesh builder


class Builder:
    def __init__(self):
        self.verts = []
        self.faces = []
        self.uvs = []
        self.colors = []

    def face(self, points, uvs, color=None):
        base = len(self.verts)
        self.verts.extend(points)
        self.faces.append(tuple(range(base, base + len(points))))
        self.uvs.extend(uvs)
        self.colors.extend([color or (1.0, 1.0, 1.0, 1.0)] * len(points))

    def quad(self, a, b, c, d, uv=((0, 0), (1, 0), (1, 1), (0, 1)), color=None):
        self.face([a, b, c, d], list(uv), color)

    def tri(self, a, b, c, uv=((0, 0), (1, 0), (1, 1)), color=None):
        self.face([a, b, c], list(uv), color)

    def build(self, name, material, col, location=(0, 0, 0)):
        if not self.faces:
            return None
        mesh = bpy.data.meshes.new(name)
        mesh.from_pydata([Vector(v) for v in self.verts], [], self.faces)
        uv_layer = mesh.uv_layers.new(name="UVMap")
        for loop in mesh.loops:
            uv_layer.data[loop.index].uv = self.uvs[loop.vertex_index]
        if any(c != (1.0, 1.0, 1.0, 1.0) for c in self.colors):
            attr = mesh.color_attributes.new(name="Color", type="FLOAT_COLOR", domain="POINT")
            for i, c in enumerate(self.colors):
                attr.data[i].color = c
        mesh.validate()
        mesh.update()
        mesh.materials.append(material)
        obj = bpy.data.objects.new(name, mesh)
        obj.location = location
        col.objects.link(obj)
        return obj


def strip(builder, pts, width, closed=False, z=0.0, uv_len=None, uv_across=(0.0, 1.0), color=None):
    """A ribbon of quads along a polyline; uv u across the width, v along the length."""
    n = len(pts)
    count = n if closed else n - 1
    uv_len = uv_len or width
    # per-point left offsets from averaged tangents
    left = []
    s = [0.0]
    for i in range(1, n):
        s.append(s[-1] + math.dist(pts[i], pts[i - 1]))
    for i in range(n):
        prev = pts[i - 1] if (closed or i > 0) else pts[i]
        nxt = pts[(i + 1) % n] if (closed or i < n - 1) else pts[i]
        tx, ty = nxt[0] - prev[0], nxt[1] - prev[1]
        length = math.hypot(tx, ty) or 1.0
        left.append((-ty / length, tx / length))
    for i in range(count):
        j = (i + 1) % n
        a = (pts[i][0] + left[i][0] * width / 2, pts[i][1] + left[i][1] * width / 2, z)
        b = (pts[i][0] - left[i][0] * width / 2, pts[i][1] - left[i][1] * width / 2, z)
        c = (pts[j][0] - left[j][0] * width / 2, pts[j][1] - left[j][1] * width / 2, z)
        d = (pts[j][0] + left[j][0] * width / 2, pts[j][1] + left[j][1] * width / 2, z)
        v0, v1 = s[i] / uv_len, (s[j] if j > i else s[-1] + math.dist(pts[i], pts[j])) / uv_len
        builder.quad(a, b, c, d, ((uv_across[0], v0), (uv_across[1], v0), (uv_across[1], v1), (uv_across[0], v1)), color)
    return left


def wall(builder, pts, height, side_offset, closed=False, z=0.0, uv_len=None, skip=None, flip=False, color=None):
    """Vertical quads along a polyline offset to one side (positive = left of travel)."""
    n = len(pts)
    count = n if closed else n - 1
    uv_len = uv_len or height * 2
    left = []
    for i in range(n):
        prev = pts[i - 1] if (closed or i > 0) else pts[i]
        nxt = pts[(i + 1) % n] if (closed or i < n - 1) else pts[i]
        tx, ty = nxt[0] - prev[0], nxt[1] - prev[1]
        length = math.hypot(tx, ty) or 1.0
        left.append((-ty / length, tx / length))
    s = 0.0
    for i in range(count):
        j = (i + 1) % n
        a2 = (pts[i][0] + left[i][0] * side_offset, pts[i][1] + left[i][1] * side_offset)
        b2 = (pts[j][0] + left[j][0] * side_offset, pts[j][1] + left[j][1] * side_offset)
        seg = math.dist(a2, b2)
        if skip and (skip(a2) or skip(b2)):
            s += seg
            continue
        v0, v1 = s / uv_len, (s + seg) / uv_len
        quad = [(a2[0], a2[1], z), (b2[0], b2[1], z), (b2[0], b2[1], z + height), (a2[0], a2[1], z + height)]
        uv = [(v0, 1), (v1, 1), (v1, 0), (v0, 0)]
        if flip:
            quad.reverse()
            uv.reverse()
        builder.face(quad, uv, color)
        s += seg


def disc(builder, cx, cy, r, segments, z=0.0, tile=10.0, r0=0.0):
    for i in range(segments):
        a0, a1 = 2 * math.pi * i / segments, 2 * math.pi * (i + 1) / segments
        p = [(cx + r0 * math.cos(a0), cy + r0 * math.sin(a0), z), (cx + r * math.cos(a0), cy + r * math.sin(a0), z), (cx + r * math.cos(a1), cy + r * math.sin(a1), z), (cx + r0 * math.cos(a1), cy + r0 * math.sin(a1), z)]
        uv = [(q[0] / tile, q[1] / tile) for q in p]
        if r0 > 0:
            builder.face(p, uv)
        else:
            builder.face([p[0], p[1], p[2]], [uv[0], uv[1], uv[2]])


def wedge(builder, r0, r1, a0, a1, z=0.0, tile=12.0, steps=None):
    """A sector of an annulus between angles a0..a1 (degrees), split into tiles."""
    steps = steps or max(2, int((a1 - a0) / 6))
    rings = max(2, int((r1 - r0) / 60))
    for i in range(steps):
        b0 = math.radians(a0 + (a1 - a0) * i / steps)
        b1 = math.radians(a0 + (a1 - a0) * (i + 1) / steps)
        for k in range(rings):
            q0 = r0 + (r1 - r0) * k / rings
            q1 = r0 + (r1 - r0) * (k + 1) / rings
            p = [(q0 * math.cos(b0), q0 * math.sin(b0), z), (q1 * math.cos(b0), q1 * math.sin(b0), z), (q1 * math.cos(b1), q1 * math.sin(b1), z), (q0 * math.cos(b1), q0 * math.sin(b1), z)]
            builder.face(p, [(v[0] / tile, v[1] / tile) for v in p])


def grid_region(builder, x0, y0, x1, y1, cell, z=0.0, tile=12.0, inside=None):
    nx, ny = max(1, int((x1 - x0) / cell)), max(1, int((y1 - y0) / cell))
    for i in range(nx):
        for j in range(ny):
            ax, ay = x0 + (x1 - x0) * i / nx, y0 + (y1 - y0) * j / ny
            bx, by = x0 + (x1 - x0) * (i + 1) / nx, y0 + (y1 - y0) * (j + 1) / ny
            if inside and not inside((ax + bx) / 2, (ay + by) / 2):
                continue
            p = [(ax, ay, z), (bx, ay, z), (bx, by, z), (ax, by, z)]
            builder.face(p, [(v[0] / tile, v[1] / tile) for v in p])


def box_mesh(builder, w, d, h, z0=0.0):
    x, y = w / 2, d / 2
    c = [(-x, -y, z0), (x, -y, z0), (x, y, z0), (-x, y, z0), (-x, -y, z0 + h), (x, -y, z0 + h), (x, y, z0 + h), (-x, y, z0 + h)]
    uv = [(0, 0), (1, 0), (1, 1), (0, 1)]
    for f in [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]:
        builder.face([c[i] for i in f], uv)


def cylinder_mesh(builder, r, h, segments=16):
    for i in range(segments):
        a0, a1 = 2 * math.pi * i / segments, 2 * math.pi * (i + 1) / segments
        p0, p1 = (r * math.cos(a0), r * math.sin(a0)), (r * math.cos(a1), r * math.sin(a1))
        builder.face([(p0[0], p0[1], 0), (p1[0], p1[1], 0), (p1[0], p1[1], h), (p0[0], p0[1], h)], [(0, 0), (1, 0), (1, 1), (0, 1)])
    builder.face([(r * math.cos(2 * math.pi * i / segments), r * math.sin(2 * math.pi * i / segments), h) for i in range(segments)][::-1], [(0, 0)] * segments)


# ---------------------------------------------------------------- geometry helpers
def polar(r, deg):
    return (r * math.cos(math.radians(deg)), r * math.sin(math.radians(deg)))


def arc(r, a0, a1, step_deg=3.0):
    n = max(2, int(abs(a1 - a0) / step_deg))
    return [polar(r, a0 + (a1 - a0) * i / n) for i in range(n + 1)]


def line(p, q, step=10.0):
    n = max(1, int(math.dist(p, q) / step))
    return [(p[0] + (q[0] - p[0]) * i / n, p[1] + (q[1] - p[1]) * i / n) for i in range(n + 1)]


def circle(r, step_deg=3.0):
    return [polar(r, i * step_deg) for i in range(int(360 / step_deg))]


def dist_to_polyline(p, pts, closed=False):
    best = 1e9
    n = len(pts)
    for i in range(n if closed else n - 1):
        a, b = pts[i], pts[(i + 1) % n]
        abx, aby = b[0] - a[0], b[1] - a[1]
        t = ((p[0] - a[0]) * abx + (p[1] - a[1]) * aby) / (abx * abx + aby * aby or 1)
        t = max(0.0, min(1.0, t))
        best = min(best, math.dist(p, (a[0] + abx * t, a[1] + aby * t)))
    return best


# ---------------------------------------------------------------- props (Tripo library)
ASSETS = {}
if ASSETS_FILE and os.path.exists(ASSETS_FILE):
    for a in json.load(open(ASSETS_FILE)):
        ASSETS[a["id"]] = a
_templates = {}
_collider_meshes = {}
PLACED = []


def _import_glb(path):
    before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=path)
    return [o for o in bpy.data.objects if o not in before]


def template(asset_id):
    """The library object of an asset (imported once, scaled, re-anchored, decimated, textures shrunk)."""
    if asset_id in _templates:
        return _templates[asset_id]
    asset = ASSETS.get(asset_id)
    path = os.path.join(TRIPO_DIR or "", f"{asset_id}.glb")
    obj = None
    if asset and os.path.exists(path):
        objects = _import_glb(path)
        meshes = [o for o in objects if o.type == "MESH"]
        if meshes:
            bpy.ops.object.select_all(action="DESELECT")
            for o in meshes:
                o.select_set(True)
            bpy.context.view_layer.objects.active = meshes[0]
            if len(meshes) > 1:
                bpy.ops.object.join()
            obj = bpy.context.view_layer.objects.active
            bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
            for o in objects:
                if o is not obj and o.name in bpy.data.objects:
                    bpy.data.objects.remove(o, do_unlink=True)
            # scale to the designed size (uniform, fits inside the box) and anchor at the footprint centre, z=0
            xs = [v.co.x for v in obj.data.vertices]
            ys = [v.co.y for v in obj.data.vertices]
            zs = [v.co.z for v in obj.data.vertices]
            size = (max(xs) - min(xs) or 1, max(ys) - min(ys) or 1, max(zs) - min(zs) or 1)
            target = asset["size"]
            if asset.get("fit") == "stretch":
                sx, sy, sz = target[0] / size[0], target[1] / size[1], target[2] / size[2]
            else:
                sx = sy = sz = min(target[0] / size[0], target[1] / size[1], target[2] / size[2])
            cx, cy, z0 = (max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2, min(zs)
            for v in obj.data.vertices:
                v.co = ((v.co.x - cx) * sx, (v.co.y - cy) * sy, (v.co.z - z0) * sz)
            if asset.get("sink") or asset.get("collider") == "mesh":
                # a structure the road runs through: sink it so the inside floor sits just under the road
                w, d, h = target
                inner = [v.co.z for v in obj.data.vertices if abs(v.co.x) < w * 0.3 and abs(v.co.y) < d * 0.3 and v.co.z < h * 0.35]
                floor_top = (max(inner) if inner else 0.0) + 0.15
                obj["kr_floor"] = floor_top
                for v in obj.data.vertices:
                    v.co.z -= floor_top
            # decimate above the budget
            if len(obj.data.polygons) > asset["faces"] * 1.3:
                mod = obj.modifiers.new("decimate", "DECIMATE")
                mod.ratio = asset["faces"] / len(obj.data.polygons)
                bpy.ops.object.modifier_apply(modifier=mod.name)
            # textures to 512 px, materials marked for the importer
            for slot in obj.material_slots:
                mat = slot.material
                if not mat:
                    continue
                mat["kr_tripo"] = asset_id
                if asset.get("collider") == "mesh":
                    mat["kr_road"] = "{}"
                if mat.use_nodes:
                    for node in mat.node_tree.nodes:
                        if node.type == "TEX_IMAGE" and node.image and max(node.image.size) > 512:
                            node.image.scale(512, 512)
            obj.name = f"lib_{asset_id}"
            obj.data.name = f"lib_{asset_id}"
    if obj is None:
        # placeholder box when the asset has not been generated yet
        size = asset["size"] if asset else [6, 6, 6]
        b = Builder()
        box_mesh(b, size[0], size[1], size[2])
        obj = b.build(f"lib_{asset_id}", theme_material("cement_14", road=None), LIBRARY)
        obj["kr_placeholder"] = 1
    for c in list(obj.users_collection):
        c.objects.unlink(obj)
    LIBRARY.objects.link(obj)
    obj.hide_render = True
    _templates[asset_id] = obj
    return obj


def collider_mesh(asset_id):
    if asset_id in _collider_meshes:
        return _collider_meshes[asset_id]
    asset = ASSETS.get(asset_id, {"size": [6, 6, 6], "collider": "box"})
    kind = asset.get("collider", "box")
    tmpl = template(asset_id)
    xs = [v.co.x for v in tmpl.data.vertices]
    ys = [v.co.y for v in tmpl.data.vertices]
    zs = [v.co.z for v in tmpl.data.vertices]
    w, d, h = (max(xs) - min(xs)), (max(ys) - min(ys)), (max(zs) - min(zs))
    b = Builder()
    if kind == "box":
        box_mesh(b, w * 0.92, d * 0.92, h)
    elif kind == "cylinder":
        cylinder_mesh(b, max(w, d) / 2 * 0.9, h, 16)
    elif kind == "post":
        box_mesh(b, min(1.4, w), min(1.4, d), h)
    else:
        _collider_meshes[asset_id] = None
        return None
    mesh = bpy.data.meshes.new(f"col_{asset_id}")
    mesh.from_pydata([Vector(v) for v in b.verts], [], b.faces)
    mesh.validate()
    mesh.update()
    mesh.materials.append(COLLIDER_MAT)
    _collider_meshes[asset_id] = mesh
    return mesh


def place(asset_id, x, y, yaw=0.0, col=None, z=0.0, scale=1.0, record=True):
    tmpl = template(asset_id)
    obj = tmpl.copy()
    obj.name = f"{asset_id}.{len(PLACED):04d}"
    obj.location = (x, y, z)
    obj.rotation_euler = (0, 0, math.radians(yaw))
    obj.scale = (scale, scale, scale)
    obj.hide_render = False
    (col or COL["props"]).objects.link(obj)
    cm = collider_mesh(asset_id)
    if cm is not None:
        c = bpy.data.objects.new(f"col_{obj.name}", cm)
        c.location = (x, y, z)
        c.rotation_euler = (0, 0, math.radians(yaw))
        c.scale = (scale, scale, scale)
        c.display_type = "WIRE"
        COL["colliders"].objects.link(c)
    if record:
        PLACED.append((asset_id, x, y))
    return obj


def along(pts, spacing, closed=False, start=0.0):
    """Points every `spacing` m along a polyline with the tangent angle (degrees)."""
    out = []
    n = len(pts)
    count = n if closed else n - 1
    s_next = start
    s = 0.0
    for i in range(count):
        a, b = pts[i], pts[(i + 1) % n]
        seg = math.dist(a, b)
        while s_next <= s + seg and seg > 0:
            t = (s_next - s) / seg
            out.append(((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t), math.degrees(math.atan2(b[1] - a[1], b[0] - a[0]))))
            s_next += spacing
        s += seg
    return out
