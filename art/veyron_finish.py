"""Finish the interior in the Veyron Studio scene and export the playable cockpit."""
from pathlib import Path
from math import sin,cos,pi
from mathutils import Vector
from mathutils.bvhtree import BVHTree
import bpy, bmesh, io, contextlib
root=Path(__file__).resolve().parents[1]
scene=bpy.context.scene
assert scene.name.startswith('Bugatti Veyron')
detail=next(c for c in scene.collection.children[0].children if c.name.startswith('06 '))
def get(prefix):return next(o for o in scene.objects if o.name.startswith(prefix))
def mat(label,rgb,metal=0):
    m=bpy.data.materials.get(label) or bpy.data.materials.new(label)
    m.use_nodes=True
    m.diffuse_color=(*rgb,1)
    p=next(n for n in m.node_tree.nodes if n.type=='BSDF_PRINCIPLED')
    p.inputs['Base Color'].default_value=m.diffuse_color
    p.inputs['Metallic'].default_value=metal
    p.inputs['Roughness'].default_value=.27 if metal else .54
    return m
def circle(n):return [2*pi*i/n for i in range(n)]
def mesh(name,vs,fs,m,uv=None):
    me=bpy.data.meshes.new(name)
    me.from_pydata(vs,[],fs)
    me.materials.append(m)
    me.update()
    if uv:
        layer=me.uv_layers.new()
        for l in me.loops:layer.data[l.index].uv=uv[l.vertex_index]
    for p in me.polygons:p.use_smooth=True
    return me
def tube(path,r,n=8):
    ps=list(map(Vector,path));vs=[];fs=[]
    ref=Vector((0,1,0))
    for i,p in enumerate(ps):
        t=(ps[min(len(ps)-1,i+1)]-ps[max(0,i-1)]).normalized()
        if abs(ref.dot(t))>.95:ref=Vector((0,0,1))
        x=t.cross(ref).normalized()
        ref=x.cross(t).normalized()
        vs.extend(p+r*(ref*cos(a)+x*sin(a)) for a in circle(n))
        if i:
            for j in range(n):
                u=i*n+j;v=i*n+(j+1)%n
                fs.append((u-n,v-n,v,u))
    return vs,fs
def batch(name,material,paths):
    vs=[];fs=[]
    for path,r in paths:
        v,f=tube(path,r)
        fs.extend(tuple(i+len(vs) for i in row) for row in f)
        vs.extend(v)
    me=mesh(name,vs,fs,material)
    if scene.objects.get(name):scene.objects[name].data=me
    else:detail.objects.link(bpy.data.objects.new(name,me))
# The mirror is below the overhead switch pack. Rebuild in its own plane.
mirror=get('Veyron_CenterMirror')
angles=circle(64)
ring=[(.091*cos(a),.435+.004*sin(a),1.025+.026*sin(a)) for a in angles]
mirror.data=mesh('Ettore | convex rear glass',[(0,.432,1.025)]+ring,[(0,i+1,(i+1)%64+1) for i in range(64)],mirror.active_material,[(.5,.5)]+[(.5+.5*cos(a),.5+.5*sin(a)) for a in angles])
batch('Veyron_Cabin__MirrorRim',mat('Obsidian',(.012,.013,.016)),[(ring+[ring[0]],.0026)])
# Project the contrast stitches to the actual passenger lid and seat cushions.
leather=get('Veyron_Cabin__Veyron Pelle').data
bvh=BVHTree.FromPolygons([v.co for v in leather.vertices],[list(f.vertices) for f in leather.polygons])
seams=[]
for off in (0,.005):
    line=[]
    for i in range(85):
        x=.135+i*.0057
        hit=bvh.ray_cast((x,.75+.02*(x-.34)**2+off,.901),(0,0,-1))[0]
        if hit and hit.z>.7:line.append(hit+Vector((0,-.0005,.0009)))
    if len(line)>2:seams.append((line,.00075))
for side in (-1,1):
    for z in (.782,.786):
        line=[]
        for i in range(75):
            y=-.29+.009*i
            hit=bvh.ray_cast((side*.62,y,z),(side,0,0))[0]
            if hit and .65<abs(hit.x)<.76:line.append(hit+Vector((-side*.0014,0,0)))
        if len(line)>3:seams.append((line,.00078))
batch('Veyron_Cabin__Seams',mat('Linen thread',(.73,.435,.179)),seams)
# Inset polished dash inlay. Six gauge rings share a single draw.
edges=[]
for x,y,z,r in [(-.3899,.7485,.805,.045),(-.293,.729,.7586,.0306),(-.4872,.729,.7586,.0306),(-.4615,.748,.838,.0177),(-.3183,.748,.838,.0177),(0,.688,.764,.0203)]:
    path=[(x+r*cos(a),y-.008+.282*r*sin(a),z+.002+r*.959*sin(a)) for a in circle(56)+[0]]
    edges.append((path,.0015))
batch('Veyron_Cabin__GaugeRims',mat('Alluminio bright',(.58,.63,.69),.9),edges)
# Move the auxiliary instruments forward of the original etched gauge faces.
tele=get('Veyron_Telemetry')
if not tele.get('fitted'):
    for v in tele.data.vertices:
        p=v.co
        if p.x>-.1 and p.z<.705:p.y-=.054
        elif p.z>.816 and abs(p.x+.39)>.051:p.y-=.008
        else:p.y-=.004
    tele['fitted']=True
    tele.data.update()
# Remove the unattached ceiling strip and refit continuous light guides into the roof rails.
guide=get('Veyron_CBar')
bm=bmesh.new();bm.from_mesh(guide.data)
bmesh.ops.delete(bm,geom=[v for v in bm.verts if v.co.z>.846],context='VERTS')
bm.to_mesh(guide.data);bm.free()
lines=[]
for side in [-1,1]:
    path=[(side*x,y,z) for x,y,z in [(.416,.416,1.08),(.45,.29,1.095),(.478,.09,1.099),(.491,-.152,1.092),(.498,-.256,1.08),(.512,-.328,1.061),(.529,-.388,1.034),(.55,-.419,.99),(.574,-.435,.935),(.596,-.442,.857),(.613,-.45,.738),(.635,-.451,.553)]]
    lines.append((path,.0022))
batch('Veyron_CBar__Roof',guide.active_material,lines)
# Keep the complete crash structure in the studio. Hide it for the cabin inspection.
get('02 · Tubular').hide_set(True)
bpy.ops.object.select_all(action='DESELECT')
for o in scene.objects:
    if o.type=='MESH' and o.name.startswith('Veyron_'):
        o.hide_set(False);o.select_set(True)
bpy.context.view_layer.objects.active=tele
with contextlib.redirect_stdout(io.StringIO()):
    bpy.ops.export_scene.gltf(filepath=str(root/'public/models/veyron-studio.glb'),export_format='GLB',use_selection=True,use_active_scene=True,export_yup=True,export_materials='EXPORT',export_texcoords=True,export_normals=True)
bpy.ops.object.select_all(action='DESELECT')
for ob in scene.collection.children[0].children:
    if ob.name.startswith('99 '):ob.hide_viewport=True
for a in bpy.context.screen.areas:
    if a.type=='VIEW_3D':
        sp=a.spaces.active;sp.shading.type='SOLID';sp.shading.color_type='MATERIAL';sp.overlay.show_overlays=False
        sp.lens=23;sp.clip_start=.008
        rv=sp.region_3d;rv.view_perspective='PERSP'
        d=Vector((.47,1,-.36)).normalized()
        rv.view_location=Vector((-.36,-.135,.964))+d*.72;rv.view_distance=.72
        rv.view_rotation=d.to_track_quat('-Z','Y')
        a.tag_redraw()
print('Interior exported',len(seams),'seams',len(edges),'bezels')

