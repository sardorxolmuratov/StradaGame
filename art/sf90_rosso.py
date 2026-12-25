"""Build & export unified Ferrari SF90 studio assets on SF90-Studio.blend.

Uses 100% genuine high-poly Ferrari SF90 factory interior geometry from
`SF90-Studio.blend` + `sf90.glb` (including L/R sculpted doors, dash, console,
seats, A-pillars), remapped cleanly to match the Rosso leather / Carbon interior
reference (`media_1798174318943_9bca8ca0.jpg`) 1:1 with zero procedural flat
cardboard sheets, dedicated proud `SF90_CenterMirror`, distortion-free `SF90_Wing`
mirrors, BVH-flush firewall footrest, spinning wheel caps, and body badges.
"""
import bpy, math, struct, contextlib, io
from pathlib import Path
from collections import defaultdict
from math import sin, cos, pi, hypot
from mathutils import Vector, Matrix
from mathutils.bvhtree import BVHTree

ROOT = Path(__file__).resolve().parents[1]
models = ROOT / 'public' / 'models'
scene = bpy.data.scenes['SF90 • Studio']
bpy.context.window.scene = scene

cab = next(c for c in scene.collection.children if c.name.startswith('Atelier'))
body_col = next(c for c in scene.collection.children if c.name.startswith('Ferrari SF90'))
aero_col = next(c for c in scene.collection.children if c.name.startswith('Competizione'))
wheel_col = next(c for c in scene.collection.children if c.name.startswith('Forgia'))
parts = sorted(body_col.all_objects, key=lambda o: o.name)

# Cleanly re-import source glb into temporary scene for crisp EXT1 decals & genuine L/R factory doors
old_lab = bpy.data.scenes.get('SF90 | Source study')
if old_lab:
    bpy.data.scenes.remove(old_lab)
lab = bpy.data.scenes.new('SF90 | Source study')
bpy.context.window.scene = lab
with contextlib.redirect_stdout(io.StringIO()):
    bpy.ops.import_scene.gltf(filepath=str(models / 'sf90.glb'))
bpy.context.view_layer.update()
bpy.context.window.scene = scene

to_strada = Matrix.Diagonal((-100., -100., 100., 1.))

column = Matrix.Translation((-.3464, .3289, .7325)) @ Matrix.Rotation(-.3057, 4, 'X')
axle = column @ Matrix.Translation((0., 0., -.015))
inv_col = column.inverted()
inv_ax = axle.inverted()

# Remove any prior generated collections cleanly (idempotent runs)
prior = next((c for c in scene.collection.children if c.name == 'Rosso | SF90'), None)
if prior:
    for obj in list(prior.objects):
        bpy.data.objects.remove(obj, do_unlink=True)
    bpy.data.collections.remove(prior)
for obj in list(scene.objects):
    if obj.name.startswith(('SF90_Cabin__', 'SF90_Steer__', 'SF90_Badge__', 'SF90_RearGlass__', 'SF90_Wing__', 'SF90_CenterMirror__', 'SF90_WheelCap__')):
        if obj.users_collection[0] == scene.collection:
            bpy.data.objects.remove(obj, do_unlink=True)

collection = bpy.data.collections.new('Rosso | SF90')
scene.collection.children.link(collection)
cab.hide_viewport = True
cab.hide_render = True
for c in scene.collection.children:
    if c.name.startswith('Scale •'):
        c.hide_viewport = c.hide_render = True


def mat(label, rgb, rough=.4, metal=0.):
    m = bpy.data.materials.get('Atelier ' + label) or bpy.data.materials.new('Atelier ' + label)
    bsdf = next(n for n in m.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
    bsdf.inputs['Base Color'].default_value = m.diffuse_color = (*rgb, 1)
    bsdf.inputs['Roughness'].default_value = rough
    bsdf.inputs['Metallic'].default_value = metal
    return m


# Realistic supple Ferrari Rosso leather & dark gunmetal titanium trims
leather = mat('Pelle', (.56, .042, .035), .52, 0.0)
thread = mat('Sella', (.86, .56, .26), .45, 0.0)
nero = mat('Nappa', (.024, .026, .030), .52, 0.0)
nickel = mat('Alluminio', (.22, .23, .25), .24, .85)
mirror = mat('Specchio', (.44, .48, .53), .04, 1.0)
glass = mat('Cristallo', (.037, .061, .085), .07, .25)
led = mat('Giallo', (.85, .49, .012), .25, 0.0)

carbon_mat = next((o.active_material for o in cab.objects if o.type == 'MESH' and o.active_material and 'Carbon1' in o.active_material.name), nero)
int1_mat = next((o.active_material for o in cab.objects if o.type == 'MESH' and o.active_material and 'Details_INT1' in o.active_material.name), nero)

groups = defaultdict(lambda: [[], [], [], []])


def face(role, m, ps, uv=None, ns=None):
    vs, fs, coords, norms = groups[(role, m)]
    fs.append(tuple(range(len(vs), len(vs) + len(ps))))
    vs.extend(ps)
    coords.extend(uv or [(0.0, 0.0)] * len(ps))
    norms.extend(ns or [(0.0, 0.0, 0.0)] * len(ps))


def make(role, m, vs, fs, uv=None, norms=None):
    key = 'SF90_' + role + '__' + m.name
    me = bpy.data.meshes.new(key)
    me.from_pydata(vs, [], fs)
    me.materials.append(m)
    me.update()
    for f in me.polygons:
        f.use_smooth = True
    if uv:
        layer = me.uv_layers.new(name='UVMap')
        for l in me.loops:
            layer.data[l.index].uv = uv[l.index]
    if norms and any(v[0] != 0 or v[1] != 0 or v[2] != 0 for v in norms):
        me.normals_split_custom_set(norms)
    ob = bpy.data.objects.new(key, me)
    collection.objects.link(ob)
    if role == 'Steer':
        ob.matrix_world = axle
    return ob


def loft(role, m, sections, wrap=True):
    vs = [Vector(v) for ring in sections for v in ring]
    n = len(sections[0])
    for row_idx in range(len(sections) - 1):
        for j in range(n if wrap else n - 1):
            a = row_idx * n + j
            b = row_idx * n + (j + 1) % n
            pts = [vs[a], vs[b], vs[b + n], vs[a + n]]
            e1 = pts[1] - pts[0]
            e2 = pts[3] - pts[0]
            fn = e1.cross(e2)
            if fn.length > 1e-10:
                fn.normalize()
            face(role, m, pts, None, [fn] * 4)


def circ(n=48):
    return [2 * pi * i / n for i in range(n)]


def tube(role, m, path, r, sides=6):
    pts = list(map(Vector, path))
    rings = []
    ref = Vector((0, 1, 0))
    for i, p in enumerate(pts):
        tangent = (pts[min(i + 1, len(pts) - 1)] - pts[max(0, i - 1)]).normalized()
        if tangent.length < 1e-6:
            tangent = Vector((1, 0, 0))
        if abs(tangent.dot(ref)) > .96:
            ref = Vector((0, 0, 1))
        a = tangent.cross(ref).normalized()
        ref = a.cross(tangent).normalized()
        rings.append([p + r * (a * cos(t) + ref * sin(t)) for t in circ(sides)])
    loft(role, m, rings, True)


# 1. Process original cab objects (preserving full dash, seats, A-pillars, steering wheel)
#    Skip broken Atelier ANC_Door scraps because we import the complete genuine L/R factory doors from sf90.glb below!
seen_telemetry = False
seen_accents = set()
mirror_faces = []

for ob in sorted(cab.objects, key=lambda o: o.name):
    if ob.type != 'MESH' or not ob.active_material:
        continue
    if any(t in ob.name for t in ('Stitch', 'Shift', 'ANC_Door')):
        continue
    if 'Telemetry' in ob.name:
        if seen_telemetry:
            continue
        seen_telemetry = True
    if any(t in ob.name for t in ('Bezel', 'Brow', 'LowerRail')):
        akey = (ob.name.split('.')[0], ob.active_material.name.split('.')[0])
        if akey in seen_accents:
            continue
        seen_accents.add(akey)

    me = ob.data
    matrix = ob.matrix_world
    in_col_space = ('Steer__' in ob.name) and matrix.translation.length < .05
    world_xf = (column @ matrix) if in_col_space else matrix
    src = ob.active_material
    for f in me.polygons:
        p = world_xf @ f.center
        q_col = inv_col @ p
        q_ax = inv_ax @ p
        x, y, z = abs(p.x), p.y, p.z

        is_steer = ('Steer__' in ob.name) or (
            abs(q_col.x) < .183 and -.095 < q_col.y < .048 and -.182 < q_col.z < .185
        )
        if 'Body_38' in ob.name and abs(q_col.x) < .042 and -.06 < q_col.z < .01:
            is_steer = True

        # Extract center rearview mirror front glass polygons into dedicated `SF90_CenterMirror`
        if not is_steer and 'MAT1' in src.name and x < .132 and .2475 < y < .2515 and 1.005 < z < 1.072:
            mirror_faces.append([world_xf @ me.vertices[i].co for i in f.vertices])
            continue

        role = 'Steer' if is_steer else 'Cabin'
        m = src

        if is_steer:
            if 'MAT1' in src.name:
                if abs(q_ax.x) > .132 and q_ax.y < .010 and -.145 < q_ax.z < .135:
                    m = leather
                else:
                    m = nero
        elif 'MAT1' in src.name:
            # Seamless full Rosso zones matching Ferrari SF90 photo (zero jagged mid-triangle splits):
            ridge = .468 + max(0., y + .45) * .075 if y < 0. else min(.568, .502 + y * .24)
            pillar = x > ridge and .76 < z < 1.099 and y > -.50
            col_shroud = abs(p.x + .3464) < .086 and .36 < y < .57 and .62 < z < .815
            fascia = (.34 < y < .94 and .28 < z < .87 and not col_shroud) or (x > .48 and .34 < y < .80 and .54 < z < .86)
            tunnel = .092 < x < .27 and -.58 < y < .56 and .18 < z < .64
            seat = y < .265 and x > .125 and (z < .96 or (y < -.36 and .22 < x < .443 and z < 1.093))
            footwell = x > .115 and -.45 < y < .98 and z < .38
            ceiling_trim = z >= 1.102 or (x <= ridge and z >= .96 and not seat)
            if (pillar or fascia or tunnel or seat or footwell) and not ceiling_trim:
                m = leather
            elif col_shroud or ceiling_trim or (x <= .095 and -.45 < y < .55 and z < .60):
                m = nero

        transform = (inv_ax @ world_xf) if is_steer else world_xf
        vs = [(transform @ me.vertices[i].co).copy() for i in f.vertices]

        if is_steer:
            for v in vs:
                r_ax = hypot(v.x, v.z)
                if v.y < -.012 and r_ax < .082:
                    t = max(0.0, min(1.0, (.082 - r_ax) / .034))
                    v.z += .011 * t

        uv = [me.uv_layers.active.data[i].uv.copy() for i in f.loop_indices] if me.uv_layers.active else None
        nm = transform.to_3x3()
        face(role, m, vs, uv, [(nm @ me.corner_normals[i].vector).normalized() for i in f.loop_indices])

# 1b. Import GENUINE factory-sculpted L & R inner SF90 door panels from source `sf90.glb`!
#     Matches `media_1798174318943_9bca8ca0.jpg` 1:1 cleanly without any flat cardboard sheets:
#     - Leather (`Pelle`): Main upper/mid/lower door card (`L_38/42`, `R_36/40`) & armrest (`L_39/40`, `R_37/38`)
#     - Gloss Carbon (`Carbon1`): Concave upper boomerang insert (`L_43`, `R_41`)
#     - Gunmetal (`Alluminio`): Contoured diagonal pull handle (`ANC_Door_*_MAT1` in handle zone + `L_46/44` / `R_43/44` inner metallic)
#     - Dark trim (`Nappa`): Lower pocket grille/sill bezel (`L_35/37/41`, `R_33/35/39`, outer weatherstrip `|x|>.78`)
DOOR_LEATHER_KEYS = (
    'ANC_Door_L_38_', 'ANC_Door_L_39_', 'ANC_Door_L_40_', 'ANC_Door_L_42_',
    'ANC_Door_R_36_', 'ANC_Door_R_37_', 'ANC_Door_R_38_', 'ANC_Door_R_40_',
)
DOOR_BOOMERANG_KEYS = ('ANC_Door_L_43_', 'ANC_Door_R_41_')
DOOR_CARBON_TRIM_KEYS = ('ANC_Door_L_35_', 'ANC_Door_L_37_', 'ANC_Door_L_41_', 'ANC_Door_R_33_', 'ANC_Door_R_35_', 'ANC_Door_R_39_')

for ob in sorted(lab.objects, key=lambda o: o.name):
    if ob.type != 'MESH' or 'ANC_Door' not in ob.name or not ob.active_material:
        continue
    src_m = ob.active_material
    if 'Carpaint' in src_m.name or 'glass' in ob.name.lower():
        continue
    me = ob.data
    mw = to_strada @ ob.matrix_world
    nm = mw.to_3x3()
    is_leather_door = any(k in ob.name for k in DOOR_LEATHER_KEYS)
    is_boom = any(k in ob.name for k in DOOR_BOOMERANG_KEYS)
    is_trim_dark = any(k in ob.name for k in DOOR_CARBON_TRIM_KEYS)
    if not (is_leather_door or is_boom or is_trim_dark or 'MAT1' in src_m.name or 'INT1' in src_m.name):
        continue

    uv_layer = me.uv_layers.active.data if me.uv_layers.active else None
    for f in me.polygons:
        p = mw @ f.center
        ax, py, pz = abs(p.x), p.y, p.z
        # Keep ONLY inner-cabin door faces cleanly offset 2.8mm inward so body carpaint shell in .car never z-fights!
        if ax > .795 or pz > .895:
            continue
        if is_leather_door:
            m = leather
        elif is_boom:
            m = carbon_mat
        elif is_trim_dark:
            m = carbon_mat if ('L_41_' in ob.name or 'R_39_' in ob.name or 'L_35_' in ob.name or 'R_33_' in ob.name) else nero
        elif 'INT1' in src_m.name:
            m = nickel if ('L_46_' in ob.name or 'R_43_' in ob.name) else int1_mat
        else:
            if .65 < ax < .77 and .06 < py < .35 and .44 < pz < .61:
                m = nickel
            elif pz > .775 and ax < .78:
                m = nero
            elif .12 < py < .34 and .37 < pz < .60 and ax < .765:
                m = nickel
            elif pz < .775:
                m = nero
            else:
                continue
        inward_sign = -1.0 if p.x > 0 else 1.0
        vs = []
        for i in f.vertices:
            pt = (mw @ me.vertices[i].co).copy()
            if abs(pt.x) < .785:
                pt.x += inward_sign * .0028
            vs.append(pt)
        uv = [uv_layer[i].uv.copy() for i in f.loop_indices] if uv_layer else None
        face('Cabin', m, vs, uv, [(nm @ me.corner_normals[i].vector).normalized() for i in f.loop_indices])

# Export dedicated Center Mirror glass (-4mm in Blender -Y toward driver, normalized UVs 0..1)
if mirror_faces:
    all_mvs = [v for pts in mirror_faces for v in pts]
    mx0, mx1 = min(v.x for v in all_mvs), max(v.x for v in all_mvs)
    mz0, mz1 = min(v.z for v in all_mvs), max(v.z for v in all_mvs)
    mspx, mspz = max(.01, mx1 - mx0), max(.01, mz1 - mz0)
    for pts in mirror_faces:
        ps = [Vector((v.x, v.y - .0042, v.z)) for v in pts]
        uvs = [((v.x - mx0) / mspx, (v.z - mz0) / mspz) for v in pts]
        face('CenterMirror', mirror, ps, uvs, [Vector((0.0, -1.0, 0.0))] * len(ps))

# 2. Build 11 discrete flush shift LEDs along upper carbon steering crown
for i in range(-5, 6):
    x = i * .011
    tube('Steer', led, [(x + dx, -.031, .167 - 3.04 * (x + dx) ** 2) for dx in (-.0037, .0037)], .0023, 8)

# 3. Flush BVH-fitted Passenger Aluminum Footrest & clean Dashboard Contrast Seams
pts_bvh, faces_bvh = [], []
for ob in cab.objects:
    if ob.type != 'MESH' or 'Steer' in ob.name or 'ANC_Door' in ob.name:
        continue
    base_idx = len(pts_bvh)
    pts_bvh.extend([ob.matrix_world @ v.co for v in ob.data.vertices])
    for f in ob.data.polygons:
        faces_bvh.append(tuple(base_idx + i for i in f.vertices))
bvh = BVHTree.FromPolygons(pts_bvh, faces_bvh)

fr_rows = []
for rz in (.195, .255, .320):
    row_p = []
    for rx in (.245, .350, .455):
        hit = bvh.ray_cast((rx, .45, rz), (0, 1, 0))[0]
        y_w = (hit.y - .0025) if hit else (.818 + .37 * (rz - .20))
        row_p.append(Vector((rx, y_w, rz)))
    fr_rows.append(row_p)
loft('Cabin', nero, [
    [p + Vector((dx, .002, dz)) for p, dx, dz in zip(fr_rows[0], (-.006, 0, .006), (-.006, -.006, -.006))],
    [p + Vector((dx, .002, dz)) for p, dx, dz in zip(fr_rows[2], (-.006, 0, .006), (.006, .006, .006))],
], False)
loft('Cabin', nickel, [
    [p + Vector((0, -.002, 0)) for p in fr_rows[0]],
    [p + Vector((0, -.002, 0)) for p in fr_rows[2]],
], False)

for j in (0.0, .0045):
    path = []
    for i in range(52):
        x = -.515 + i * (.355 / 51.0)
        y = .575 + j
        hit = bvh.ray_cast((x, y, .885), (0, 0, -1))[0]
        if hit and hit.z > .77 and (not path or abs(hit.z - path[-1].z) < .008):
            path.append(hit + Vector((0, -.0007, .0010)))
    if len(path) > 4:
        tube('Cabin', thread, path, .0008, 5)

# 4. Export crisp `SF90_Badge` (hood emblem, L/R Scuderia fender shields, rear Prancing Horse & engine badge)
for ob in lab.objects:
    if ob.type != 'MESH' or not ob.active_material or 'EXT1' not in ob.active_material.name:
        continue
    me = ob.data
    mw = to_strada @ ob.matrix_world
    nm = mw.to_3x3()
    is_front = 'SM_FrontKit' in ob.name
    is_rear = 'SM_RearKit' in ob.name
    is_eng = 'SM_Engine' in ob.name
    if not (is_front or is_rear or is_eng):
        continue
    uv_layer = me.uv_layers.active.data if me.uv_layers.active else None
    for f in me.polygons:
        p = mw @ f.center
        us = [uv_layer[li].uv.x for li in f.loop_indices] if uv_layer else [0]
        vs_u = [uv_layer[li].uv.y for li in f.loop_indices] if uv_layer else [0]
        keep = False
        offset = Vector((0, 0, 0))
        if is_front and ((.753 < p.y < .86 and abs(p.x) > .88 and p.z > .64) or (abs(p.x) < .032 and p.y > 2.22 and .47 < p.z < .53)):
            keep = True
            offset = (nm @ f.normal).normalized() * .0024
        elif is_rear and abs(p.x) < .055 and -2.32 < p.y < -2.26 and .76 < p.z < .81 and max(us) < .7:
            keep = True
            offset = Vector((0, -.0022, .0006))
        elif is_eng and .50 < min(us) < .94 and max(vs_u) < .43:
            keep = True
            offset = Vector((0, 0, .0016))
        if keep:
            face('Badge', ob.active_material,
                 [mw @ me.vertices[i].co + offset for i in f.vertices],
                 [uv_layer[i].uv.copy() for i in f.loop_indices] if uv_layer else None)

# 5. Export `SF90_WheelCap` circular Ferrari Prancing Horse medallion
cap_u, cap_v, cap_ur, cap_r, cap_x = .214, .080, .0725, .0255, .1198
ring_pts = [Vector((cap_x + .0006, cap_r * cos(a), cap_r * sin(a))) for a in circ(32)]
center_pt = Vector((cap_x + .0011, 0.0, 0.0))
for k in range(32):
    k2 = (k + 1) % 32
    p1, p2 = ring_pts[k], ring_pts[k2]
    uv0 = Vector((cap_u, cap_v))
    uv1 = Vector((cap_u + cap_ur * (p1.y / cap_r), cap_v + cap_ur * (p1.z / cap_r)))
    uv2 = Vector((cap_u + cap_ur * (p2.y / cap_r), cap_v + cap_ur * (p2.z / cap_r)))
    face('WheelCap', int1_mat, [center_pt, p1, p2], [uv0, uv1, uv2], [Vector((1.0, 0.0, 0.0))] * 3)

# 6. Export `SF90_Wing` side mirrors with true orthonormal tangent-plane UVs & +2.2mm inward normal offset
for i in (3, 5):
    ob = parts[i]
    fs = [f for f in ob.data.polygons if f.material_index == 5]
    if not fs:
        continue
    nrm = sum((f.normal for f in fs), Vector()).normalized()
    to_right = Vector((0.0, 0.0, 1.0)).cross(nrm).normalized()
    up_vec = nrm.cross(to_right).normalized()
    all_pts = [ob.data.vertices[j].co for f in fs for j in f.vertices]
    center_w = sum(all_pts, Vector()) / len(all_pts)
    du_all = [(v - center_w).dot(to_right) for v in all_pts]
    dv_all = [(v - center_w).dot(up_vec) for v in all_pts]
    u0, sp_u = min(du_all), max(.01, max(du_all) - min(du_all))
    v0, sp_v = min(dv_all), max(.01, max(dv_all) - min(dv_all))
    for f in fs:
        vs = [ob.data.vertices[j].co + nrm * .0022 for j in f.vertices]
        uvs = [(((v - center_w).dot(to_right) - u0) / sp_u, ((v - center_w).dot(up_vec) - v0) / sp_v) for v in [ob.data.vertices[j].co for j in f.vertices]]
        face('Wing', mirror, vs, uvs, [nrm] * len(vs))

bay = parts[4]
for f in bay.data.polygons:
    face('RearGlass', glass, [bay.data.vertices[j].co for j in f.vertices], None,
         [bay.data.corner_normals[j].vector for j in f.loop_indices])

# Build batch objects and export `public/models/sf90-studio.glb`
for (role, m), arrays in groups.items():
    make(role, m, *arrays)

bpy.context.view_layer.update()

cabin_overlap = 0
for ob in collection.objects:
    if ob.name.startswith('SF90_Cabin__') and 'Telemetry' not in ob.name and 'Bezel' not in ob.name:
        for f in ob.data.polygons:
            q = inv_ax @ f.center
            if abs(q.x) < .175 and -.08 < q.y < .032 and abs(q.z) < .175:
                cabin_overlap += 1
print('Verification: SF90_Cabin polys near steering wheel =', cabin_overlap)

buckets_cp = defaultdict(list)
for ob in collection.objects:
    role = ob.name.split('__')[0]
    cp = ob.copy()
    cp.data = ob.data.copy()
    scene.collection.objects.link(cp)
    cp.matrix_world = Matrix.Identity(4)
    buckets_cp[(role, ob.active_material.name)].append(cp)

selected = []
for (role, name), objects in buckets_cp.items():
    bpy.ops.object.select_all(action='DESELECT')
    for cp in objects:
        cp.select_set(True)
    bpy.context.view_layer.objects.active = objects[0]
    if len(objects) > 1:
        bpy.ops.object.join()
    objects[0].name = role + '__' + name
    selected.append(objects[0])

bpy.ops.object.select_all(action='DESELECT')
for ob in selected:
    ob.select_set(True)
with contextlib.redirect_stdout(io.StringIO()):
    bpy.ops.export_scene.gltf(
        filepath=str(models / 'sf90-studio.glb'),
        export_format='GLB',
        use_selection=True,
        use_active_scene=True,
        export_yup=True,
        export_materials='EXPORT',
        export_texcoords=True,
        export_normals=True,
    )
for ob in selected:
    bpy.data.objects.remove(ob, do_unlink=True)

struct_ob = next(o for o in parts if o.name.startswith('02 '))
dark_fixed = 0
for f in struct_ob.data.polygons:
    if f.material_index == 13:
        f.material_index = 3
        dark_fixed += 1
if dark_fixed:
    from runpy import run_path
    kit = run_path(str(ROOT / 'art' / 'sf90_blend.py'))
    master = next(o for o in parts if o.name.startswith('33 '))
    core = [o for o in parts if o != master and not o.name.startswith(('12 ', '13 ', '14 ', '15 '))]
    brakes = [o for o in parts if o.name.startswith(('12 ', '13 ', '14 ', '15 '))]
    masters = [o for o in wheel_col.objects if o.hide_render]
    mats = list(parts[0].data.materials)
    packet = struct.pack('<4s6f', b'STR1', .848, .352, .349, 1.524, -1.129, 2.37)
    packet += kit['pack_collection']([*core[:2], *aero_col.objects, *core[2:], *brakes], mats, 'Studio')
    packet += kit['pack_collection'](masters, mats, 'Forged wheel')
    (models / 'sf90-studio.car').write_bytes(packet)
    print(f'Re-packed sf90-studio.car with {dark_fixed} dark badge backings & {len(masters)} wheel parts')

if lab:
    bpy.data.scenes.remove(lab)
bpy.ops.wm.save_as_mainfile(filepath=str(ROOT / 'art' / 'SF90-Studio.blend'), compress=True)
print('Exported sf90-studio.glb batches:', len(selected), 'Steer pivot:', [round(v, 4) for v in axle.translation])
