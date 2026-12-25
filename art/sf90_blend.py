"""Import Ferrari SF90 Stradale GLB into Blender, configure materials/panels
for full STR1 coachwork & damage deformation, save art/FerrariSF90.blend,
and export public/models/sf90.car (+ sf90-lite.car).

Blender CLI:
    "C:\\Program Files\\Blender Foundation\\Blender 5.3\\blender.exe" -b --factory-startup --threads 2 --python-exit-code 1 --python art/sf90_blend.py
"""
import math
import struct
import sys
from math import cos, sin, sqrt
from pathlib import Path

import bmesh
import bpy
import mathutils
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree
import numpy as np


ROOT = Path(__file__).resolve().parents[1]
GLB_PATH = ROOT / 'public' / 'models' / 'sf90.glb'
BLEND_PATH = ROOT / 'art' / 'FerrariSF90.blend'
OUT_CAR = ROOT / 'public' / 'models' / 'sf90.car'
OUT_LITE = ROOT / 'public' / 'models' / 'sf90-lite.car'
OUT_DETAIL = ROOT / 'public' / 'models' / 'sf90-detail.glb'

args = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
FAST = 'quick' in args

# Shared Strada STR1 finish IDs matching coachwork.py & motor.js finishColor(m)
MATS = [
    ('Lacquer · Rosso Corsa', (.49, .045, .009), .84, .21),      # 0 PAINT
    ('Smoked crystal', (.012, .026, .037), .65, .09),            # 1 GLASS
    ('Satin black · Nero', (.008, .009, .012), .35, .34),        # 2 PIANO
    ('Ceramic dark', (.002, .0025, .003), .15, .58),             # 3 DARK
    ('Forged silver', (.40, .42, .45), .92, .19),                # 4 SILVER
    ('Chrome billet', (.72, .72, .72), 1.0, .12),                # 5 CHROME
    ('Pirelli rubber', (.011, .011, .012), .08, .66),            # 6 TIRE
    ('Ruby tail lens', (.22, .001, .004), .51, .22),             # 7 RUBY
    ('Stop lamp', (1.0, .009, .002), .05, .16),                  # 8 STOP
    ('Tail LED', (1.0, .023, .005), .12, .20),                   # 9 LED
    ('Running / Beam LED', (.84, .94, 1.0), .15, .18),           # 10 WHITE
    ('Registration enamel', (.78, .78, .74), .10, .38),          # 11 IVORY
    ('Cobalt plate band', (.004, .04, .32), .14, .31),           # 12 BLUE
    ('Scuderia gold', (.95, .634, .038), .32, .19),              # 13 GOLD
    ('Carbon weave', (.024, .025, .026), .46, .29),              # 14 CARBON
    ('Forged graphite', (.058, .065, .074), .87, .25),           # 15 ALLOY
    ('Brembo caliper', (.65, .019, .008), .45, .31),             # 16 RED
    ('Brake steel', (.14, .14, .12), .80, .36),                  # 17 STEEL
    ('Cabin accent', (.035, .034, .032), .70, .32),              # 18 ACCENT
]
(
    PAINT, GLASS, PIANO, DARK, SILVER, CHROME, TIRE, RUBY, STOP,
    LED, WHITE, IVORY, BLUE, GOLD, CARBON, ALLOY, RED, STEEL, ACCENT
) = range(len(MATS))

OFFSET = 0.848
REAR_RADIUS = 0.352
FRONT_RADIUS = 0.349
REAR_AXLE = -1.524   # Blender +Y forward -> -1.524 aft
FRONT_AXLE = 1.129   # Blender +Y forward -> +1.129 front
TAIL_POS = -2.370    # Blender +Y forward -> -2.370 rear tail

STEER_CENTER = Vector((-0.3464, 0.3289, 0.7325))
STEER_TILT = 0.3057


def clamp(x, a=0.0, b=1.0):
    return b if x > b else (a if x < a else x)


def make_str1_materials():
    str1_mats = []
    for mid, (name, rgb, metal, rough) in enumerate(MATS):
        key = f'{mid:02d} · {name}'
        mat = bpy.data.materials.new(key)
        mat['STR1 finish'] = mid
        mat.diffuse_color = (*rgb, 1.0)
        mat.metallic = metal
        mat.roughness = rough
        mat.use_nodes = True
        bsdf = mat.node_tree.nodes.get('Principled BSDF')
        bsdf.inputs['Base Color'].default_value = (*rgb, 1.0)
        bsdf.inputs['Metallic'].default_value = metal
        bsdf.inputs['Roughness'].default_value = rough
        if mid in (PAINT, GLASS, PIANO, RUBY, CARBON):
            bsdf.inputs['Coat Weight'].default_value = 0.65
            bsdf.inputs['Coat Roughness'].default_value = 0.115
        if mid in (LED, WHITE, STOP):
            bsdf.inputs['Emission Color'].default_value = (*rgb, 1.0)
            bsdf.inputs['Emission Strength'].default_value = 2.2 if mid != STOP else 0.45
        str1_mats.append(mat)
    return str1_mats


def find_tex_image(sock):
    if not sock or not sock.is_linked:
        return None
    stack = [sock.links[0].from_node]
    seen = set()
    while stack:
        n = stack.pop()
        if n in seen:
            continue
        seen.add(n)
        if n.type == 'TEX_IMAGE' and n.image:
            return n.image
        for inp in n.inputs:
            for lk in inp.links:
                stack.append(lk.from_node)
    return None


def image_cache(mat):
    """Cache decoded RGBA arrays for a GLTF material's textures."""
    cache = {'bc': None, 'mr': None, 'em': None, 'al': None, 'const_bc': (0.2, 0.2, 0.2, 1.0)}
    if not mat or not mat.use_nodes or not mat.node_tree:
        return cache
    bsdf = next((n for n in mat.node_tree.nodes if n.type == 'BSDF_PRINCIPLED'), None)
    if not bsdf:
        return cache

    def load_arr(sock):
        img = find_tex_image(sock)
        if not img:
            return None
        w, h = img.size
        if w == 0 or h == 0:
            return None
        arr = np.array(img.pixels[:], dtype=np.float32).reshape(h, w, 4)
        return (w, h, arr)

    cache['bc'] = load_arr(bsdf.inputs.get('Base Color'))
    cache['mr'] = load_arr(bsdf.inputs.get('Roughness') or bsdf.inputs.get('Metallic'))
    cache['em'] = load_arr(bsdf.inputs.get('Emission Color'))
    cache['al'] = load_arr(bsdf.inputs.get('Alpha'))
    bc_sock = bsdf.inputs.get('Base Color')
    if bc_sock and not bc_sock.is_linked:
        cache['const_bc'] = tuple(bc_sock.default_value)
    return cache


def sample(tex, u, v):
    if tex is None:
        return None
    w, h, arr = tex
    iu = min(w - 1, max(0, int((u % 1.0) * w)))
    iv = min(h - 1, max(0, int((v % 1.0) * h)))
    return arr[iv, iu]


def classify_polygon(ob_name, orig_mat_name, center, bc_rgba, mr_rgba, em_rgba, al_rgba, is_wheel=False):
    x, y, z = center.x, center.y, center.z
    mlow = orig_mat_name.lower()

    if is_wheel:
        if 'wheel1a' in mlow:
            # Tire rubber vs outer machined lip (if any inside r < 0.258)
            r = math.hypot(y, z)
            if r < 0.257 and bc_rgba is not None:
                lum = 0.2126 * bc_rgba[0] + 0.7152 * bc_rgba[1] + 0.0722 * bc_rgba[2]
                if lum > 0.30:
                    return SILVER
            return TIRE
        if 'tire_disk' in mlow:
            r = math.hypot(y, z)
            return STEEL if r >= 0.130 else ALLOY
        if 'tire_hub' in mlow:
            r = math.hypot(y, z)
            metal = float(mr_rgba[2]) if mr_rgba is not None else 0.7
            lum = (0.2126 * bc_rgba[0] + 0.7152 * bc_rgba[1] + 0.0722 * bc_rgba[2]) if bc_rgba is not None else 0.35
            if r < 0.048 and bc_rgba is not None:
                # Center cap emblem
                if bc_rgba[0] > 0.35 and bc_rgba[1] > 0.25 and bc_rgba[2] < 0.22:
                    return GOLD
                if lum < 0.14:
                    return PIANO
            if metal > 0.45 and lum > 0.25:
                return SILVER
            return ALLOY
        if 'tire_brake' in mlow:
            if bc_rgba is not None and bc_rgba[0] > 0.20 and bc_rgba[0] > bc_rgba[1] * 1.4:
                return RED
            return ALLOY

    if 'caliper' in mlow or 'brake' in mlow:
        if bc_rgba is not None and bc_rgba[0] > 0.20 and bc_rgba[0] > bc_rgba[1] * 1.4:
            return RED
        return ALLOY

    if 'rossO' in orig_mat_name or 'ROSSO_CORSA' in orig_mat_name:
        return PAINT
    if 'nero' in mlow:
        return PIANO
    if 'carbon' in mlow:
        return CARBON
    if 'red_glass' in mlow:
        return RUBY
    if 'light_glass' in mlow:
        return GLASS
    if 'glass1' in mlow:
        a = float(al_rgba[3]) if al_rgba is not None else (float(bc_rgba[3]) if bc_rgba is not None else 0.05)
        return GLASS if a < 0.65 else DARK
    if 'lights1' in mlow:
        em_lum = max(em_rgba[0], em_rgba[1], em_rgba[2]) if em_rgba is not None else 0.0
        if em_lum > 0.12:
            if y > 0.0:
                return WHITE
            # Rear emitters: center high brake strip -> STOP, outer rings/bars -> LED/STOP
            if abs(x) < 0.25 and z > 0.84:
                return STOP
            return LED if abs(x) > 0.46 else STOP
        lum = (0.2126 * bc_rgba[0] + 0.7152 * bc_rgba[1] + 0.0722 * bc_rgba[2]) if bc_rgba is not None else 0.1
        return CHROME if lum > 0.35 else DARK
    if 'chassis' in mlow or 'grid' in mlow:
        return DARK

    lum = (0.2126 * bc_rgba[0] + 0.7152 * bc_rgba[1] + 0.0722 * bc_rgba[2]) if bc_rgba is not None else 0.15
    metal = float(mr_rgba[2]) if mr_rgba is not None else (0.75 if 'ext' in mlow else 0.15)
    if 'engine' in ob_name.lower():
        if bc_rgba is not None and bc_rgba[0] > 0.38 and bc_rgba[0] > bc_rgba[1] * 1.75 and bc_rgba[0] > bc_rgba[2] * 1.75:
            return RED
        if abs(x) > 0.22 or lum < 0.35:
            return DARK if lum < 0.25 else ACCENT
        return STEEL if lum < 0.55 else ALLOY
    if 'steeringwheel' not in ob_name.lower() and ('details_int' in mlow or ('details_mat' in mlow and -0.65 < y < 0.95 and abs(x) < 0.76 and 0.30 < z < 1.00)):
        # Cockpit leather, vents, alcantara and digital gauge cluster (avoid checkerboard yellow polygons on screens)
        if bc_rgba is not None and bc_rgba[0] > 0.45 and bc_rgba[0] > bc_rgba[1] * 2.0 and bc_rgba[0] > bc_rgba[2] * 2.0:
            return RED
        if metal > 0.45:
            return SILVER if lum > 0.35 else ALLOY
        if lum > 0.25:
            return PIANO
        if lum > 0.15:
            return ACCENT
        return DARK
    if bc_rgba is not None:
        r, g, b = bc_rgba[0], bc_rgba[1], bc_rgba[2]
        if r > 0.38 and r > g * 1.75 and r > b * 1.75:
            return RED
        if r > 0.42 and g > 0.32 and b < r * 0.60:
            return GOLD
    if 'ext' in mlow:
        return CHROME if lum > 0.48 else (SILVER if lum > 0.32 else DARK)
    if metal > 0.45:
        if lum > 0.45:
            return CHROME
        if lum > 0.22:
            return SILVER
        return STEEL
    if lum > 0.45:
        return SILVER
    if lum > 0.22:
        return ACCENT
    if lum > 0.12:
        return PIANO
    return DARK


def mesh_from_faces(name, coll, verts_world, vert_normals, faces_idx, faces_mat_ids, str1_mats):
    """Create a clean Blender mesh object with baked vertex positions & Strada MAT slots."""
    me = bpy.data.meshes.new(name)
    me.from_pydata([v.tolist() for v in verts_world], [], faces_idx)
    for mat in str1_mats:
        me.materials.append(mat)
    for p, mid in zip(me.polygons, faces_mat_ids):
        p.material_index = int(mid)
        p.use_smooth = True
    # Apply explicit vertex normals per loop via corners so smooth bevels match GLB
    if vert_normals is not None and len(vert_normals):
        me.polygons.foreach_set('use_smooth', [True] * len(me.polygons))
        loop_norms = []
        for p in me.polygons:
            for li in p.loop_indices:
                vi = me.loops[li].vertex_index
                n = vert_normals[vi]
                l = math.sqrt(n[0]*n[0] + n[1]*n[1] + n[2]*n[2]) or 1.0
                loop_norms.append((n[0]/l, n[1]/l, n[2]/l))
        me.normals_split_custom_set(loop_norms)
    me.update()
    ob = bpy.data.objects.new(name, me)
    coll.objects.link(ob)
    return ob


def subdivide_long_edges(ob, max_edge=0.085, passes=2):
    """Subdivide large flat triangles on deformable exterior panels without smoothing distortion."""
    me = ob.data
    bm = bmesh.new()
    bm.from_mesh(me)
    for _ in range(passes):
        long_edges = [e for e in bm.edges if (e.verts[0].co - e.verts[1].co).length > max_edge]
        if not long_edges:
            break
        bmesh.ops.subdivide_edges(
            bm, edges=long_edges, cuts=1,
            use_grid_fill=True, smooth=0.0, use_single_edge=True
        )
    bmesh.ops.triangulate(bm, faces=bm.faces)
    bm.normal_update()
    bm.to_mesh(me)
    bm.free()
    for p in me.polygons:
        p.use_smooth = True
    me.update()


def build_license_plate(coll, str1_mats):
    """Create a finely tessellated EU/Verona rear license plate at rear center recess."""
    # Flush just behind rear bumper at y = -2.376, z = 0.560
    y_back = -2.375
    y_front = -2.382
    cx = 0.0
    cz = 0.520
    hw = 0.260  # width 0.52m (> 0.48 threshold in damage-components.js)
    hh = 0.052  # height 0.104m (all y <= 0.572 < 0.580 limit in damage-components.js)
    nx, nz = 18, 5

    verts = []
    faces = []
    f_mats = []

    # Front plate grid
    for iz in range(nz + 1):
        zz = cz - hh + 2 * hh * (iz / nz)
        # slight curve matching SF90 bumper contour
        dy_curve = 0.008 * ((abs(0.0) / hw) ** 2)
        for ix in range(nx + 1):
            xx = cx - hw + 2 * hw * (ix / nx)
            dy = 0.006 * (abs(xx) / hw) ** 2
            verts.append([xx, y_front + dy, zz])

    row = nx + 1
    for iz in range(nz):
        for ix in range(nx):
            a = iz * row + ix
            b = a + 1
            c = a + row + 1
            d = a + row
            # Left & right EU Cobalt blue bands -> BLUE (12) so plateFit & measureParts detect country band!
            mid = BLUE if ix <= 1 else IVORY
            # Note facing -Y (rear): CCW seen from -Y -> a, d, c, b
            faces.append((a, d, c))
            f_mats.append(mid)
            faces.append((a, c, b))
            f_mats.append(mid)

    # Plate backing rim / thickness to y_back
    base = len(verts)
    for iz in range(nz + 1):
        zz = cz - hh + 2 * hh * (iz / nz)
        for ix in range(nx + 1):
            xx = cx - hw + 2 * hw * (ix / nx)
            dy = 0.006 * (abs(xx) / hw) ** 2
            verts.append([xx, y_back + dy, zz])

    # Top/bottom/left/right side skirt quads
    for ix in range(nx):
        # bottom edge iz=0
        f0, f1 = ix, ix + 1
        b0, b1 = base + ix, base + ix + 1
        faces.extend([(f0, f1, b1), (f0, b1, b0)])
        f_mats.extend([PIANO, PIANO])
        # top edge iz=nz
        f0, f1 = nz * row + ix, nz * row + ix + 1
        b0, b1 = base + nz * row + ix, base + nz * row + ix + 1
        faces.extend([(f0, b1, f1), (f0, b0, b1)])
        f_mats.extend([PIANO, PIANO])
    for iz in range(nz):
        # left edge ix=0
        f0, f1 = iz * row, (iz + 1) * row
        b0, b1 = base + iz * row, base + (iz + 1) * row
        faces.extend([(f0, b1, f1), (f0, b0, b1)])
        f_mats.extend([PIANO, PIANO])
        # right edge ix=nx
        f0, f1 = iz * row + nx, (iz + 1) * row + nx
        b0, b1 = base + iz * row + nx, base + (iz + 1) * row + nx
        faces.extend([(f0, f1, b1), (f0, b1, b0)])
        f_mats.extend([PIANO, PIANO])

    me = bpy.data.meshes.new('SF90 · Rear Plate')
    me.from_pydata(verts, [], faces)
    for mat in str1_mats:
        me.materials.append(mat)
    for p, mid in zip(me.polygons, f_mats):
        p.material_index = mid
        p.use_smooth = False
    me.update()
    ob = bpy.data.objects.new('SF90 · Rear Plate', me)
    coll.objects.link(ob)
    return ob


def bake_shading(pos, norm, idx, material, low=False):
    if FAST or low:
        return np.full(len(pos), 243, dtype=np.uint8)
    tree = BVHTree.FromPolygons(pos.tolist(), idx.reshape(-1, 3).tolist(), all_triangles=True)
    total = 32
    rays = []
    for i in range(total):
        h = 2 * (i + 0.5) / total - 1
        a = 2.39996323 * i
        rays.append(Vector((sqrt(1 - h * h) * cos(a), sqrt(1 - h * h) * sin(a), h)))
    out = []
    for p, n, mid in zip(pos.tolist(), norm.tolist(), material.tolist()):
        broad = mid in (PAINT, GLASS)
        n = Vector(n)
        p = Vector(p) + n * 0.00145
        ocl = 0.0
        for ray in rays:
            dp = n.dot(ray)
            if dp <= 0:
                continue
            hit = tree.ray_cast(p, ray, 0.302)[3]
            if hit is not None:
                contact = clamp((hit - 0.003) / 0.019) if broad else 1.0
                ocl += dp * min(1.0, 1.08 - hit * 3.47) * contact
        out.append(255 * clamp(1.0 - ocl * (3.46 if broad else 3.96) / total, 0.36 if broad else 0.085))
    values = np.asarray(out)
    face = idx.reshape(-1, 3)
    origin = face.ravel()
    target = np.roll(face, -1, axis=1).ravel()
    ab = np.sum(norm[origin] * norm[target], axis=1)
    w = np.maximum(0.0, ab) ** 4
    a, b = np.r_[origin, target], np.r_[target, origin]
    w = np.r_[w, w]
    count = np.bincount(a, weights=w, minlength=len(pos))
    strength = np.where(material == PAINT, 0.72, np.where(material == GLASS, 0.46, 0.12))
    strength[count < 0.01] = 0.0
    for _ in range(2):
        neighbours = np.bincount(a, weights=values[b] * w, minlength=len(pos)) / np.maximum(1e-5, count)
        values += (neighbours - values) * strength
    return np.rint(values).astype(np.uint8)


def pack_collection(objs, str1_mats, name, low=False, keep_separate_tail=0):
    """Compile ordered Blender mesh objects into a STR1 packet.

    Objects in objs[:-keep_separate_tail] share vertices (exact pos+norm+mat),
    while the last keep_separate_tail objects (e.g. windows/mirrors/plate/calipers)
    stay topologically separate or guaranteed at the tail in order.
    """
    bpy.context.view_layer.update()
    deps = bpy.context.evaluated_depsgraph_get()
    mat_lookup = {m: i for i, m in enumerate(str1_mats)}

    av = []
    ai = []
    offset = 0
    for obj_idx, ob in enumerate(objs):
        o = ob.evaluated_get(deps)
        m = o.data
        m.calc_loop_triangles()
        if not len(m.loop_triangles):
            continue
        pos = np.empty(len(m.vertices) * 3, np.float32)
        m.vertices.foreach_get('co', pos)
        pos3 = pos.reshape(-1, 3)
        vi = np.empty(len(m.loops), np.int32)
        m.loops.foreach_get('vertex_index', vi)
        nos = np.empty(len(m.loops) * 3, np.float32)
        m.corner_normals.foreach_get('vector', nos)
        nos3 = nos.reshape(-1, 3)

        poly_mats = np.empty(len(m.polygons), np.int32)
        m.polygons.foreach_get('material_index', poly_mats)
        slots = [mat_lookup.get(s.material, DARK) if s.material else DARK for s in ob.material_slots]
        slot_to_str1 = np.array(slots, dtype=np.int32)
        tri_polys = np.empty(len(m.loop_triangles), np.int32)
        m.loop_triangles.foreach_get('polygon_index', tri_polys)
        tri_loops = np.empty(len(m.loop_triangles) * 3, np.int32)
        m.loop_triangles.foreach_get('loops', tri_loops)

        loop_mat = np.zeros(len(m.loops), dtype=np.float32)
        loop_mat[tri_loops] = np.repeat(slot_to_str1[poly_mats[tri_polys]], 3)

        # Keep tail groups cleanly isolated by adding a tiny unique tag during dedup if needed
        # Actually dedup per object / island prevents unwanted welding between windows, mirrors, plate, calipers!
        raw_v = np.concatenate([pos3[vi], nos3, loop_mat[:, None]], axis=1)
        u_v, u_inv = np.unique(np.round(raw_v, 6), axis=0, return_inverse=True)
        # Remap local vertices by first appearance inside this object so spatial order stays deterministic
        obj_tris = u_inv[tri_loops].astype('<u4')
        used, first, slots_inv = np.unique(obj_tris, return_index=True, return_inverse=True)
        order = np.argsort(first)
        remap = np.empty(len(order), dtype='<u4')
        remap[order] = np.arange(len(order), dtype='<u4')
        av.append(u_v[used[order]])
        ai.append(remap[slots_inv] + offset)
        offset += len(order)

    v = np.vstack(av)
    indices = np.concatenate(ai).astype('<u4')
    # Blender (+X, +Y forward, +Z up) -> Strada Three.js (+X, +Y up, +Z aft)
    v = v[:, [0, 2, 1, 3, 5, 4, 6]].copy()
    v[:, 2] *= -1.0
    v[:, 5] *= -1.0

    packed = np.zeros((len(v), 8), dtype='<i2')
    packed[:, :3] = np.round(v[:, :3] * 12000.0)
    packed[:, 3:6] = np.round(v[:, 3:6] * 32000.0)

    tri = indices.reshape(-1, 3)
    xyz = packed[tri, :3].astype(np.float32)
    area = np.cross(xyz[:, 1] - xyz[:, 0], xyz[:, 2] - xyz[:, 0])
    keep = np.any(area != 0, axis=1)
    flip = np.sum(area * np.sum(v[tri, 3:6], axis=1), axis=1) < 0
    tri[flip] = tri[flip][:, ::-1]

    used, first, slots = np.unique(tri[keep].ravel(), return_index=True, return_inverse=True)
    order = np.argsort(first)
    remap = np.empty(len(order), dtype='<u4')
    remap[order] = np.arange(len(order))
    indices = remap[slots.ravel()]
    v = v[used[order]]
    packed = packed[used[order]]
    packed[:, 6] = v[:, 6]
    packed[:, 7] = bake_shading(v[:, :3], v[:, 3:6], indices, packed[:, 6], low=low)
    print(f"STR1 packet [{name}]: {len(v)} verts, {len(indices)//3} tris", flush=True)
    return struct.pack('<II', len(v), len(indices)) + packed.tobytes() + indices.tobytes()


def main():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    bpy.context.preferences.filepaths.save_version = 0
    scene.unit_settings.system = 'METRIC'
    scene.name = 'Ferrari SF90 · Coachworks'

    bpy.ops.import_scene.gltf(filepath=str(GLB_PATH))
    raw_meshes = [o for o in bpy.data.objects if o.type == 'MESH']
    raw_mats = list(bpy.data.materials)

    # Pre-cache GLTF texture images BEFORE swapping materials
    tex_caches = {m.name: image_cache(m) for m in raw_mats}
    str1_mats = make_str1_materials()

    # Transform matrix: raw GLB (cm * 0.01, -Y forward in Blender) -> meters, +Y forward, +Z up
    to_strada = Matrix.Diagonal((-100.0, -100.0, 100.0, 1.0))

    def is_interior_obj(ob):
        on = ob.name
        mn = ob.material_slots[0].material.name if ob.material_slots and ob.material_slots[0].material else ''
        if 'SteeringWheel' in on:
            return False
        if 'Details_INT1' in mn:
            return True
        if 'Interior' in on and 'ROSSO_CORSA' not in mn:
            return True
        # D_Body_08..25 (carbon cabin) and D_Body_39..75 (leather dash/vents/headliner/mirror/seats)
        for prefix in ('D_Body_',):
            if prefix in on:
                idx_s = on.split(prefix, 1)[1].split('_', 1)[0]
                if idx_s.isdigit():
                    num = int(idx_s)
                    if (8 <= num <= 25) or (39 <= num <= 75):
                        return True
        return False

    # Export sf90-detail.glb with original PBR textures, sharp normals, interior clusters & rear engine glass!
    export_objs = []
    detail_coll = bpy.data.collections.new('DetailExport')
    scene.collection.children.link(detail_coll)
    c_rot, s_rot = math.cos(STEER_TILT), math.sin(STEER_TILT)

    for ob in raw_meshes:
        if not ob.data.polygons:
            continue
        on = ob.name
        mn = ob.material_slots[0].material.name if ob.material_slots and ob.material_slots[0].material else ''
        is_steer = 'SteeringWheel' in on
        is_glass = 'glass1' in mn.lower()
        is_int = is_interior_obj(ob)
        if not (is_steer or is_int or is_glass):
            continue

        cp = bpy.data.objects.new(
            ('SF90_Steer__' if is_steer else 'SF90_RearGlass__' if is_glass else 'SF90_Cabin__') + on,
            ob.data.copy()
        )
        detail_coll.objects.link(cp)
        me_cp = cp.data
        mw_cp = to_strada @ ob.matrix_world
        me_cp.transform(mw_cp)
        if is_steer:
            me_cp.transform(Matrix.Rotation(STEER_TILT, 4, 'X') @ Matrix.Translation(-STEER_CENTER))

        if is_glass:
            # Keep ONLY rear engine cover faces (y < -0.50) in SF90_RearGlass; delete windshield & side windows
            bm_rg = bmesh.new()
            bm_rg.from_mesh(me_cp)
            del_faces = [f for f in bm_rg.faces if f.calc_center_median().y >= -0.50]
            if del_faces:
                bmesh.ops.delete(bm_rg, geom=del_faces, context='FACES')
            bm_rg.to_mesh(me_cp)
            bm_rg.free()
            if not len(me_cp.polygons):
                bpy.data.objects.remove(cp, do_unlink=True)
                bpy.data.meshes.remove(me_cp)
                continue

        # Preserve split custom normals cleanly across world transform
        me_cp.update()
        export_objs.append(cp)

    for o in bpy.data.objects:
        o.select_set(False)
    for o in export_objs:
        o.select_set(True)
    if export_objs:
        bpy.context.view_layer.objects.active = export_objs[0]
        bpy.ops.export_scene.gltf(
            filepath=str(OUT_DETAIL),
            export_format='GLB',
            use_selection=True,
            export_yup=True,
            export_materials='EXPORT',
            export_normals=True,
            export_texcoords=True,
        )
        print(f"Wrote {OUT_DETAIL} ({OUT_DETAIL.stat().st_size:,} bytes) with {len(export_objs)} meshes", flush=True)

    for o in export_objs:
        m_rm = o.data
        bpy.data.objects.remove(o, do_unlink=True)
        bpy.data.meshes.remove(m_rm)
    bpy.data.collections.remove(detail_coll)

    # Extract geometry into categorized buckets
    buckets = {
        'paint_shell': [],
        'body_trim': [],
        'mirror_l': [],
        'mirror_r': [],
        'glass_windshield': [],
        'glass_rear': [],
        'glass_left': [],
        'glass_right': [],
        'glass_frit': [],
        'lights_cover': [],
        'lights_body': [],
        'steering': [],
        'caliper_rl': [],
        'caliper_rr': [],
        'caliper_fl': [],
        'caliper_fr': [],
        'wheel_fr': [],
    }

    for ob in raw_meshes:
        if not ob.data.polygons:
            continue
        me = ob.data
        mw = to_strada @ ob.matrix_world
        # Compute world positions & loop vertex normals
        vcount = len(me.vertices)
        verts = np.array([(mw @ v.co) for v in me.vertices], dtype=np.float32)
        rot3 = mw.to_3x3().normalized()
        vnorms = np.array([(rot3 @ v.normal) for v in me.vertices], dtype=np.float32)
        uv_layer = me.uv_layers.active.data if me.uv_layers.active else None

        oname = ob.name
        mname = ob.material_slots[0].material.name if ob.material_slots and ob.material_slots[0].material else ''
        tc = tex_caches.get(mname, {})

        # Subdivide rear Glass1 cover before UV sampling so curved ceramic frit edges are crisp and free of sawtooth triangles
        if 'glass1' in mname.lower():
            bm_g = bmesh.new()
            bm_g.from_mesh(me)
            rear_edges = [
                e for e in bm_g.edges
                if ((to_strada @ ob.matrix_world) @ e.verts[0].co).y < -0.50
                and (e.verts[0].co - e.verts[1].co).length * 100.0 > 0.03
            ]
            if rear_edges:
                bmesh.ops.subdivide_edges(bm_g, edges=rear_edges, cuts=2, use_grid_fill=True, smooth=0.0, use_single_edge=True)
                bmesh.ops.triangulate(bm_g, faces=bm_g.faces)
                bm_g.to_mesh(me)
                me.update()
            bm_g.free()
            verts = np.array([(mw @ v.co) for v in me.vertices], dtype=np.float32)
            vnorms = np.array([(rot3 @ v.normal) for v in me.vertices], dtype=np.float32)
            uv_layer = me.uv_layers.active.data if me.uv_layers.active else None

        is_wheel_fr = ('polySurface129' in oname or 'SM_Hub_R' in oname or 'SM_Disk_R' in oname)
        # Distinguish front R vs rear R disk/hub (SM_Hub_R exists twice: with 'model:' prefix for front, without prefix for rear)
        center_y = verts[:, 1].mean()
        is_front_r = verts[:, 0].mean() > 0.5 and center_y > 0.5 and (
            'polySurface129' in oname or 'Tire_Hub' in mname or 'Tire_Disk' in mname
        )
        is_other_wheel = (not is_front_r) and (
            'Wheel1A' in mname or 'Tire_Hub' in mname or 'Tire_Disk' in mname
        )
        if is_other_wheel:
            continue

        is_steer = 'SteeringWheel' in oname
        is_caliper = 'Brake_FL' in oname or 'Brake_FR' in oname or 'Brake_RL' in oname or 'Brake_RR' in oname
        if is_steer or is_interior_obj(ob):
            continue

        # Partition polygons by role
        sub_faces = {}
        for p in me.polygons:
            fverts = list(p.vertices)
            c_arr = verts[fverts].mean(axis=0)
            c = Vector(c_arr)

            u = v = 0.0
            if uv_layer is not None:
                uvs = [uv_layer[li].uv for li in p.loop_indices]
                u = sum(x.x for x in uvs) / len(uvs)
                v = sum(x.y for x in uvs) / len(uvs)

            bc_px = sample(tc.get('bc'), u, v)
            if bc_px is None:
                bc_px = tc.get('const_bc', (0.2, 0.2, 0.2, 1.0))
            mr_px = sample(tc.get('mr'), u, v)
            em_px = sample(tc.get('em'), u, v)
            al_px = sample(tc.get('al'), u, v)

            mid = classify_polygon(oname, mname, c, bc_px, mr_px, em_px, al_px, is_wheel=is_front_r)

            if is_front_r:
                bkey = 'wheel_fr'
            elif is_steer:
                bkey = 'steering'
            elif is_caliper:
                cal_slot = ('caliper_rl', 'caliper_rr', 'caliper_fl', 'caliper_fr')[(2 if c.y > 0 else 0) + (1 if c.x > 0 else 0)]
                bkey = cal_slot
            elif 'glass1' in mname.lower():
                if mid == GLASS:
                    if abs(c.x) < 0.72 and c.y > 0.05:
                        bkey = 'glass_windshield'
                    elif c.y < -0.55:
                        bkey = 'glass_rear'
                    elif c.x < 0.0:
                        bkey = 'glass_left'
                    else:
                        bkey = 'glass_right'
                else:
                    if c.y < -0.50:
                        continue  # Rear louver frit comes smoothly from sf90-detail.glb!
                    bkey = 'glass_frit'
            elif 'light_glass' in mname.lower() or 'red_glass' in mname.lower():
                bkey = 'lights_cover'
            elif 'lights1' in mname.lower():
                bkey = 'lights_body'
            elif all(abs(verts[vi][0]) >= 0.968 and 0.330 <= verts[vi][1] <= 0.592 and 0.638 <= verts[vi][2] <= 0.896 for vi in fverts):
                bkey = 'mirror_l' if c.x < 0 else 'mirror_r'
            elif mid == PAINT or 'nero' in mname.lower() or 'carbon' in mname.lower():
                bkey = 'paint_shell'
            else:
                bkey = 'body_trim'

            sub_faces.setdefault(bkey, []).append((fverts, mid))

        for bkey, flist in sub_faces.items():
            # Compact vertex buffer to just referenced vertices
            used_v = sorted({vi for fv, _ in flist for vi in fv})
            vremap = {vi: ni for ni, vi in enumerate(used_v)}
            lv = verts[used_v]
            ln = vnorms[used_v]
            lf = [tuple(vremap[vi] for vi in fv) for fv, _ in flist]
            lm = [mid for _, mid in flist]
            buckets[bkey].append((oname, lv, ln, lf, lm))

    # Wipe original GLTF nodes/meshes/materials so scene stays clean & self-contained
    for ob in list(bpy.data.objects):
        bpy.data.objects.remove(ob, do_unlink=True)
    for m in list(bpy.data.meshes):
        bpy.data.meshes.remove(m)
    for im in list(bpy.data.images):
        bpy.data.images.remove(im)

    # Create collections matching Strada Verona structure
    root_coll = bpy.data.collections.new('Ferrari SF90 Stradale')
    scene.collection.children.link(root_coll)
    col_body = bpy.data.collections.new('Body')
    col_wheel = bpy.data.collections.new('Wheel master')
    col_steer = bpy.data.collections.new('Steering wheel')
    for c in (col_body, col_wheel, col_steer):
        root_coll.children.link(c)

    def combine_bucket(bkey, target_coll, obj_name, weld=True, tx_fn=None):
        items = buckets[bkey]
        if not items:
            return None
        all_v = []
        all_n = []
        all_f = []
        all_m = []
        off = 0
        for _, lv, ln, lf, lm in items:
            all_v.append(lv)
            all_n.append(ln)
            all_f.extend(tuple(vi + off for vi in fv) for fv in lf)
            all_m.extend(lm)
            off += len(lv)
        vv = np.vstack(all_v)
        nn = np.vstack(all_n)
        if tx_fn is not None:
            vv, nn = tx_fn(vv, nn)
        ob = mesh_from_faces(obj_name, target_coll, vv, nn, all_f, all_m, str1_mats)
        if weld:
            bm = bmesh.new()
            bm.from_mesh(ob.data)
            bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=0.0004)
            bmesh.ops.triangulate(bm, faces=bm.faces)
            bm.to_mesh(ob.data)
            bm.free()
        return ob

    # 1. Outer body shell (subdivide long edges > 0.085m so DentSolver crumples crisp sheet metal)
    ob_paint = combine_bucket('paint_shell', col_body, '01 · Coachwork & Aero')
    if ob_paint:
        subdivide_long_edges(ob_paint, max_edge=0.085, passes=2)

    # 2. Body details, grilles, undertray, engine (preserve sharp normals without weld!)
    ob_trim = combine_bucket('body_trim', col_body, '02 · Structure, Grille & Engine', weld=False)
    if ob_trim:
        subdivide_long_edges(ob_trim, max_edge=0.14, passes=1)

    # 3. Windows (separate contiguous GLASS runs) + opaque Frit & Lights & Mirrors & Plate
    # Keep GLASS runs strictly non-adjacent to another GLASS run or >= 24 verts per pane!
    ob_ws = combine_bucket('glass_windshield', col_body, '03 · Windshield Glass')
    if ob_ws:
        subdivide_long_edges(ob_ws, max_edge=0.075, passes=2)

    ob_ml = combine_bucket('mirror_l', col_body, '04 · Mirror Left')

    ob_rg = combine_bucket('glass_rear', col_body, '05 · Engine Bay Glass')
    if ob_rg:
        subdivide_long_edges(ob_rg, max_edge=0.065, passes=2)

    ob_mr = combine_bucket('mirror_r', col_body, '06 · Mirror Right')

    ob_gl = combine_bucket('glass_left', col_body, '07 · Door Glass Left')
    if ob_gl:
        subdivide_long_edges(ob_gl, max_edge=0.075, passes=2)

    ob_plate = build_license_plate(col_body, str1_mats)

    ob_gr = combine_bucket('glass_right', col_body, '08 · Door Glass Right')
    if ob_gr:
        subdivide_long_edges(ob_gr, max_edge=0.075, passes=2)

    ob_lbody = combine_bucket('lights_body', col_body, '09 · Headlight & Tail Optics', weld=False)
    ob_lcov = combine_bucket('lights_cover', col_body, '10 · Lamp Lenses', weld=False)
    ob_frit = combine_bucket('glass_frit', col_body, '11 · Glass Ceramic Frit', weld=False)

    # 4. Brake Calipers STRICTLY LAST in [RL, RR, FL, FR] order
    ob_crl = combine_bucket('caliper_rl', col_body, '12 · Caliper RL')
    ob_crr = combine_bucket('caliper_rr', col_body, '13 · Caliper RR')
    ob_cfl = combine_bucket('caliper_fl', col_body, '14 · Caliper FL')
    ob_cfr = combine_bucket('caliper_fr', col_body, '15 · Caliper FR')

    body_objs = [
        o for o in [
            ob_paint, ob_trim, ob_ws, ob_ml, ob_rg, ob_mr, ob_gl,
            ob_plate, ob_gr, ob_lbody, ob_lcov, ob_frit,
            ob_crl, ob_crr, ob_cfl, ob_cfr
        ] if o is not None
    ]

    # 5. Wheel master (Front R wheel centered at (0,0,0), scaled in Y/Z to REAR_RADIUS 0.352)
    def center_wheel(vv, nn):
        out = vv.copy()
        out[:, 0] -= OFFSET
        out[:, 1] -= FRONT_AXLE
        out[:, 2] -= FRONT_RADIUS
        scale_yz = REAR_RADIUS / FRONT_RADIUS
        out[:, 1] *= scale_yz
        out[:, 2] *= scale_yz
        return out, nn

    ob_wheel = combine_bucket('wheel_fr', col_wheel, '33 · Forged Wheel Master', weld=True, tx_fn=center_wheel)
    wheel_objs = [ob_wheel] if ob_wheel else []

    # 6. Steering wheel centered at (0,0,0), un-tilted by +STEER_TILT around X so Z is steering shaft
    def center_steer(vv, nn):
        p = vv.copy()
        p[:, 0] -= STEER_CENTER.x
        p[:, 1] -= STEER_CENTER.y
        p[:, 2] -= STEER_CENTER.z
        # In Blender X-rotation by +STEER_TILT aligns column axis to Blender Y -> Three.js -Z!
        c, s = math.cos(STEER_TILT), math.sin(STEER_TILT)
        y1 = p[:, 1] * c - p[:, 2] * s
        z1 = p[:, 1] * s + p[:, 2] * c
        p[:, 1], p[:, 2] = y1, z1
        ny1 = nn[:, 1] * c - nn[:, 2] * s
        nz1 = nn[:, 1] * s + nn[:, 2] * c
        on = nn.copy()
        on[:, 1], on[:, 2] = ny1, nz1
        return p, on

    ob_steer = combine_bucket('steering', col_steer, '20 · Steering Wheel', weld=True, tx_fn=center_steer)
    steer_objs = [ob_steer] if ob_steer else []

    # Viewport & Blender workbench settings matching Verona.blend
    for area in (bpy.context.screen.areas if bpy.context.screen else []):
        if area.type != 'VIEW_3D':
            continue
        view = area.spaces.active
        view.region_3d.view_distance = 7.2
        view.region_3d.view_location = (0.0, 0.0, 0.62)
        view.region_3d.view_rotation = mathutils.Euler((1.24, 0.0, 0.35), 'XYZ').to_quaternion()
        view.clip_start = 0.015
        view.clip_end = 160.0
        view.shading.type = 'SOLID'
        view.shading.color_type = 'MATERIAL'
        view.shading.show_cavity = True
        view.shading.cavity_type = 'SCREEN'
    scene.render.engine = 'BLENDER_WORKBENCH'
    scene.display.shading.color_type = 'MATERIAL'
    scene.display.shading.show_cavity = True
    scene.display.shading.cavity_type = 'SCREEN'

    BLEND_PATH.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(BLEND_PATH), compress=True)
    print(f"Saved Blender file: {BLEND_PATH}", flush=True)

    # Compile full STR1 packet (sf90.car): [header][body][wheel]
    hdr = struct.pack('<4s6f', b'STR1', OFFSET, REAR_RADIUS, FRONT_RADIUS, -REAR_AXLE, -FRONT_AXLE, -TAIL_POS)
    full_data = hdr + pack_collection(body_objs, str1_mats, 'SF90 Body', low=False) + pack_collection(wheel_objs, str1_mats, 'SF90 Wheel', low=False)
    OUT_CAR.parent.mkdir(parents=True, exist_ok=True)
    OUT_CAR.write_bytes(full_data)
    print(f"Wrote {OUT_CAR} ({len(full_data):,} bytes)", flush=True)

    # Build LITE LOD copy for puddle reflection (sf90-lite.car): omit tiny calipers/interior, decimate
    lite_body = []
    for o in [ob_paint, ob_ws, ob_ml, ob_rg, ob_mr, ob_gl, ob_plate, ob_gr, ob_lbody, ob_lcov]:
        if o is None:
            continue
        copy_ob = o.copy()
        copy_ob.data = o.data.copy()
        scene.collection.objects.link(copy_ob)
        if len(copy_ob.data.polygons) > 1500:
            mod = copy_ob.modifiers.new('Decimate', 'DECIMATE')
            mod.ratio = 0.25
        lite_body.append(copy_ob)
    lite_wheel = []
    if ob_wheel:
        cw = ob_wheel.copy()
        cw.data = ob_wheel.data.copy()
        scene.collection.objects.link(cw)
        mod = cw.modifiers.new('Decimate', 'DECIMATE')
        mod.ratio = 0.20
        lite_wheel.append(cw)

    lite_data = hdr + pack_collection(lite_body, str1_mats, 'SF90 Lite Body', low=True) + pack_collection(lite_wheel, str1_mats, 'SF90 Lite Wheel', low=True)
    OUT_LITE.write_bytes(lite_data)
    print(f"Wrote {OUT_LITE} ({len(lite_data):,} bytes)", flush=True)


if __name__ == '__main__':
    main()
