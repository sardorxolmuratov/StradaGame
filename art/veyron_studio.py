"""Build Bugatti Veyron Legend Ettore Bugatti studio blend & Strada exports:
- art/Veyron-Studio.blend   (organized collections: Exterior, Exoskeleton, Interior, Steering, Mirrors, Gauges, Driver Preview)
- public/models/veyron-studio.car
- public/models/veyron-lite.car
- public/models/veyron-studio.glb

Blender CLI:
    "C:\\Program Files\\Blender Foundation\\Blender 5.3\\blender.exe" --background --python-exit-code 1 --python art/veyron_studio.py
"""
import math
import struct
import sys
from math import cos, pi, sin, sqrt
from pathlib import Path

import bmesh
import bpy
import mathutils
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
FBX_PATH = ROOT / 'art' / 'bugatti_veyron_raw' / 'source' / 'FINAL_MODEL_ETTORE.fbx'
TEX_DIR = ROOT / 'art' / 'bugatti_veyron_raw' / 'textures'
SRC_DIR = ROOT / 'art' / 'bugatti_veyron_raw' / 'source'
TAN_TEX = SRC_DIR / 'veyron_interior_tan.png'
BLEND_PATH = ROOT / 'art' / 'Veyron-Studio.blend'
OUT_CAR = ROOT / 'public' / 'models' / 'veyron-studio.car'
OUT_LITE = ROOT / 'public' / 'models' / 'veyron-lite.car'
OUT_GLB = ROOT / 'public' / 'models' / 'veyron-studio.glb'

# Canonical Veyron dimensions measured from FINAL_MODEL_ETTORE.fbx after (+Y fwd, -X left, +Z up, ground Z=0)
OFFSET = 0.858
REAR_RADIUS = 0.3566
FRONT_RADIUS = 0.3440
REAR_AXLE = -1.4230
FRONT_AXLE = 1.2900
TAIL_POS = -2.2590

STEER_CENTER = Vector((-0.3899, 0.4848, 0.7395))
STEER_TILT = 0.2754  # rad (~15.78 deg backward tilt from vertical)

# Shared Strada STR1 finish IDs matching motor.js finishColor(m)
MATS = [
    ('Lacquer · Bugatti Paint', (.075, .17, .40), .85, .18),     # 0 PAINT
    ('Smoked crystal', (.012, .026, .037), .65, .09),            # 1 GLASS
    ('Satin black · Nero', (.008, .009, .012), .35, .34),        # 2 PIANO
    ('Ceramic dark', (.010, .012, .015), .15, .58),              # 3 DARK
    ('Forged silver', (.52, .54, .57), .92, .18),                # 4 SILVER
    ('Chrome billet', (.78, .79, .81), 1.0, .10),                # 5 CHROME
    ('Michelin rubber', (.011, .011, .012), .08, .66),           # 6 TIRE
    ('Ruby tail lens', (.24, .002, .005), .51, .20),             # 7 RUBY
    ('Stop lamp', (1.0, .009, .002), .05, .16),                  # 8 STOP
    ('Tail LED', (1.0, .023, .005), .12, .20),                   # 9 LED
    ('Running / Beam LED', (.84, .94, 1.0), .15, .18),           # 10 WHITE
    ('Registration enamel', (.78, .78, .74), .10, .38),          # 11 IVORY
    ('Cobalt plate / accent', (.012, .14, .48), .25, .28),       # 12 BLUE
    ('Bugatti emblem gold', (.82, .56, .16), .40, .20),          # 13 GOLD
    ('Carbon weave', (.016, .020, .028), .48, .26),              # 14 CARBON
    ('Forged titanium / exo', (.095, .105, .125), .86, .24),     # 15 ALLOY
    ('Brembo caliper / EB red', (.65, .019, .008), .45, .28),    # 16 RED
    ('Crash steel / brake rotor', (.16, .16, .15), .82, .34),    # 17 STEEL
    ('Cabin bulk / liner', (.035, .034, .032), .20, .52),        # 18 ACCENT
]
(
    PAINT, GLASS, PIANO, DARK, SILVER, CHROME, TIRE, RUBY, STOP,
    LED, WHITE, IVORY, BLUE, GOLD, CARBON, ALLOY, RED, STEEL, ACCENT
) = range(len(MATS))


def clamp(x, a=0.0, b=1.0):
    return b if x > b else (a if x < a else x)


def make_str1_materials():
    str1_mats = []
    for mid, (name, rgb, metal, rough) in enumerate(MATS):
        mat = bpy.data.materials.new(f'{mid:02d} · {name}')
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
            bsdf.inputs['Emission Strength'].default_value = 2.0 if mid != STOP else 0.45
        str1_mats.append(mat)
    return str1_mats


def make_tan_leather_texture(src_path: Path, dst_path: Path):
    """Brighten & warm the dark raw Veyron interior leather map toward rich saddle tan matching Chiron photo."""
    img = bpy.data.images.load(str(src_path), check_existing=False)
    w, h = img.size
    arr = np.array(img.pixels[:], dtype=np.float32).reshape(h, w, 4)
    rgb = arr[..., :3]
    # Detect warm brown/tan regions (r > g*1.12 and r > b*1.30 and r > 0.06 and not super bright grey icons)
    is_brown = (rgb[..., 0] > rgb[..., 1] * 1.10) & (rgb[..., 0] > rgb[..., 2] * 1.25) & (rgb[..., 0] > 0.04)
    # Apply rich warm caramel lift selectively to leather areas while preserving icons/gauges/stitching contrast
    caramel = np.stack([
        np.clip(np.power(rgb[..., 0], 0.68) * 1.16 + 0.06, 0.0, 1.0),
        np.clip(np.power(rgb[..., 1], 0.68) * 1.14 + 0.025, 0.0, 1.0),
        np.clip(np.power(rgb[..., 2], 0.78) * 1.02 + 0.006, 0.0, 1.0),
    ], axis=-1)
    # Soft feather near non-brown edges
    lum = 0.299 * rgb[..., 0] + 0.587 * rgb[..., 1] + 0.114 * rgb[..., 2]
    chroma = (rgb[..., 0] - rgb[..., 2]) / np.maximum(lum, 0.05)
    mask = np.clip((chroma - 0.18) * 2.5, 0.0, 1.0) * is_brown.astype(np.float32)
    mask = mask[..., None]
    out = np.copy(arr)
    out[..., :3] = rgb * (1.0 - mask) + caramel * mask

    out_img = bpy.data.images.new('veyron_interior_tan', width=w, height=h, alpha=True)
    out_img.pixels[:] = out.ravel().tolist()
    out_img.filepath_raw = str(dst_path)
    out_img.file_format = 'PNG'
    out_img.save()
    bpy.data.images.remove(img)
    return out_img


def find_tex_image(mat):
    if not mat or not mat.use_nodes or not mat.node_tree:
        return None
    for n in mat.node_tree.nodes:
        if n.type == 'TEX_IMAGE' and n.image:
            return n.image
    return None


def image_cache(mat):
    im = find_tex_image(mat)
    if im is None or im.size[0] == 0:
        return None
    w, h = im.size
    arr = np.array(im.pixels[:], dtype=np.float32).reshape(h, w, im.channels)
    return w, h, arr


def sample(arr_tuple, u, v):
    if arr_tuple is None:
        return (0.2, 0.2, 0.2, 1.0)
    w, h, arr = arr_tuple
    iu = int((u % 1.0) * (w - 1))
    iv = int((v % 1.0) * (h - 1))
    px = arr[iv, iu]
    if len(px) >= 4:
        return float(px[0]), float(px[1]), float(px[2]), float(px[3])
    return float(px[0]), float(px[1]), float(px[2]), 1.0


def mesh_from_faces(name, coll, verts, normals, faces, face_mats, materials, smooth=True):
    me = bpy.data.meshes.new(name)
    for m in materials:
        me.materials.append(m)
    me.from_pydata(verts.tolist(), [], faces)
    me.update(calc_edges=True)
    for p, mid in zip(me.polygons, face_mats):
        p.material_index = mid
        p.use_smooth = smooth
    ob = bpy.data.objects.new(name, me)
    coll.objects.link(ob)
    return ob


def subdivide_long_edges(ob, max_edge=0.078, passes=2):
    """Subdivide long shell edges cleanly so DentSolver crumples crisp metal folds."""
    bm = bmesh.new()
    bm.from_mesh(ob.data)
    for _ in range(passes):
        long_edges = [e for e in bm.edges if (e.verts[0].co - e.verts[1].co).length > max_edge]
        if not long_edges:
            break
        bmesh.ops.subdivide_edges(bm, edges=long_edges, cuts=1, use_grid_fill=True, smooth=0.0, use_single_edge=False)
    bmesh.ops.triangulate(bm, faces=bm.faces)
    bm.to_mesh(ob.data)
    bm.free()
    ob.data.update()


def pack_collection(objs, str1_mats, name, low=False):
    all_pts = []
    all_nrm = []
    all_fin = []
    all_idx = []
    v_off = 0
    for ob in objs:
        if not ob or not len(ob.data.polygons):
            continue
        me = ob.data
        mw = ob.matrix_world
        rot = mw.to_3x3().normalized()
        bm = bmesh.new()
        bm.from_mesh(me)
        bmesh.ops.triangulate(bm, faces=bm.faces)
        bm.verts.ensure_lookup_table()
        bm.faces.ensure_lookup_table()
        # Split per-vertex normal / material via loop expansion so sharp boundaries never bleed
        vert_map = {}
        local_idx = 0
        for f in bm.faces:
            slot_m = me.materials[f.material_index] if f.material_index < len(me.materials) else None
            mid = int(slot_m.get('STR1 finish', DARK)) if slot_m else DARK
            f_idxs = []
            for v in f.verts:
                n_vec = (rot @ (v.normal if f.smooth else f.normal)).normalized()
                key = (v.index, mid, round(n_vec.x, 3), round(n_vec.y, 3), round(n_vec.z, 3))
                vi = vert_map.get(key)
                if vi is None:
                    p = mw @ v.co
                    # Game space: +X = Right, +Y = Up, +Z = Aft (Blender +X, +Z, -Y)
                    all_pts.append((p.x, p.z, -p.y))
                    all_nrm.append((n_vec.x, n_vec.z, -n_vec.y))
                    ao = 232 if mid in (GLASS, WHITE, LED, STOP, IVORY) else 240
                    all_fin.append((mid, ao))
                    vi = v_off + local_idx
                    vert_map[key] = vi
                    local_idx += 1
                f_idxs.append(vi)
            all_idx.extend((f_idxs[0], f_idxs[1], f_idxs[2]))
        v_off += local_idx
        bm.free()

    n = len(all_pts)
    vv = np.asarray(all_pts, dtype=np.float32)
    nn = np.asarray(all_nrm, dtype=np.float32)
    ff = np.asarray(all_fin, dtype=np.uint8)
    packed = np.zeros((n, 8), dtype=np.int16)
    packed[:, 0:3] = np.clip(np.round(vv * 12000.0), -32767, 32767).astype(np.int16)
    packed[:, 3:6] = np.clip(np.round(nn * 32767.0), -32767, 32767).astype(np.int16)
    packed[:, 6] = ff[:, 0].astype(np.int16)
    packed[:, 7] = ff[:, 1].astype(np.int16)
    indices = np.asarray(all_idx, dtype=np.uint32)
    print(f"STR1 packet [{name}]: {n} verts, {len(indices)//3} tris", flush=True)
    return struct.pack('<II', n, len(indices)) + packed.tobytes() + indices.tobytes()


def add_tube(bm, pts, r, mat_idx, res=8):
    rings = []
    up = Vector((0, 0, 1))
    for i, p in enumerate(pts):
        t = (pts[min(i + 1, len(pts) - 1)] - pts[max(i - 1, 0)]).normalized()
        if abs(t.dot(up)) > 0.96:
            up = Vector((1, 0, 0))
        u = t.cross(up).normalized()
        v = u.cross(t).normalized()
        ring = [bm.verts.new(p + r * (cos(k * 2 * pi / res) * v + sin(k * 2 * pi / res) * u)) for k in range(res)]
        rings.append(ring)
    for i in range(len(rings) - 1):
        for k in range(res):
            k2 = (k + 1) % res
            try:
                f = bm.faces.new((rings[i][k], rings[i][k2], rings[i + 1][k2], rings[i + 1][k]))
                f.material_index = mat_idx
                f.smooth = True
            except ValueError:
                pass
    for end_ring in (rings[0], list(reversed(rings[-1]))):
        try:
            f = bm.faces.new(end_ring)
            f.material_index = mat_idx
        except ValueError:
            pass


def add_box(bm, ctr, size, mat_idx, rot_x=0.0):
    rx, ry, rz = size[0] * 0.5, size[1] * 0.5, size[2] * 0.5
    m = Matrix.Translation(ctr) @ Matrix.Rotation(rot_x, 4, 'X')
    local = [
        (-rx, -ry, -rz), (rx, -ry, -rz), (rx, ry, -rz), (-rx, ry, -rz),
        (-rx, -ry, rz), (rx, -ry, rz), (rx, ry, rz), (-rx, ry, rz),
    ]
    vs = [bm.verts.new(m @ Vector(p)) for p in local]
    for q in ((0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (2, 3, 7, 6), (1, 2, 6, 5), (3, 0, 4, 7)):
        f = bm.faces.new([vs[i] for i in q])
        f.material_index = mat_idx
        f.smooth = False


def build_exoskeleton(coll, str1_mats):
    """Build Carbon-Titanium Monocoque + Tubular Crash Exoskeleton Spaceframe strictly inside skin clearances."""
    bm = bmesh.new()
    # 1. Front aluminum crash beam + twin tapered crash cans (revealed when front bumper/hood crumple)
    add_box(bm, Vector((0.0, 2.00, 0.365)), (1.18, 0.068, 0.088), SILVER)
    for sx in (-1, 1):
        add_box(bm, Vector((sx * 0.44, 1.83, 0.365)), (0.078, 0.30, 0.078), ALLOY)
        # Front upper & lower longitudinal chassis rails + diagonal strut braces
        add_tube(bm, [Vector((sx * 0.44, 1.92, 0.38)), Vector((sx * 0.46, 1.42, 0.46)), Vector((sx * 0.54, 0.80, 0.50))], 0.026, ALLOY)
        add_tube(bm, [Vector((sx * 0.44, 1.72, 0.38)), Vector((sx * 0.56, 1.29, 0.65)), Vector((sx * 0.62, 0.80, 0.72))], 0.022, STEEL)
        add_tube(bm, [Vector((sx * 0.46, 1.42, 0.46)), Vector((sx * 0.56, 1.29, 0.65))], 0.022, RED)
    # Front strut tower cross brace + central vertical radiator frame & core fins
    add_tube(bm, [Vector((-0.56, 1.29, 0.65)), Vector((0.0, 1.33, 0.68)), Vector((0.56, 1.29, 0.65))], 0.018, RED)
    add_box(bm, Vector((0.0, 1.86, 0.34)), (0.98, 0.055, 0.28), DARK, rot_x=0.28)
    for x in (-0.36, -0.18, 0.0, 0.18, 0.36):
        add_box(bm, Vector((x, 1.84, 0.34)), (0.015, 0.062, 0.28), SILVER, rot_x=0.28)

    # 2. Carbon monocoque tub spine + sill crash boxes + door intrusion beams + A/B roll cage hoop
    add_box(bm, Vector((0.0, 0.10, 0.155)), (1.18, 1.55, 0.045), CARBON)
    add_box(bm, Vector((0.0, 0.78, 0.44)), (1.28, 0.055, 0.52), CARBON)   # Front firewall bulkhead
    add_box(bm, Vector((0.0, -0.58, 0.52)), (1.32, 0.065, 0.72), CARBON)  # Rear B-pillar engine bulkhead
    for sx in (-1, 1):
        # Sill rocker crash beam (inside rockers x ~ 0.90)
        add_box(bm, Vector((sx * 0.77, 0.10, 0.21)), (0.08, 1.68, 0.11), ALLOY)
        # Side door intrusion bar (strictly inside door skin 0.95 & outside interior door 0.84 -> x = 0.805)
        add_tube(bm, [Vector((sx * 0.79, 0.74, 0.46)), Vector((sx * 0.81, 0.16, 0.42)), Vector((sx * 0.80, -0.42, 0.48))], 0.022, STEEL)
        # Internal Roll Cage Halo (hugs inside roof/pillars carefully)
        add_tube(bm, [
            Vector((sx * 0.58, -0.50, 0.38)),
            Vector((sx * 0.62, -0.46, 0.82)),
            Vector((sx * 0.54, -0.35, 1.07)),
            Vector((sx * 0.52, 0.32, 1.02)),
            Vector((sx * 0.64, 0.68, 0.74)),
        ], 0.017, ALLOY)
    # Overhead rear roll hoop cross bar + diagonal
    add_tube(bm, [Vector((-0.54, -0.36, 1.07)), Vector((0.0, -0.36, 1.09)), Vector((0.54, -0.36, 1.07))], 0.018, ALLOY)
    add_tube(bm, [Vector((-0.58, -0.52, 0.42)), Vector((0.54, -0.38, 1.05))], 0.016, RED)

    # 3. Rear W16 tubular engine spaceframe + rear crash beam + suspension tower X-brace
    for sx in (-1, 1):
        add_tube(bm, [Vector((sx * 0.50, -0.60, 0.58)), Vector((sx * 0.54, -1.42, 0.70)), Vector((sx * 0.46, -2.06, 0.44))], 0.022, ALLOY)
        add_tube(bm, [Vector((sx * 0.46, -0.60, 0.28)), Vector((sx * 0.46, -1.42, 0.42)), Vector((sx * 0.46, -2.06, 0.38))], 0.024, STEEL)
    add_tube(bm, [Vector((-0.54, -1.42, 0.70)), Vector((0.0, -0.96, 0.74)), Vector((0.54, -1.42, 0.70))], 0.017, RED)
    add_tube(bm, [Vector((-0.46, -0.65, 0.64)), Vector((0.52, -1.42, 0.68))], 0.016, ALLOY)
    add_tube(bm, [Vector((0.46, -0.65, 0.64)), Vector((-0.52, -1.42, 0.68))], 0.016, ALLOY)
    add_box(bm, Vector((0.0, -2.08, 0.38)), (1.10, 0.065, 0.085), SILVER)

    bmesh.ops.triangulate(bm, faces=bm.faces)
    me = bpy.data.meshes.new('02 · Tubular Exoskeleton Frame')
    for m in str1_mats:
        me.materials.append(m)
    bm.to_mesh(me)
    bm.free()
    for p in me.polygons:
        p.use_smooth = True
    ob = bpy.data.objects.new('02 · Tubular Exoskeleton Frame', me)
    coll.objects.link(ob)
    return ob


def build_license_plate(coll, str1_mats):
    """Build STR1 rear registration plate cleanly so measureParts & plateFit detect & detach it."""
    bm = bmesh.new()
    # Rear plate recess on Veyron: y_bl ~ -2.238 (Three.js z ~ +2.238 > 1.8), z_bl ~ 0.365
    y0 = -2.225
    zc = 0.375
    hw, hh = 0.256, 0.056
    t = 0.008
    add_box(bm, Vector((0.0, y0, zc)), (hw * 2, t, hh * 2), IVORY)
    for sx in (-1, 1):
        add_box(bm, Vector((sx * (hw - 0.024), y0 - 0.002, zc)), (0.044, t, hh * 2), BLUE)
    bmesh.ops.triangulate(bm, faces=bm.faces)
    me = bpy.data.meshes.new('11 · Registration Plate')
    for m in str1_mats:
        me.materials.append(m)
    bm.to_mesh(me)
    bm.free()
    ob = bpy.data.objects.new('11 · Registration Plate', me)
    coll.objects.link(ob)
    return ob


def build_driver_preview(coll):
    """Seated Bugatti driver character figure for Blender viewport visibility (excluded from .glb/.car)."""
    bm = bmesh.new()
    mat_suit = bpy.data.materials.new('Driver • Suit')
    mat_suit.use_nodes = True
    bsdf = mat_suit.node_tree.nodes.get('Principled BSDF')
    bsdf.inputs['Base Color'].default_value = (0.035, 0.045, 0.068, 1.0)
    bsdf.inputs['Roughness'].default_value = 0.62

    mat_helm = bpy.data.materials.new('Driver • Helmet')
    mat_helm.use_nodes = True
    bsdf_h = mat_helm.node_tree.nodes.get('Principled BSDF')
    bsdf_h.inputs['Base Color'].default_value = (0.86, 0.88, 0.91, 1.0)
    bsdf_h.inputs['Roughness'].default_value = 0.14
    bsdf_h.inputs['Coat Weight'].default_value = 0.8

    mat_vis = bpy.data.materials.new('Driver • Visor')
    mat_vis.use_nodes = True
    bsdf_v = mat_vis.node_tree.nodes.get('Principled BSDF')
    bsdf_v.inputs['Base Color'].default_value = (0.02, 0.06, 0.12, 1.0)
    bsdf_v.inputs['Metallic'].default_value = 0.8
    bsdf_v.inputs['Roughness'].default_value = 0.06

    # Pelvis & torso seated in driver seat (-0.390, y ~ -0.02..0.12, z ~ 0.34..0.82)
    bmesh.ops.create_icosphere(bm, subdivisions=2, radius=0.145, matrix=Matrix.Translation((-0.390, -0.08, 0.56)) @ Matrix.Rotation(-0.32, 4, 'X') @ Matrix.Diagonal((1.35, 0.82, 1.75, 1.0)))
    for f in bm.faces:
        f.material_index = 0
    prev = len(bm.faces)

    # Helmet
    bmesh.ops.create_icosphere(bm, subdivisions=3, radius=0.118, matrix=Matrix.Translation((-0.390, -0.115, 0.875)) @ Matrix.Diagonal((0.92, 1.10, 1.05, 1.0)))
    for f in bm.faces[prev:]:
        f.material_index = 1
    prev = len(bm.faces)

    # Visor band
    add_box(bm, Vector((-0.390, -0.015, 0.882)), (0.17, 0.055, 0.072), 2)

    # Thighs + Arms reaching toward steering wheel (-0.390 ± 0.17, 0.48, 0.74)
    for sx in (-1, 1):
        add_tube(bm, [Vector((-0.390 + sx * 0.105, -0.02, 0.35)), Vector((-0.390 + sx * 0.125, 0.34, 0.39)), Vector((-0.390 + sx * 0.11, 0.58, 0.25))], 0.062, 0, res=10)
        add_tube(bm, [Vector((-0.390 + sx * 0.19, -0.03, 0.69)), Vector((-0.390 + sx * 0.22, 0.22, 0.62)), Vector((-0.390 + sx * 0.175, 0.47, 0.74))], 0.044, 0, res=10)

    bmesh.ops.triangulate(bm, faces=bm.faces)
    me = bpy.data.meshes.new('99 · Driver Character (Blender Reference)')
    for m in (mat_suit, mat_helm, mat_vis):
        me.materials.append(m)
    bm.to_mesh(me)
    bm.free()
    for p in me.polygons:
        p.use_smooth = True
    ob = bpy.data.objects.new('99 · Driver Character', me)
    coll.objects.link(ob)
    return ob


def make_plane_uv_mesh(name, coll, verts_world, faces, uvs, mat):
    me = bpy.data.meshes.new(name)
    me.materials.append(mat)
    me.from_pydata(verts_world, [], faces)
    me.update(calc_edges=True)
    uvl = me.uv_layers.new(name='UVMap').data
    for poly in me.polygons:
        for li in poly.loop_indices:
            vi = me.loops[li].vertex_index
            uvl[li].uv = uvs[vi]
        poly.material_index = 0
        poly.use_smooth = True
    ob = bpy.data.objects.new(name, me)
    coll.objects.link(ob)
    return ob


def build_detail_disc(bm, uv_list, center, normal, radius, uv_box, segments=32):
    """Add a clean circular gauge face inside a chrome dial bezel with UV bounds (u0, v0, u1, v1)."""
    n = normal.normalized()
    right = Vector((1, 0, 0)) if abs(n.x) < 0.8 else Vector((0, 0, 1))
    u_ax = n.cross(right).normalized()
    # Wait: ensure +u is right (+X on car viewer looking forward +Y, so n ~ (0,-1,0) -> +X is right!)
    right_v = Vector((0, 0, 1)).cross(-n).normalized()  # up x fwd = +X!
    up_v = (-n).cross(right_v).normalized()
    # Wait: verify right_v.x > 0
    if right_v.x < 0:
        right_v = -right_v
    if up_v.z < 0:
        up_v = -up_v

    u0, v0, u1, v1 = uv_box
    uc, vc = 0.5 * (u0 + u1), 0.5 * (v0 + v1)
    ru, rv = 0.5 * (u1 - u0), 0.5 * (v1 - v0)

    c_v = bm.verts.new(center)
    uv_list[c_v] = (uc, vc)
    ring = []
    for i in range(segments):
        ang = i * 2.0 * pi / segments
        ca, sa = cos(ang), sin(ang)
        pt = center + (right_v * ca + up_v * sa) * radius
        vtx = bm.verts.new(pt)
        ring.append(vtx)
        uv_list[vtx] = (uc + ca * ru, vc + sa * rv)
    for i in range(segments):
        v1 = ring[i]
        v2 = ring[(i + 1) % segments]
        bm.faces.new((c_v, v1, v2))


def main():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.context.preferences.filepaths.save_version = 0
    scene = bpy.context.scene
    scene.unit_settings.system = 'METRIC'
    scene.name = 'Bugatti Veyron · Studio'

    print(f"Importing {FBX_PATH} ...", flush=True)
    bpy.ops.import_scene.fbx(filepath=str(FBX_PATH))
    bpy.context.view_layer.update()

    # Bake Strada canonical Blender transform (+Y forward, -X driver left, +Z up, ground Z=0)
    to_bl = Matrix.Diagonal((-100.0, -100.0, 100.0, 1.0))
    for ob in bpy.data.objects:
        if ob.type != 'MESH':
            continue
        mw = to_bl @ ob.matrix_world
        ob.parent = None
        ob.matrix_world = Matrix.Identity(4)
        ob.data.transform(mw)
        ob.data.update()

    min_z = min(v.co.z for o in bpy.data.objects if o.type == 'MESH' and o.data.vertices for v in o.data.vertices)
    for o in bpy.data.objects:
        if o.type == 'MESH' and o.data.vertices:
            o.data.transform(Matrix.Translation((0.0, 0.0, -min_z)))
            o.data.update()

    # Snapshot all raw meshes & textures before restructuring scene
    raw_caches = {}
    for m in bpy.data.materials:
        raw_caches[m.name] = image_cache(m)

    tan_img = make_tan_leather_texture(TEX_DIR / 'Bugatti_VeyronGrandSportVitesse_2012_InteriorD_DiffuseAOSO.png', TAN_TEX)
    tan_img.pack()
    badge_img = bpy.data.images.load(str(TEX_DIR / 'Bugatti_VeyronGrandSportVitesse_2012_BadgeD_DiffuseAOSO.png'), check_existing=True)
    badge_img.pack()

    str1_mats = make_str1_materials()

    # =========================================================================
    # PART A: Extract & Classify External Coachwork + Windows + Lights + Wheels
    # =========================================================================
    buckets = {k: [] for k in (
        'paint_shell', 'body_trim', 'mirror_l', 'mirror_r',
        'glass_windshield', 'glass_rear', 'glass_left', 'glass_right', 'glass_frit',
        'lights_cover', 'lights_body', 'caliper_rl', 'caliper_rr', 'caliper_fl', 'caliper_fr',
        'wheel_fr',
    )}

    # Also collect detail interior objects to refine for veyron-studio.glb
    detail_sources = {}
    b1 = bpy.data.objects.get('b_1:Kit3_Coloured_Geo_lodA')
    b2 = bpy.data.objects.get('b_2:Kit3_Paint_Geo_lodA')
    b3 = bpy.data.objects.get('b_3:Kit3_Engine_Geo_lodA')
    intr = bpy.data.objects.get('Kit3_Interior_Geo_lodA')
    win = bpy.data.objects.get('Kit3_Window_Geo_lodA')
    win_in = bpy.data.objects.get('Kit3_WindowInside_Geo_lodA')
    light = bpy.data.objects.get('Kit3_Light_Geo_lodA')
    badge = bpy.data.objects.get('Kit3_Badge_Geo_lodA')
    carbon1 = bpy.data.objects.get('Kit3_Carbon1_Geo_lodA')
    sbelts = bpy.data.objects.get('SeatBelt_Geo_lodA')
    plate_mfg = bpy.data.objects.get('ManufacturerPlate_Geo_lodA')

    mirror_glass_polys = {'L': [], 'R': []}

    def push_faces(bkey, ob, flist, mid_list):
        me = ob.data
        verts = np.array([v.co for v in me.vertices], dtype=np.float32)
        vnorms = np.array([v.normal for v in me.vertices], dtype=np.float32)
        used = sorted({vi for fv in flist for vi in fv})
        if not used:
            return
        remap = {vi: i for i, vi in enumerate(used)}
        lv = verts[used]
        ln = vnorms[used]
        lf = [tuple(remap[vi] for vi in fv) for fv in flist]
        buckets[bkey].append((lv, ln, lf, mid_list))

    # 1. Process Wheels -> Wheel FR master + 4 Calipers
    wheel_faces = []
    cal_buckets = {'RL': [], 'RR': [], 'FL': [], 'FR': []}
    for ob in bpy.data.objects:
        if ob.type != 'MESH' or not ob.data.polygons:
            continue
        me = ob.data
        mnm = me.materials[0].name if me.materials and me.materials[0] else ''
        tc = raw_caches.get(mnm)
        pts_o = [v.co for v in me.vertices]
        c = sum(pts_o, Vector()) / len(pts_o)
        if ob.name.startswith('polySurface') and ('Wheel' in mnm or mnm in ('CHROME', 'BLUE_COL')):
            if c.x > 0.5 and c.y > 0.5:  # FR wheel -> master!
                uv_l = me.uv_layers.active.data if me.uv_layers.active else None
                fl, ml = [], []
                for p in me.polygons:
                    fvs = list(p.vertices)
                    if 'CHROME' in mnm:
                        mid = SILVER
                    elif 'BLUE_COL' in mnm:
                        mid = BLUE
                    else:
                        u = sum(uv_l[li].uv.x for li in p.loop_indices) / len(p.loop_indices) if uv_l else 0.0
                        v = sum(uv_l[li].uv.y for li in p.loop_indices) / len(p.loop_indices) if uv_l else 0.0
                        r, g, b, _ = sample(tc, u, v)
                        # Tire tread/sidewall sits outer ring in radius or dark matte rubber!
                        pc = p.center
                        rad = math.hypot(pc.y - FRONT_AXLE, pc.z - FRONT_RADIUS)
                        if rad > 0.252:
                            mid = TIRE
                        elif (r + g + b) > 1.25:
                            mid = SILVER
                        elif b > r * 1.15:
                            mid = ALLOY
                        else:
                            mid = DARK
                    fl.append(fvs)
                    ml.append(mid)
                push_faces('wheel_fr', ob, fl, ml)
        elif 'Calliper' in mnm or 'CalliperParking' in ob.name:
            slot = ('R' if c.y < 0 else 'F') + ('L' if c.x < 0 else 'R')
            bkey = 'caliper_' + slot.lower()
            is_blue = 'Gloss' in mnm or 'Calliper' in mnm
            push_faces(bkey, ob, [list(p.vertices) for p in me.polygons], [BLUE if 'parking' not in ob.name.lower() else RED] * len(me.polygons))

    # 2. b_1:Kit3_Coloured_Geo_lodA (Two-Tone Painted Doors/Fenders/Hood/Bumper + Wing Mirrors + Chrome Trim)
    if b1:
        me = b1.data
        bm_b1 = bmesh.new()
        bm_b1.from_mesh(me)
        bm_b1.faces.ensure_lookup_table()
        # Identify isolated small hardware chrome components (horseshoe bezel, door handles, exhaust tips, fuel cap)
        # so large painted hood/fender shells NEVER get cut by an XYZ threshold!
        chrome_mask = {f.index for f in bm_b1.faces if f.material_index < len(me.materials) and 'CHROME' in me.materials[f.material_index].name}
        hw_chrome_faces = set()
        vis_b1 = set()
        for f in bm_b1.faces:
            if f.index not in chrome_mask or f.index in vis_b1:
                continue
            st = [f]
            vis_b1.add(f.index)
            comp = []
            while st:
                cur = st.pop()
                comp.append(cur)
                for e in cur.edges:
                    for lf in e.link_faces:
                        if lf.index in chrome_mask and lf.index not in vis_b1:
                            vis_b1.add(lf.index)
                            st.append(lf)
            pts = [v.co for cf in comp for v in cf.verts]
            xmin, xmax = min(p.x for p in pts), max(p.x for p in pts)
            ymin, ymax = min(p.y for p in pts), max(p.y for p in pts)
            zmin, zmax = min(p.z for p in pts), max(p.z for p in pts)
            cx = 0.5 * (xmin + xmax)
            is_horseshoe = max(abs(xmin), abs(xmax)) < 0.195 and ymin > 2.04 and zmax < 0.59
            is_handle = abs(cx) > 0.90 and ymin > -0.35 and ymax < 0.0 and zmin > 0.65
            is_exhaust = max(abs(xmin), abs(xmax)) < 0.28 and ymax < -2.10 and zmax < 0.42
            is_fuelcap = abs(cx) > 0.78 and ymax < -0.55 and zmin > 0.78
            is_badge_ring = max(abs(xmin), abs(xmax)) < 0.09 and (ymin > 1.98 or ymax < -2.10)
            is_rollhoop = max(abs(xmin), abs(xmax)) < 0.60 and ymin > -0.60 and ymax < -0.45 and zmin > 1.00
            if is_horseshoe or is_handle or is_exhaust or is_fuelcap or is_badge_ring or is_rollhoop:
                hw_chrome_faces.update(cf.index for cf in comp)
        bm_b1.free()

        sub = {}
        for idx_p, p in enumerate(me.polygons):
            c = p.center
            mnm = me.materials[p.material_index].name if p.material_index < len(me.materials) else ''
            fvs = list(p.vertices)
            # Wing mirrors bounding box (|x| > 0.84, 0.39 < y < 0.64, 0.80 < z < 0.99)
            if abs(c.x) > 0.84 and 0.39 < c.y < 0.64 and 0.80 < c.z < 0.99:
                if 'Coloured' in mnm and p.normal.y < -0.72 and abs(c.x) > 0.89 and c.y < 0.52:
                    mirror_glass_polys['L' if c.x < 0 else 'R'].append((me, p))
                    continue
                bkey = 'mirror_l' if c.x < 0 else 'mirror_r'
                sub.setdefault(bkey, ([], []))
                sub[bkey][0].append(fvs)
                sub[bkey][1].append(PAINT if 'CHROME' in mnm else DARK)
                continue

            if 'CHROME' in mnm:
                is_belt_trim = c.z > 0.80 and abs(c.x) > 0.66 and -0.52 < c.y < 0.65
                if idx_p in hw_chrome_faces or is_belt_trim:
                    sub.setdefault('body_trim', ([], []))
                    sub['body_trim'][0].append(fvs)
                    sub['body_trim'][1].append(CHROME)
                else:
                    sub.setdefault('paint_shell', ([], []))
                    sub['paint_shell'][0].append(fvs)
                    sub['paint_shell'][1].append(PAINT)
            elif 'BLUE_COL' in mnm:
                # Signature lower splitter / side sill / rear clam accents
                sub.setdefault('paint_shell', ([], []))
                sub['paint_shell'][0].append(fvs)
                sub['paint_shell'][1].append(CARBON if c.z < 0.28 or c.y < -0.5 else BLUE)
            else:
                sub.setdefault('body_trim', ([], []))
                sub['body_trim'][0].append(fvs)
                sub['body_trim'][1].append(DARK)
        for bk, (fl, ml) in sub.items():
            push_faces(bk, b1, fl, ml)

    # 3. b_2:Kit3_Paint_Geo_lodA (Veyron exposed gloss carbon rear clam, roof, front chin & pillars)
    if b2:
        me = b2.data
        fl = [list(p.vertices) for p in me.polygons]
        ml = [CARBON for _ in me.polygons]
        push_faces('paint_shell', b2, fl, ml)

    # 4. b_3 Engine + Grilles + Base + Textured -> 02 Structure/Engine
    for nm, def_mat in [
        ('b_3:Kit3_Engine_Geo_lodA', ALLOY),
        ('Kit3_Base_Geo_lodA', DARK),
        ('Kit3_Grille1_Geo_lodA', DARK),
        ('Kit3_Grille2_Geo_lodA', DARK),
        ('Grille3_Geo_lodA', SILVER),
        ('Grille4_Geo_lodA', DARK),
        ('Grille5_Geo_lodA', SILVER),
        ('Grille6_Geo_lodA', SILVER),
        ('Grille7_Geo_lodA', DARK),
        ('Kit3_Grille8_Geo_lodA', DARK),
        ('Kit3_Grille9_Geo_lodA', DARK),
        ('Kit3_Textured_Geo_lodA', CARBON),
    ]:
        ob = bpy.data.objects.get(nm)
        if not ob or not ob.data.polygons:
            continue
        me = ob.data
        fl, ml = [], []
        for p in me.polygons:
            fl.append(list(p.vertices))
            if 'Engine' in nm:
                c = p.center
                if abs(c.x) < 0.26 and c.y < -1.1 and c.z > 0.72:
                    ml.append(SILVER)
                elif abs(c.x) < 0.35 and c.y < -1.5:
                    ml.append(STEEL)
                else:
                    ml.append(def_mat)
            else:
                ml.append(def_mat)
        push_faces('body_trim', ob, fl, ml)

    # 5. Windows -> 03 Windshield, 05 Roof Glass, 07 Door L, 08 Door R, 11 Frit, Rear Red Lamp
    for src_w in (win, win_in):
        if not src_w or not src_w.data.polygons:
            continue
        me = src_w.data
        sub = {}
        for p in me.polygons:
            c = p.center
            mnm = me.materials[p.material_index].name if p.material_index < len(me.materials) else ''
            fvs = list(p.vertices)
            # Exclude mirror LED indicator lens -> lights_cover
            if abs(c.x) > 0.96 and 0.42 < c.y < 0.60 and 0.89 < c.z < 0.94:
                sub.setdefault('lights_cover', ([], []))
                sub['lights_cover'][0].append(fvs)
                sub['lights_cover'][1].append(WHITE)
                continue
            if 'RED_GLASS' in mnm:
                sub.setdefault('lights_cover', ([], []))
                sub['lights_cover'][0].append(fvs)
                sub['lights_cover'][1].append(STOP)
                continue
            # Headlight / taillight covers (forward y > 1.7 or rear y < -1.7)
            if c.y > 1.65 or c.y < -1.65:
                sub.setdefault('lights_cover', ([], []))
                sub['lights_cover'][0].append(fvs)
                sub['lights_cover'][1].append(RUBY if c.y < -1.65 else GLASS)
                continue
            # Cabin panes separated cleanly so each pane is >= 24 verts and non-adjacent
            if c.z > 1.11 and -0.45 < c.y < 0.45 and abs(c.x) < 0.60:
                bk = 'glass_rear'   # Skylight roof panes
            elif abs(c.x) < 0.65 and c.y > 0.25 and c.z > 0.72:
                bk = 'glass_windshield'
            elif c.x < -0.58 and -0.55 < c.y < 0.55 and c.z > 0.70:
                bk = 'glass_left'
            elif c.x > 0.58 and -0.55 < c.y < 0.55 and c.z > 0.70:
                bk = 'glass_right'
            else:
                bk = 'glass_frit'
            sub.setdefault(bk, ([], []))
            sub[bk][0].append(fvs)
            sub[bk][1].append(GLASS if bk != 'glass_frit' else PIANO)
        for bk, (fl, ml) in sub.items():
            push_faces(bk, src_w, fl, ml)

    # 6. Lights (`Kit3_Light_Geo_lodA`) -> 09 Optics & 10 Lenses
    if light and light.data.polygons:
        me = light.data
        uv_l = me.uv_layers.active.data if me.uv_layers.active else None
        tc = raw_caches.get(me.materials[0].name) if me.materials else None
        sub = {}
        for p in me.polygons:
            c = p.center
            fvs = list(p.vertices)
            u = sum(uv_l[li].uv.x for li in p.loop_indices) / len(p.loop_indices) if uv_l else 0.5
            v = sum(uv_l[li].uv.y for li in p.loop_indices) / len(p.loop_indices) if uv_l else 0.5
            r, g, b, _ = sample(tc, u, v)
            lum = 0.3 * r + 0.59 * g + 0.11 * b
            if c.y > 1.50:  # Headlights
                if lum > 0.42:
                    sub.setdefault('lights_cover', ([], []))[0].append(fvs)
                    sub['lights_cover'][1].append(WHITE)
                else:
                    sub.setdefault('lights_body', ([], []))[0].append(fvs)
                    sub['lights_body'][1].append(CHROME if lum > 0.18 else PIANO)
            elif c.y < -1.50:  # Twin Veyron circular tail lamps
                if lum > 0.25 and r >= b * 0.9:
                    sub.setdefault('lights_cover', ([], []))[0].append(fvs)
                    sub['lights_cover'][1].append(STOP if math.hypot(abs(c.x) - 0.55, c.z - 0.71) < 0.095 else LED)
                else:
                    sub.setdefault('lights_body', ([], []))[0].append(fvs)
                    sub['lights_body'][1].append(RUBY if lum > 0.12 else CHROME)
            else:
                sub.setdefault('lights_cover', ([], []))[0].append(fvs)
                sub['lights_cover'][1].append(WHITE)
        for bk, (fl, ml) in sub.items():
            push_faces(bk, light, fl, ml)

    # Front red Bugatti EB badge + exterior rear/side badges -> 02 · Structure, Grilles & W16 (visible on chassis)
    if badge and badge.data.polygons:
        me_bd = badge.data
        fl_bd, ml_bd = [], []
        for p in me_bd.polygons:
            c = p.center
            if c.y > 1.95:
                fl_bd.append(list(p.vertices))
                ml_bd.append(RED)
            elif c.y < -0.55 or abs(c.x) > 0.72:
                fl_bd.append(list(p.vertices))
                ml_bd.append(CHROME)
        if fl_bd:
            push_faces('body_trim', badge, fl_bd, ml_bd)

    # Extract interior copy objects BEFORE cleanup
    intr_mesh_copy = intr.data.copy() if intr else None
    carbon1_copy = carbon1.data.copy() if carbon1 else None
    sbelt_copy = sbelts.data.copy() if sbelts else None
    badge_copy = badge.data.copy() if badge else None
    plate_mfg_copy = plate_mfg.data.copy() if plate_mfg else None

    # Copy mirror glass polygons safely into standalone data arrays before wiping scene objects
    wing_raw = {}
    for side, items in mirror_glass_polys.items():
        if items:
            wing_raw[side] = [([Vector(me.vertices[vi].co) for vi in p.vertices], Vector(p.normal)) for me, p in items]

    # Wipe raw FBX objects cleanly so the studio .blend stays pristine
    for ob in list(bpy.data.objects):
        bpy.data.objects.remove(ob, do_unlink=True)
    for m in list(bpy.data.meshes):
        if m not in (intr_mesh_copy, carbon1_copy, sbelt_copy, badge_copy, plate_mfg_copy):
            bpy.data.meshes.remove(m)
    for m in list(bpy.data.materials):
        if m not in str1_mats:
            bpy.data.materials.remove(m)

    # =========================================================================
    # PART B: Assemble Organized Studio Collections
    # =========================================================================
    root_coll = bpy.data.collections.new('Bugatti Veyron · Ettore Studio')
    scene.collection.children.link(root_coll)
    col_body = bpy.data.collections.new('01 · Exterior Coachwork & Glass')
    col_exo = bpy.data.collections.new('02 · Exoskeleton & W16 Frame')
    col_wheel = bpy.data.collections.new('03 · Wheel Master')
    col_cabin = bpy.data.collections.new('04 · Atelier Interior')
    col_steer = bpy.data.collections.new('05 · Steering & Controls')
    col_gauges = bpy.data.collections.new('06 · Gauges, C-Bar & Mirrors')
    col_driver = bpy.data.collections.new('99 · Blender Driver Preview')
    for c in (col_body, col_exo, col_wheel, col_cabin, col_steer, col_gauges, col_driver):
        root_coll.children.link(c)

    def combine_bucket(bkey, target_coll, obj_name, weld=True, tx_fn=None):
        items = buckets.get(bkey, [])
        if not items:
            return None
        vv = np.vstack([x[0] for x in items])
        nn = np.vstack([x[1] for x in items])
        all_f, all_m = [], []
        off = 0
        for lv, _, lf, lm in items:
            all_f.extend(tuple(vi + off for vi in fv) for fv in lf)
            all_m.extend(lm)
            off += len(lv)
        if tx_fn is not None:
            vv, nn = tx_fn(vv, nn)
        ob = mesh_from_faces(obj_name, target_coll, vv, nn, all_f, all_m, str1_mats)
        if weld:
            bm = bmesh.new()
            bm.from_mesh(ob.data)
            bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=0.0003)
            bmesh.ops.triangulate(bm, faces=bm.faces)
            bm.to_mesh(ob.data)
            bm.free()
        return ob

    ob_paint = combine_bucket('paint_shell', col_body, '01 · Coachwork & Aero')
    if ob_paint:
        subdivide_long_edges(ob_paint, max_edge=0.095, passes=1)

    ob_trim = combine_bucket('body_trim', col_exo, '02 · Structure, Grilles & W16', weld=False)
    if ob_trim and len(ob_trim.data.polygons) > 30000:
        mod_t = ob_trim.modifiers.new('OptimizeStructure', 'DECIMATE')
        mod_t.ratio = 0.65
        bpy.context.view_layer.objects.active = ob_trim
        bpy.ops.object.modifier_apply(modifier=mod_t.name)
    ob_exo = build_exoskeleton(col_exo, str1_mats)

    ob_ws = combine_bucket('glass_windshield', col_body, '03 · Windshield Glass')
    if ob_ws:
        subdivide_long_edges(ob_ws, max_edge=0.085, passes=1)
    ob_ml = combine_bucket('mirror_l', col_body, '04 · Mirror Left')
    ob_rg = combine_bucket('glass_rear', col_body, '05 · Roof Glass')
    if ob_rg:
        subdivide_long_edges(ob_rg, max_edge=0.085, passes=1)
    ob_mr = combine_bucket('mirror_r', col_body, '06 · Mirror Right')
    ob_gl = combine_bucket('glass_left', col_body, '07 · Door Glass Left')
    if ob_gl:
        subdivide_long_edges(ob_gl, max_edge=0.085, passes=1)
    ob_plate = build_license_plate(col_body, str1_mats)
    ob_gr = combine_bucket('glass_right', col_body, '08 · Door Glass Right')
    if ob_gr:
        subdivide_long_edges(ob_gr, max_edge=0.085, passes=1)
    ob_lbody = combine_bucket('lights_body', col_body, '09 · Headlight & Tail Optics', weld=False)
    ob_lcov = combine_bucket('lights_cover', col_body, '10 · Lamp Lenses', weld=False)
    ob_frit = combine_bucket('glass_frit', col_body, '11 · Glass Ceramic Frit', weld=False)

    # Brake calipers strictly last in [RL, RR, FL, FR]
    ob_crl = combine_bucket('caliper_rl', col_body, '12 · Caliper RL')
    ob_crr = combine_bucket('caliper_rr', col_body, '13 · Caliper RR')
    ob_cfl = combine_bucket('caliper_fl', col_body, '14 · Caliper FL')
    ob_cfr = combine_bucket('caliper_fr', col_body, '15 · Caliper FR')

    body_objs = [o for o in (
        ob_paint, ob_exo, ob_trim, ob_ws, ob_ml, ob_rg, ob_mr, ob_gl, ob_plate, ob_gr,
        ob_lbody, ob_lcov, ob_frit, ob_crl, ob_crr, ob_cfl, ob_cfr
    ) if o is not None]

    # Wheel Master (centered at (0,0,0), radial scale REAR/FRONT)
    def center_wheel(vv, nn):
        out = vv.copy()
        out[:, 0] -= 0.8635
        out[:, 1] -= FRONT_AXLE
        out[:, 2] -= FRONT_RADIUS
        r_max = float(np.sqrt(out[:, 1] ** 2 + out[:, 2] ** 2).max()) or FRONT_RADIUS
        s_yz = REAR_RADIUS / r_max
        out[:, 1] *= s_yz
        out[:, 2] *= s_yz
        return out, nn

    ob_wheel = combine_bucket('wheel_fr', col_wheel, '33 · Bugatti Vitesse Wheel Master', weld=True, tx_fn=center_wheel)
    wheel_objs = [ob_wheel] if ob_wheel else []

    # Visual wheel preview copies in Blender scene (not exported to STR1 body packet)
    col_wprev = bpy.data.collections.new('98 · Blender Wheel Preview')
    root_coll.children.link(col_wprev)
    if ob_wheel:
        for nm_w, wx, wy, wr in [
            ('Veyron · Wheel RL', -OFFSET, REAR_AXLE, REAR_RADIUS),
            ('Veyron · Wheel RR', OFFSET, REAR_AXLE, REAR_RADIUS),
            ('Veyron · Wheel FL', -OFFSET, FRONT_AXLE, FRONT_RADIUS),
            ('Veyron · Wheel FR', OFFSET, FRONT_AXLE, FRONT_RADIUS),
        ]:
            wc = ob_wheel.copy()
            col_wprev.objects.link(wc)
            wc.name = nm_w
            wc.location = (wx, wy, wr)
            s = wr / REAR_RADIUS
            wc.scale = (-1.0 if wx < 0 else 1.0, s, s)

    # =========================================================================
    # PART C: Build Bugatti Chiron-Inspired Saddle Tan Interior + Gauges + Steer
    # =========================================================================
    def make_cabin_mat(name, base_rgb, metal=0.0, rough=0.45, img=None, emissive=None, em_str=0.0):
        mat = bpy.data.materials.new(name)
        mat.diffuse_color = (*base_rgb, 1.0)
        mat.metallic = metal
        mat.roughness = rough
        mat.use_nodes = True
        nt = mat.node_tree
        bsdf = nt.nodes.get('Principled BSDF')
        bsdf.inputs['Base Color'].default_value = (*base_rgb, 1.0)
        bsdf.inputs['Metallic'].default_value = metal
        bsdf.inputs['Roughness'].default_value = rough
        if img is not None:
            tex = nt.nodes.new('ShaderNodeTexImage')
            tex.image = img
            nt.links.new(tex.outputs['Color'], bsdf.inputs['Base Color'])
        if emissive is not None:
            bsdf.inputs['Emission Color'].default_value = (*emissive, 1.0)
            bsdf.inputs['Emission Strength'].default_value = em_str
        return mat

    mat_pelle = make_cabin_mat('Veyron Pelle', (0.72, 0.36, 0.14), 0.0, 0.56, img=tan_img)
    mat_nappa = make_cabin_mat('Veyron Nappa', (0.045, 0.048, 0.055), 0.0, 0.52, img=tan_img)
    mat_carbon = make_cabin_mat('Veyron Carbon', (0.032, 0.036, 0.044), 0.15, 0.28)
    mat_alum = make_cabin_mat('Veyron Alluminio', (0.68, 0.70, 0.74), 0.92, 0.22)
    mat_chrome = make_cabin_mat('Veyron Chrome', (0.86, 0.88, 0.91), 1.0, 0.08)
    mat_blue_btn = make_cabin_mat('Veyron ButtonBlue', (0.05, 0.30, 0.88), 0.25, 0.24, emissive=(0.10, 0.42, 0.95), em_str=0.45)
    mat_badge = make_cabin_mat('Veyron Badge', (0.88, 0.88, 0.88), 0.35, 0.18, img=badge_img)
    mat_specchio = make_cabin_mat('Atelier Specchio', (0.65, 0.72, 0.78), 1.0, 0.02)
    mat_telem = make_cabin_mat('Veyron Telemetry', (0.08, 0.10, 0.14), 0.0, 0.16, emissive=(0.45, 0.75, 1.0), em_str=1.0)
    mat_cbar = make_cabin_mat('Veyron ShiftCBar', (0.78, 0.92, 1.0), 0.0, 0.10, emissive=(0.65, 0.88, 1.0), em_str=2.2)

    glb_objs = []

    # 1. Partition Kit3_Interior_Geo_lodA cleanly into:
    #    - Steering Wheel pieces (center in steering hub box & y < 0.553, z < 0.875)
    #    - Fixed Cabin pieces split by material role (Saddle Tan Leather, Carbon, Billet Aluminum, Chrome)
    if intr_mesh_copy:
        bm = bmesh.new()
        bm.from_mesh(intr_mesh_copy)
        bm.faces.ensure_lookup_table()
        uv_l = bm.loops.layers.uv.active
        intr_bvh = BVHTree.FromBMesh(bm)

        # Recess the old static dark dial faces + raw mirror face slightly into dash (+Y) so live glass/dials never Z-fight
        dial_recess = [
            (Vector((-0.3899, 0.7500, 0.8050)), 0.044),
            (Vector((-0.2930, 0.7304, 0.7586)), 0.030),
            (Vector((-0.4872, 0.7304, 0.7586)), 0.030),
            (Vector((-0.4768, 0.7487, 0.8270)), 0.018),
            (Vector((-0.3032, 0.7487, 0.8267)), 0.018),
            (Vector((0.0000,  0.7154, 0.7748)), 0.022),
        ]
        pushed_v = set()
        for f in bm.faces:
            if f.normal.y >= -0.65:
                continue
            c = f.calc_center_median()
            for dc, dr in dial_recess:
                if (c - dc).length < dr:
                    for v in f.verts:
                        if v.index not in pushed_v:
                            v.co.y += 0.006
                            pushed_v.add(v.index)
                    break

        # Transform for steering wheel -> centered at (0,0,0), shaft aligned along Blender Y
        steer_xf = Matrix.Rotation(STEER_TILT, 4, 'X') @ Matrix.Translation(-STEER_CENTER)

        # Identify ALL steering wheel connected components cleanly using local_y & radial bounds!
        # This captures the ENTIRE wheel rim including the top 12-o'clock arch (z up to 0.928)
        # while strictly excluding stationary stalks & steering column shroud (min_loc_y >= 0.055)!
        cand = {
            f.index for f in bm.faces
            if -0.60 < f.calc_center_median().x < -0.18
            and 0.40 < f.calc_center_median().y < 0.60
            and 0.54 < f.calc_center_median().z < 0.94
        }
        vis = set()
        steer_face_idxs = set()
        steer_badge_idxs = set()
        for f in bm.faces:
            if f.index not in cand or f.index in vis:
                continue
            st = [f]
            vis.add(f.index)
            comp = []
            while st:
                cur = st.pop()
                comp.append(cur)
                for e in cur.edges:
                    for lf in e.link_faces:
                        if lf.index in cand and lf.index not in vis:
                            vis.add(lf.index)
                            st.append(lf)
            pts = [v.co for cf in comp for v in cf.verts]
            lpts = [steer_xf @ p for p in pts]
            min_ly = min(p.y for p in lpts)
            max_ly = max(p.y for p in lpts)
            rmax = max(math.hypot(p.x, p.z) for p in lpts)
            cx_c = 0.5 * (min(p.x for p in lpts) + max(p.x for p in lpts))
            cz_c = 0.5 * (min(p.z for p in lpts) + max(p.z for p in lpts))
            # Steering column & stalks sit at min_loc_y >= 0.055; fixed dash binnacle has max_loc_y > 0.075
            if min_ly >= 0.050 or max_ly > 0.068 or rmax > 0.200:
                continue
            if len(comp) == 32 and abs(cx_c) < 0.015 and abs(cz_c) < 0.015 and rmax < 0.060:
                steer_badge_idxs.update(cf.index for cf in comp)
            else:
                steer_face_idxs.update(cf.index for cf in comp)

        # Center console component classification by cohesive shell (NO checkerboard per-face splits!)
        console_cand = {
            f.index for f in bm.faces
            if abs(f.calc_center_median().x) < 0.125
            and 0.34 < f.calc_center_median().y < 0.745
            and 0.48 < f.calc_center_median().z < 0.80
            and f.index not in steer_face_idxs and f.index not in steer_badge_idxs
        }
        c_vis = set()
        console_comp_mat = {}
        tan_cache = (tan_img.size[0], tan_img.size[1], np.array(tan_img.pixels[:], dtype=np.float32).reshape(tan_img.size[1], tan_img.size[0], 4))
        for f in bm.faces:
            if f.index not in console_cand or f.index in c_vis:
                continue
            st = [f]; c_vis.add(f.index); comp = []
            while st:
                cur = st.pop(); comp.append(cur)
                for e in cur.edges:
                    for lf in e.link_faces:
                        if lf.index in console_cand and lf.index not in c_vis:
                            c_vis.add(lf.index); st.append(lf)
            pts = [v.co for cf in comp for v in cf.verts]
            xs = [p.x for p in pts]; ys = [p.y for p in pts]; zs = [p.z for p in pts]
            xmin, xmax = min(xs), max(xs); ymin, ymax = min(ys), max(ys); zmin, zmax = min(zs), max(zs)
            # Check average material signature
            warm_n = 0
            bright_n = 0
            for cf in comp:
                uvs = [l[uv_l].uv for l in cf.loops] if uv_l else [Vector((0.0, 0.0))]
                u = sum(x.x for x in uvs) / len(uvs)
                v = sum(x.y for x in uvs) / len(uvs)
                r, g, b, _ = sample(tan_cache, u, v)
                if r > g * 1.12 and r > b * 1.25 and r > 0.14:
                    warm_n += 1
                elif min(r, g, b) > 0.36:
                    bright_n += 1
            n_f = len(comp)
            # Warm leather waterfall & side cheeks -> smooth caramel Pelle (0)
            if warm_n > n_f * 0.45:
                role = 0
            # Rotary knob center caps, rear clock/vent dark inner wells, small shifter top inlay -> Satin Dark Nappa (1)
            elif (
                (abs(xmin) < 0.028 and abs(xmax) < 0.028 and n_f == 32 and zmax < 0.705)
                or (abs(xmin) < 0.028 and abs(xmax) < 0.028 and n_f == 22 and zmin > 0.745)
                or (abs(xmin) < 0.015 and abs(xmax) < 0.015 and ymax < 0.47 and zmin > 0.635)
                or (bright_n == 0 and n_f <= 40)
            ):
                role = 1
            # Horizontal button backing wing plates behind middle/lower dials (n=48, 44, 14) -> Satin Carbon (2)
            elif (xmax - xmin) > 0.15 and ymin > 0.53 and ymax < 0.65 and zmin > 0.56 and zmax < 0.705 and n_f <= 60:
                role = 2
            # Machined chrome AC vents, outer rotary barrels, toggles, hazard bezel, PRND shifter base -> Solid Alluminio (3)
            else:
                role = 3
            for cf in comp:
                console_comp_mat[cf.index] = role

        cabin_bins = {0: [], 1: [], 2: [], 3: []}   # 0: Pelle, 1: Nappa, 2: Carbon, 3: Alum
        steer_bins = {0: [], 1: [], 3: []}          # 0: Pelle, 1: Nappa, 3: Alum

        for f in bm.faces:
            c = f.calc_center_median()
            uvs = [l[uv_l].uv for l in f.loops] if uv_l else [Vector((0.0, 0.0))]
            u = sum(x.x for x in uvs) / len(uvs)
            v = sum(x.y for x in uvs) / len(uvs)
            r, g, b, _ = sample(tan_cache, u, v)
            is_warm_leather = (r > g * 1.12 and r > b * 1.25 and r > 0.14)
            is_bright = (not is_warm_leather) and (min(r, g, b) > 0.36)

            if f.index in steer_badge_idxs:
                continue
            if f.index in steer_face_idxs:
                lv = steer_xf @ c
                rad = math.hypot(lv.x, lv.z)
                # Suppress overlapping inner flat center behind our clean sculpted caramel HubPad + EB badge
                if rad < 0.052 and lv.y < 0.012:
                    continue
                # Spokes, paddles & ONLY bright billet lower collar -> Alluminio; entire outer hoop stays pure smooth leather!
                is_paddle = abs(lv.x) > 0.072 and -0.020 < lv.z < 0.045 and lv.y > 0.020
                is_spoke_alloy = rad < 0.140 and (-0.025 < lv.z < 0.040 or (abs(lv.x) < 0.025 and lv.z < -0.055))
                if is_paddle:
                    steer_bins[1].append(f.index)  # Satin carbon/Nappa paddles behind wheel
                elif is_bright or is_spoke_alloy:
                    steer_bins[3].append(f.index)
                else:
                    # Continuous, clean Saddle Caramel Tan leather across entire steering wheel hoop!
                    steer_bins[0].append(f.index)
                continue

            if f.index in console_comp_mat:
                cabin_bins[console_comp_mat[f.index]].append(f.index)
                continue

            # Fixed cabin classification (strict horizontal carpet line z < 0.225, pedals z > 0.225, tiny overhead dome pod only!)
            is_pedal = abs(c.x + 0.33) < 0.115 and c.y > 0.80 and 0.225 < c.z < 0.365 and (r + g + b) > 0.52
            is_floor_carpet = c.z < 0.225 and (c.y < 0.82 or abs(c.x) < 0.18 or c.x > 0.05)
            is_roof_overhead = c.z > 1.045 and abs(c.x) < 0.135 and 0.24 < c.y < 0.42
            is_door_pocket_dark = abs(c.x) > 0.70 and c.z < 0.44 and -0.40 < c.y < 0.40
            # Solid machined aluminum across ALL 5 circular gauge bezel rings (prevents tan/dark notches inside chrome bezels!)
            is_gauge_bezel = (
                (-0.55 < c.x < -0.23 and 0.65 < c.y < 0.78 and 0.70 < c.z < 0.87 and is_bright)
                or any(
                    c.y < gc.y + 0.010 and (c - gc).length < gr
                    for gc, gr in (
                        (Vector((-0.3899, 0.7435, 0.8050)), 0.0608),
                        (Vector((-0.2930, 0.7275, 0.7586)), 0.0422),
                        (Vector((-0.4872, 0.7275, 0.7586)), 0.0422),
                        (Vector((-0.4768, 0.7468, 0.8270)), 0.0208),
                        (Vector((-0.3032, 0.7468, 0.8267)), 0.0208),
                    )
                )
            )
            is_door_hw = abs(c.x) > 0.68 and 0.45 < c.z < 0.86 and (min(r, g, b) > 0.46)

            if is_floor_carpet or is_roof_overhead:
                cabin_bins[1].append(f.index)  # Plush charcoal-espresso carpet & dark overhead dome console
            elif is_pedal or is_gauge_bezel or is_door_hw:
                cabin_bins[3].append(f.index)
            elif is_door_pocket_dark:
                cabin_bins[2].append(f.index)
            elif is_warm_leather or (-0.55 < c.y < 0.78 and c.z < 1.15 and (abs(c.x) > 0.10 or c.z > 0.85)):
                if r < 0.11 and g < 0.11 and b < 0.12:
                    cabin_bins[1].append(f.index)
                else:
                    cabin_bins[0].append(f.index)
            else:
                cabin_bins[0].append(f.index) if c.z > 1.00 else cabin_bins[1].append(f.index)

        # Helper to extract selected face indices into clean Blender mesh object
        def emit_faces(name, target_coll, face_indices, mat, xform=None, keep_uv=True, custom_uv_fn=None):
            if not face_indices:
                return None
            bm_sub = bm.copy()
            keep_set = set(face_indices)
            del_f = [f for f in bm_sub.faces if f.index not in keep_set]
            bmesh.ops.delete(bm_sub, geom=del_f, context='FACES')
            del_v = [v for v in bm_sub.verts if not v.link_faces]
            if del_v:
                bmesh.ops.delete(bm_sub, geom=del_v, context='VERTS')
            if xform is not None:
                bmesh.ops.transform(bm_sub, matrix=xform, verts=bm_sub.verts)
            if custom_uv_fn is not None:
                uvs_l = bm_sub.loops.layers.uv.active or bm_sub.loops.layers.uv.new('UVMap')
                for f in bm_sub.faces:
                    for l in f.loops:
                        l[uvs_l].uv = custom_uv_fn(l.vert.co)
            me_out = bpy.data.meshes.new(name)
            me_out.materials.append(mat)
            bm_sub.to_mesh(me_out)
            bm_sub.free()
            for p in me_out.polygons:
                p.use_smooth = True
                p.material_index = 0
            ob_out = bpy.data.objects.new(name, me_out)
            target_coll.objects.link(ob_out)
            return ob_out

        for idx, nm_tag, mat_obj in [
            (0, 'Veyron_Cabin__Veyron Pelle', mat_pelle),
            (1, 'Veyron_Cabin__Veyron Nappa', mat_nappa),
            (2, 'Veyron_Cabin__Veyron Carbon', mat_carbon),
            (3, 'Veyron_Cabin__Veyron Alluminio', mat_alum),
        ]:
            o = emit_faces(nm_tag, col_cabin, cabin_bins[idx], mat_obj)
            if o:
                if idx == 0 and len(o.data.polygons) > 22000:
                    mod_p = o.modifiers.new('OptimizePelle', 'DECIMATE')
                    mod_p.ratio = 0.72
                    bpy.context.view_layer.objects.active = o
                    bpy.ops.object.modifier_apply(modifier=mod_p.name)
                glb_objs.append(o)

        for idx, nm_tag, mat_obj in [
            (0, 'Veyron_Steer__Veyron Pelle', mat_pelle),
            (1, 'Veyron_Steer__Veyron Nappa', mat_nappa),
            (3, 'Veyron_Steer__Veyron Alluminio', mat_alum),
        ]:
            o = emit_faces(nm_tag, col_steer, steer_bins[idx], mat_obj, xform=steer_xf)
            if o:
                o.location = STEER_CENTER
                o.rotation_euler = (-STEER_TILT, 0.0, 0.0)
                glb_objs.append(o)

        # Clean Saddle Caramel Tan Airbag Center Cap + Brushed Chrome Badge Collar + Zero-Flicker EB Oval Crest
        bm_eb = bmesh.new()
        cx_e, cy_e, cz_e = 0.0, -0.0242, 0.000
        rx_e, rz_e = 0.0335, 0.0200
        v_mid = bm_eb.verts.new(Vector((cx_e, cy_e, cz_e)))
        eb_ring = [bm_eb.verts.new(Vector((cx_e + cos(k * 2.0 * pi / 32) * rx_e, cy_e, cz_e + sin(k * 2.0 * pi / 32) * rz_e))) for k in range(32)]
        for k in range(32):
            bm_eb.faces.new((v_mid, eb_ring[k], eb_ring[(k + 1) % 32]))
        # Flip normals if needed so front-face points strictly -Y (toward driver!)
        for f in bm_eb.faces:
            f.normal_update()
            if f.normal.y > 0:
                f.normal_flip()
        me_eb = bpy.data.meshes.new('Veyron_Steer__Veyron Badge')
        me_eb.materials.append(mat_badge)
        bm_eb.to_mesh(me_eb)
        bm_eb.free()
        uvl_eb = me_eb.uv_layers.new(name='UVMap').data
        for p in me_eb.polygons:
            for li in p.loop_indices:
                co = me_eb.vertices[me_eb.loops[li].vertex_index].co
                du = (co.x - cx_e) / rx_e
                dv = (co.z - cz_e) / rz_e
                uvl_eb[li].uv = (0.825 + du * 0.145, 0.825 + dv * 0.145)
            p.use_smooth = True
        ob_eb = bpy.data.objects.new('Veyron_Steer__Veyron Badge', me_eb)
        ob_eb.location = STEER_CENTER
        ob_eb.rotation_euler = (-STEER_TILT, 0.0, 0.0)
        col_steer.objects.link(ob_eb)
        glb_objs.append(ob_eb)

        # Chrome oval surround collar behind EB crest (y = -0.0205 .. -0.0238, completely prevents Z-fighting!)
        bm_ec = bmesh.new()
        ec_ring_o = [bm_ec.verts.new(Vector((cos(k * 2.0 * pi / 32) * 0.0365, -0.0200, sin(k * 2.0 * pi / 32) * 0.0225))) for k in range(32)]
        ec_ring_i = [bm_ec.verts.new(Vector((cos(k * 2.0 * pi / 32) * 0.0338, -0.0238, sin(k * 2.0 * pi / 32) * 0.0202))) for k in range(32)]
        for k in range(32):
            k2 = (k + 1) % 32
            bm_ec.faces.new((ec_ring_o[k], ec_ring_o[k2], ec_ring_i[k2], ec_ring_i[k]))
        bmesh.ops.triangulate(bm_ec, faces=bm_ec.faces)
        me_ec = bpy.data.meshes.new('Veyron_Steer__Veyron BadgeCollar')
        me_ec.materials.append(mat_alum)
        bm_ec.to_mesh(me_ec)
        bm_ec.free()
        for p in me_ec.polygons:
            p.use_smooth = True
        ob_ec = bpy.data.objects.new('Veyron_Steer__Veyron BadgeCollar', me_ec)
        ob_ec.location = STEER_CENTER
        ob_ec.rotation_euler = (-STEER_TILT, 0.0, 0.0)
        col_steer.objects.link(ob_ec)
        glb_objs.append(ob_ec)

        # Completely flat, flush caramel leather center horn pad at y = -0.0185 (5.7mm behind Badge -> ZERO flicker!)
        bm_pad = bmesh.new()
        v_pc = bm_pad.verts.new(Vector((0.0, -0.0185, 0.0)))
        pad_ring = [bm_pad.verts.new(Vector((cos(k * 2.0 * pi / 36) * 0.056, -0.0180, sin(k * 2.0 * pi / 36) * 0.054))) for k in range(36)]
        for k in range(36):
            bm_pad.faces.new((v_pc, pad_ring[k], pad_ring[(k + 1) % 36]))
        for f in bm_pad.faces:
            f.normal_update()
            if f.normal.y > 0:
                f.normal_flip()
        me_pad = bpy.data.meshes.new('Veyron_Steer__Veyron HubPad')
        me_pad.materials.append(mat_pelle)
        bm_pad.to_mesh(me_pad)
        bm_pad.free()
        uvl_pd = me_pad.uv_layers.new(name='UVMap').data
        for p in me_pad.polygons:
            for li in p.loop_indices:
                uvl_pd[li].uv = (0.35, 0.35)
            p.use_smooth = True
        ob_pad = bpy.data.objects.new('Veyron_Steer__Veyron HubPad', me_pad)
        ob_pad.location = STEER_CENTER
        ob_pad.rotation_euler = (-STEER_TILT, 0.0, 0.0)
        col_steer.objects.link(ob_pad)
        glb_objs.append(ob_pad)

        # Two iconic Chiron-style circular cobalt-blue Satellite Pushbuttons with chrome bezels at 5 & 7 o'clock on hub skirt
        bm_bt = bmesh.new()
        bm_br = bmesh.new()
        for sx in (-1, 1):
            bx, by, bz = sx * 0.054, -0.014, -0.044
            # Cobalt button face (cylindrical cap)
            add_tube(bm_bt, [Vector((bx, by + 0.005, bz)), Vector((bx, by - 0.004, bz))], 0.0095, 0, res=20)
            # Brushed aluminum circular bezel collar
            add_tube(bm_br, [Vector((bx, by + 0.006, bz)), Vector((bx, by - 0.002, bz))], 0.0128, 0, res=20)
        for bm_o, nm_o, mat_o in [
            (bm_bt, 'Veyron_Steer__Veyron ButtonBlue', mat_blue_btn),
            (bm_br, 'Veyron_Steer__Veyron ButtonRing', mat_alum),
        ]:
            bmesh.ops.triangulate(bm_o, faces=bm_o.faces)
            me_o = bpy.data.meshes.new(nm_o)
            me_o.materials.append(mat_o)
            bm_o.to_mesh(me_o)
            bm_o.free()
            for p in me_o.polygons:
                p.use_smooth = True
            ob_o = bpy.data.objects.new(nm_o, me_o)
            ob_o.location = STEER_CENTER
            ob_o.rotation_euler = (-STEER_TILT, 0.0, 0.0)
            col_steer.objects.link(ob_o)
            glb_objs.append(ob_o)

        bm.free()
    else:
        intr_bvh = None

    # Include Carbon1 trim, Seatbelts, and ONLY subtle cabin emblems into Atelier Interior (NOT steering hub or front exterior badge!)
    for src_extra, nm_ex, mat_ex in [
        (carbon1_copy, 'Veyron_Cabin__Veyron Carbon.001', mat_carbon),
        (sbelt_copy, 'Veyron_Cabin__Veyron Nappa.001', mat_nappa),
        (plate_mfg_copy, 'Veyron_Cabin__Veyron BadgeMfg', mat_chrome),
    ]:
        if src_extra and len(src_extra.polygons):
            m_ex = src_extra.copy()
            m_ex.materials.clear()
            m_ex.materials.append(mat_ex)
            for p in m_ex.polygons:
                p.material_index = 0
                p.use_smooth = True
            o_ex = bpy.data.objects.new(nm_ex, m_ex)
            col_cabin.objects.link(o_ex)
            glb_objs.append(o_ex)

    # =========================================================================
    # PART D: Live Illuminated Telemetry Dials + C-Bar Ambient Arch + Mirrors
    # =========================================================================
    # 1. Six Live Instrument Dials mapped to 1024x512 CanvasTexture UV Atlas:
    #    Atlas layout (GLB flips V -> v_canvas = 1 - v_bl):
    #    In Canvas (flipY=false):
    #    Top row (v_bl = [0.50, 1.00] -> canvas top y=[0..256]):
    #      - Power 0..1200 PS : u=[0.00, 0.33], v_bl=[0.50, 1.00]
    #      - Main RPM 0..8000 : u=[0.33, 0.67], v_bl=[0.50, 1.00]
    #      - Speed 0..420     : u=[0.67, 1.00], v_bl=[0.50, 1.00]
    #    Bottom row (v_bl = [0.00, 0.50] -> canvas bottom y=[256..512]):
    #      - Oil Temp (30-150): u=[0.00, 0.25], v_bl=[0.00, 0.50]
    #      - Fuel (0-100%)    : u=[0.25, 0.50], v_bl=[0.00, 0.50]
    #      - Center Clock     : u=[0.50, 0.75], v_bl=[0.00, 0.50]
    #      - Center StatusBar : u=[0.75, 1.00], v_bl=[0.00, 0.50]
    bm_tel = bmesh.new()
    tel_uvs = {}
    dial_specs = [
        # Full-bleed radius tucked flush into genuine FBX machined silver bezel inner walls -> ZERO black gap!
        (Vector((-0.3899, 0.7435, 0.8050)), Vector((0.0000, -0.9604, 0.2788)), 0.0532, (0.34, 0.51, 0.66, 0.99)),  # Big RPM center
        (Vector((-0.2930, 0.7275, 0.7586)), Vector((-0.0709, -0.9591, 0.2740)), 0.0358, (0.68, 0.51, 0.99, 0.99)), # Speed R
        (Vector((-0.4872, 0.7275, 0.7586)), Vector((0.0665, -0.9593, 0.2743)), 0.0358, (0.01, 0.51, 0.32, 0.99)),  # Power L
        (Vector((-0.4768, 0.7468, 0.8270)), Vector((0.0450, -0.9600, 0.2760)), 0.0170, (0.01, 0.01, 0.24, 0.49)),  # Aux Oil
        (Vector((-0.3032, 0.7468, 0.8267)), Vector((-0.0450, -0.9600, 0.2760)), 0.0170, (0.26, 0.01, 0.49, 0.49)), # Aux Fuel
        (Vector((0.0000,  0.7016, 0.7669)), Vector((0.0000, -0.7071, 0.7071)), 0.0246, (0.51, 0.01, 0.74, 0.49)),  # Center Console Clock (exact plane & center!)
    ]
    for ctr, nrm, rad, uvb in dial_specs:
        push = 0.0024 if abs(ctr.x) < 0.02 else 0.0018
        build_detail_disc(bm_tel, tel_uvs, ctr + nrm.normalized() * push, nrm, rad, uvb, segments=48)

    me_tel = bpy.data.meshes.new('Veyron_Telemetry__Veyron Telemetry')
    me_tel.materials.append(mat_telem)
    bm_tel.to_mesh(me_tel)
    uvl_t = me_tel.uv_layers.new(name='UVMap').data
    v_to_uv = {v.index: uv for v, uv in tel_uvs.items() if v.is_valid}
    for p in me_tel.polygons:
        for li in p.loop_indices:
            uvl_t[li].uv = v_to_uv.get(me_tel.loops[li].vertex_index, (0.5, 0.5))
        p.use_smooth = True
    bm_tel.free()
    ob_tel = bpy.data.objects.new('Veyron_Telemetry__Veyron Telemetry', me_tel)
    col_gauges.objects.link(ob_tel)
    glb_objs.append(ob_tel)

    # 2. Clean 3-Zone Bugatti Ambient Light Guides (ZERO floating sunroof/windshield bars & ZERO console overlap!)
    # Every point is snapped strictly via intr_bvh.find_nearest onto solid interior surfaces!
    def snap_pt(pt, push=0.0020):
        if intr_bvh is None:
            return pt
        hit, nrm, _, _ = intr_bvh.find_nearest(pt)
        if hit is not None and nrm is not None:
            return hit + nrm.normalized() * push
        return pt

    bm_cb = bmesh.new()
    for sx in (-1, 1):
        # A) Center tunnel flanking spine guides (strictly along lower tunnel flank, clear of stereo/clock!)
        add_tube(bm_cb, [snap_pt(p, 0.0020) for p in [
            Vector((sx * 0.112, 0.480, 0.460)),
            Vector((sx * 0.112, 0.250, 0.432)),
            Vector((sx * 0.106, 0.000, 0.445)),
            Vector((sx * 0.095, -0.260, 0.495)),
        ]], 0.0028, 0, res=6)
        # B) Door armrest upper accent light strips
        add_tube(bm_cb, [snap_pt(p, 0.0020) for p in [
            Vector((sx * 0.755, 0.460, 0.595)),
            Vector((sx * 0.785, 0.180, 0.558)),
            Vector((sx * 0.790, -0.150, 0.578)),
            Vector((sx * 0.765, -0.360, 0.640)),
        ]], 0.0028, 0, res=6)
        # C) Rear B-pillar shoulder C-Arch (strictly tucked back y <= -0.18 behind sunvisor & glass sunroof!)
        add_tube(bm_cb, [snap_pt(p, 0.0018) for p in [
            Vector((sx * 0.585, -0.180, 1.062)),
            Vector((sx * 0.575, -0.340, 1.040)),
            Vector((sx * 0.558, -0.455, 0.990)),
            Vector((sx * 0.545, -0.475, 0.840)),
            Vector((sx * 0.510, -0.470, 0.620)),
        ]], 0.0024, 0, res=6)

    bmesh.ops.triangulate(bm_cb, faces=bm_cb.faces)
    me_cb = bpy.data.meshes.new('Veyron_CBar__Veyron ShiftCBar')
    me_cb.materials.append(mat_cbar)
    bm_cb.to_mesh(me_cb)
    bm_cb.free()
    for p in me_cb.polygons:
        p.use_smooth = True
    ob_cb = bpy.data.objects.new('Veyron_CBar__Veyron ShiftCBar', me_cb)
    col_gauges.objects.link(ob_cb)
    glb_objs.append(ob_cb)

    # 3. Clean Bugatti Center Mirror + Obsidian Frame (positioned clearly below overhead switch pod)
    bm_cm = bmesh.new()
    angles_cm = [2.0 * pi * k / 48 for k in range(48)]
    cm_ctr = Vector((0.0, 0.432, 1.025))
    cm_ring_pts = [Vector((0.091 * cos(a), 0.435 + 0.004 * sin(a), 1.025 + 0.026 * sin(a))) for a in angles_cm]
    v_mc = bm_cm.verts.new(cm_ctr)
    cm_ring_v = [bm_cm.verts.new(p) for p in cm_ring_pts]
    for k in range(48):
        bm_cm.faces.new((v_mc, cm_ring_v[k], cm_ring_v[(k + 1) % 48]))
    me_cm = bpy.data.meshes.new('Veyron_CenterMirror__Atelier Specchio')
    me_cm.materials.append(mat_specchio)
    bm_cm.to_mesh(me_cm)
    uv_lcm = me_cm.uv_layers.new(name='UVMap').data
    for p in me_cm.polygons:
        for li in p.loop_indices:
            co = me_cm.vertices[me_cm.loops[li].vertex_index].co - cm_ctr
            uv_lcm[li].uv = (clamp(0.5 + co.x / 0.182), clamp(0.5 + (co.z - 0.0) / 0.052))
        p.use_smooth = True
    bm_cm.free()
    ob_cm = bpy.data.objects.new('Veyron_CenterMirror__Atelier Specchio', me_cm)
    col_gauges.objects.link(ob_cm)
    glb_objs.append(ob_cm)

    # Mirror Obsidian Rim + Clean Gauge Bezel Rings + Double Stitch Seams
    bm_mr = bmesh.new()
    add_tube(bm_mr, cm_ring_pts + [cm_ring_pts[0]], 0.0026, 0, res=8)
    bmesh.ops.triangulate(bm_mr, faces=bm_mr.faces)
    me_mr = bpy.data.meshes.new('Veyron_Cabin__MirrorRim')
    me_mr.materials.append(mat_nappa)
    bm_mr.to_mesh(me_mr)
    bm_mr.free()
    for p in me_mr.polygons:
        p.use_smooth = True
    ob_mr = bpy.data.objects.new('Veyron_Cabin__MirrorRim', me_mr)
    col_cabin.objects.link(ob_mr)
    glb_objs.append(ob_mr)

    # Sleek center rotary knob inlays + flush Hazard push-button pad + illuminated Hazard triangle
    bm_kn = bmesh.new()
    # Exact FBX coordinates & normals for upper Audio rotary knob, lower Climate rotary knob, and Hazard pad:
    for kctr, knrm, krad, kbump in [
        (Vector((0.0, 0.6140, 0.6765)), Vector((0.0, -0.80, 0.60)).normalized(), 0.0220, 0.0014),
        (Vector((0.0, 0.5520, 0.5980)), Vector((0.0, -0.76, 0.65)).normalized(), 0.0220, 0.0014),
        (Vector((0.0, 0.6596, 0.7208)), Vector((0.0, -0.77, 0.64)).normalized(), 0.0150, 0.0012),
    ]:
        kv0 = bm_kn.verts.new(kctr + knrm * kbump)
        u_ax = Vector((1.0, 0.0, 0.0))
        v_ax = knrm.cross(u_ax).normalized()
        kring = [bm_kn.verts.new(kctr + knrm * kbump + (u_ax * cos(2 * pi * i / 32) + v_ax * sin(2 * pi * i / 32)) * krad) for i in range(32)]
        for i in range(32):
            bm_kn.faces.new((kv0, kring[i], kring[(i + 1) % 32]))
    bmesh.ops.triangulate(bm_kn, faces=bm_kn.faces)
    me_kn = bpy.data.meshes.new('Veyron_Cabin__ConsoleCaps')
    me_kn.materials.append(mat_nappa)
    for f in bm_kn.faces:
        f.normal_update()
        if f.normal.y > 0:
            f.normal_flip()
    bm_kn.to_mesh(me_kn)
    bm_kn.free()
    for p in me_kn.polygons:
        p.use_smooth = True
    ob_kn = bpy.data.objects.new('Veyron_Cabin__ConsoleCaps', me_kn)
    col_cabin.objects.link(ob_kn)
    glb_objs.append(ob_kn)

    # Ruby Hazard Warning Triangle centered cleanly over ConsoleCaps Hazard pad
    mat_haz = make_cabin_mat('Veyron HazardRed', (0.85, 0.06, 0.04), 0.0, 0.22, emissive=(0.95, 0.08, 0.04), em_str=0.8)
    bm_hz = bmesh.new()
    hctr = Vector((0.0, 0.6596, 0.7208))
    hnrm = Vector((0.0, -0.77, 0.64)).normalized()
    h_u = Vector((1.0, 0.0, 0.0))
    h_v = hnrm.cross(h_u).normalized()
    hv = [
        bm_hz.verts.new(hctr + hnrm * 0.0022 + h_v * 0.0068),
        bm_hz.verts.new(hctr + hnrm * 0.0022 - h_u * 0.0062 - h_v * 0.0045),
        bm_hz.verts.new(hctr + hnrm * 0.0022 + h_u * 0.0062 - h_v * 0.0045),
    ]
    f_hz = bm_hz.faces.new(hv)
    f_hz.normal_update()
    if f_hz.normal.y > 0:
        f_hz.normal_flip()
    me_hz = bpy.data.meshes.new('Veyron_Cabin__HazardRed')
    me_hz.materials.append(mat_haz)
    bm_hz.to_mesh(me_hz)
    bm_hz.free()
    ob_hz = bpy.data.objects.new('Veyron_Cabin__HazardRed', me_hz)
    col_cabin.objects.link(ob_hz)
    glb_objs.append(ob_hz)

    if intr_bvh is not None:
        bm_sm = bmesh.new()
        for off in (0.0, 0.005):
            line = []
            for i in range(72):
                x = 0.135 + i * 0.0067
                hit, _, _, _ = intr_bvh.ray_cast(Vector((x, 0.75 + 0.02 * (x - 0.34) ** 2 + off, 0.901)), Vector((0, 0, -1)))
                if hit and hit.z > 0.70:
                    line.append(hit + Vector((0.0, -0.0005, 0.0009)))
            if len(line) > 2:
                add_tube(bm_sm, line, 0.00075, 0, res=5)
        for side in (-1, 1):
            for sz in (0.782, 0.786):
                line = []
                for i in range(64):
                    y = -0.29 + 0.0105 * i
                    hit, _, _, _ = intr_bvh.ray_cast(Vector((side * 0.62, y, sz)), Vector((side, 0, 0)))
                    if hit and 0.65 < abs(hit.x) < 0.76:
                        line.append(hit + Vector((-side * 0.0014, 0.0, 0.0)))
                if len(line) > 3:
                    add_tube(bm_sm, line, 0.00078, 0, res=5)
        if len(bm_sm.verts):
            bmesh.ops.triangulate(bm_sm, faces=bm_sm.faces)
            me_sm = bpy.data.meshes.new('Veyron_Cabin__Seams')
            me_sm.materials.append(mat_pelle)
            bm_sm.to_mesh(me_sm)
            for p in me_sm.polygons:
                p.use_smooth = True
            ob_sm = bpy.data.objects.new('Veyron_Cabin__Seams', me_sm)
            col_cabin.objects.link(ob_sm)
            glb_objs.append(ob_sm)
        bm_sm.free()

    # 4. Live Wing Mirror Lenses (`Veyron_Wing__Atelier Specchio`, orthonormal tangent UVs)
    if wing_raw:
        bm_w = bmesh.new()
        w_uv_list = []
        for side, plist in wing_raw.items():
            pts_w = [v for verts, _ in plist for v in verts]
            mn = Vector((min(p.x for p in pts_w), min(p.y for p in pts_w), min(p.z for p in pts_w)))
            mx = Vector((max(p.x for p in pts_w), max(p.y for p in pts_w), max(p.z for p in pts_w)))
            c_w = (mn + mx) * 0.5
            avg_n = (sum((n for _, n in plist), Vector())).normalized()
            up_v = Vector((0.0, 0.0, 1.0))
            to_right = up_v.cross(-avg_n).normalized()
            if to_right.x < 0:
                to_right = -to_right
            up_v = (-avg_n).cross(to_right).normalized()
            if up_v.z < 0:
                up_v = -up_v
            us = [(v - c_w).dot(to_right) for verts, _ in plist for v in verts]
            vs = [(v - c_w).dot(up_v) for verts, _ in plist for v in verts]
            u_min, u_span = min(us), max(1e-4, max(us) - min(us))
            v_min, v_span = min(vs), max(1e-4, max(vs) - min(vs))
            shift = avg_n * 0.0024  # proud toward driver (-Y)
            for verts, _ in plist:
                fvs = [bm_w.verts.new(v + shift) for v in verts]
                f = bm_w.faces.new(fvs)
                f.smooth = True
                w_uv_list.append([(clamp(((v - c_w).dot(to_right) - u_min) / u_span),
                                  clamp(((v - c_w).dot(up_v) - v_min) / v_span)) for v in verts])
        bmesh.ops.triangulate(bm_w, faces=bm_w.faces)
        me_w = bpy.data.meshes.new('Veyron_Wing__Atelier Specchio')
        me_w.materials.append(mat_specchio)
        bm_w.to_mesh(me_w)
        uv_lw = me_w.uv_layers.new(name='UVMap').data
        # Orthonormal UV projection per vertex from local X/Z normalized per left/right mirror box
        pts_all = [v.co for v in me_w.vertices]
        for side_s in (-1.0, 1.0):
            spts = [p for p in pts_all if p.x * side_s > 0]
            if not spts:
                continue
            xmin, xmax = min(p.x for p in spts), max(p.x for p in spts)
            zmin, zmax = min(p.z for p in spts), max(p.z for p in spts)
            for f in me_w.polygons:
                if f.center.x * side_s <= 0:
                    continue
                for li in f.loop_indices:
                    co = me_w.vertices[me_w.loops[li].vertex_index].co
                    uv_lw[li].uv = (clamp((co.x - xmin) / max(1e-4, xmax - xmin)),
                                    clamp((co.z - zmin) / max(1e-4, zmax - zmin)))
        bm_w.free()
        ob_wg = bpy.data.objects.new('Veyron_Wing__Atelier Specchio', me_w)
        col_gauges.objects.link(ob_wg)
        glb_objs.append(ob_wg)

    # 5. Blender Driver Reference Character (only for Blender inspection, not GLB/CAR)
    build_driver_preview(col_driver)

    # Configure Workbench shading for Blender viewport
    for area in (bpy.context.screen.areas if bpy.context.screen else []):
        if area.type != 'VIEW_3D':
            continue
        sp = area.spaces.active
        sp.clip_start = 0.012
        sp.clip_end = 160.0
        sp.shading.type = 'SOLID'
        sp.shading.color_type = 'MATERIAL'
        sp.shading.show_cavity = True
        sp.shading.cavity_type = 'SCREEN'
    scene.render.engine = 'BLENDER_WORKBENCH'
    scene.display.shading.color_type = 'MATERIAL'
    scene.display.shading.show_cavity = True
    scene.display.shading.cavity_type = 'SCREEN'

    # Save Veyron-Studio.blend
    BLEND_PATH.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(BLEND_PATH), compress=True)
    print(f"Saved {BLEND_PATH}", flush=True)

    # Export public/models/veyron-studio.glb (hero cockpit + steer + badges + dials + C-bar + mirrors)
    for o in bpy.data.objects:
        o.select_set(False)
    for o in glb_objs:
        if o and o.name in bpy.data.objects:
            o.select_set(True)
    if glb_objs:
        bpy.context.view_layer.objects.active = glb_objs[0]
        bpy.ops.export_scene.gltf(
            filepath=str(OUT_GLB),
            export_format='GLB',
            use_selection=True,
            export_yup=True,
            export_materials='EXPORT',
            export_normals=True,
            export_texcoords=True,
            export_image_format='AUTO',
        )
        print(f"Wrote {OUT_GLB} ({OUT_GLB.stat().st_size:,} bytes) with {len(glb_objs)} meshes", flush=True)

    # Export STR1 public/models/veyron-studio.car
    hdr = struct.pack('<4s6f', b'STR1', OFFSET, REAR_RADIUS, FRONT_RADIUS, -REAR_AXLE, -FRONT_AXLE, -TAIL_POS)
    full_data = hdr + pack_collection(body_objs, str1_mats, 'Veyron Body', low=False) + pack_collection(wheel_objs, str1_mats, 'Veyron Wheel', low=False)
    OUT_CAR.parent.mkdir(parents=True, exist_ok=True)
    OUT_CAR.write_bytes(full_data)
    print(f"Wrote {OUT_CAR} ({len(full_data):,} bytes)", flush=True)

    # Export LITE LOD copy (public/models/veyron-lite.car)
    lite_body = []
    for o in (ob_paint, ob_ws, ob_ml, ob_rg, ob_mr, ob_gl, ob_plate, ob_gr, ob_lbody, ob_lcov):
        if o is None:
            continue
        cp = o.copy()
        cp.data = o.data.copy()
        scene.collection.objects.link(cp)
        if len(cp.data.polygons) > 1400:
            mod = cp.modifiers.new('Decimate', 'DECIMATE')
            mod.ratio = 0.25
            bpy.context.view_layer.objects.active = cp
            bpy.ops.object.modifier_apply(modifier=mod.name)
        lite_body.append(cp)
    lite_wheel = []
    if ob_wheel:
        cw = ob_wheel.copy()
        cw.data = ob_wheel.data.copy()
        scene.collection.objects.link(cw)
        if len(cw.data.polygons) > 800:
            mod = cw.modifiers.new('Decimate', 'DECIMATE')
            mod.ratio = 0.20
            bpy.context.view_layer.objects.active = cw
            bpy.ops.object.modifier_apply(modifier=mod.name)
        lite_wheel.append(cw)
    lite_data = hdr + pack_collection(lite_body, str1_mats, 'Veyron Lite Body', low=True) + pack_collection(lite_wheel, str1_mats, 'Veyron Lite Wheel', low=True)
    OUT_LITE.write_bytes(lite_data)
    print(f"Wrote {OUT_LITE} ({len(lite_data):,} bytes)", flush=True)


if __name__ == '__main__':
    main()
