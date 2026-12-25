"""Rebuild the playable SF90 using this kit's original body and cabin as the buck."""
import bpy
from pathlib import Path
from mathutils import Vector, Matrix
ROOT=Path(__file__).resolve().parents[1]
models=ROOT/'public'/'models'
scene=bpy.data.scenes.new('SF90 • Officina')
bpy.context.window.scene=scene
with bpy.data.libraries.load(str(ROOT/'art'/'FerrariSF90.blend')) as (source,target):
    target.collections=['Ferrari SF90 Stradale']
body=target.collections[0]
scene.collection.children.link(body)
master=next(o for o in body.all_objects if 'Wheel Master' in o.name)
master.hide_viewport=False
master.hide_set(False)
master.hide_render=False
for y,r in [(-1.524,.352),(1.129,.349)]:
    for x in [-.848,.848]:
        w=master.copy()
        scene.collection.objects.link(w)
        w.name='SF90 • '+('Front' if y>0 else 'Rear')+(' L' if x<0 else ' R')
        w.location=x,y,r
        w.scale=(-1 if x<0 else 1,r/.352,r/.352)
master.hide_viewport=master.hide_render=True
for a in bpy.context.screen.areas:
    if a.type!='VIEW_3D': continue
    space=a.spaces.active
    space.overlay.show_overlays=False
    space.shading.type='SOLID'
    space.shading.color_type='MATERIAL'
    space.shading.show_cavity=True
    space.shading.cavity_type='WORLD'
    space.shading.show_specular_highlight=True
    space.lens=57
    region=space.region_3d
    region.view_location=(0,0,.59)
    region.view_distance=6.7
    region.view_rotation=Vector((3.25,6,-2.1)).to_track_quat('-Z','Y')
    region.view_perspective='PERSP'
    a.tag_redraw()
bpy.context.view_layer.update()

bpy.ops.import_scene.gltf(filepath=str(models/'sf90-detail.glb'))
cabin=bpy.data.collections.new('Atelier • Interior')
scene.collection.children.link(cabin)
for ob in list(scene.objects):
    if not ob.name.startswith('SF90_'): continue
    for c in list(ob.users_collection): c.objects.unlink(ob)
    cabin.objects.link(ob)
    if ob.name.startswith('SF90_Steer'):
        ob.matrix_world=Matrix.Translation((-.3464,.3289,.7325)) @ Matrix.Rotation(-.3057,4,'X') @ ob.matrix_world
bpy.context.view_layer.update()
for a in bpy.context.screen.areas:
    if a.type=='VIEW_3D':
        rv=a.spaces.active.region_3d
        rv.view_distance=4.5
        rv.view_location=(0,-.6,.59)
        rv.view_rotation=Vector((1.8,6,-1.6)).to_track_quat('-Z','Y')
        a.tag_redraw()

# Live utilities
from math import sin, cos, pi, copysign, sqrt
import math, bmesh, struct
from mathutils.bvhtree import BVHTree
parts=sorted(body.all_objects,key=lambda o:o.name)
shell=parts[0]
mats=list(shell.data.materials)
def mesh(name,verts,faces,mat,group,smooth=True):
    data=bpy.data.meshes.new(name)
    data.from_pydata(verts,[],faces)
    data.materials.append(mats[mat] if type(mat)==int else mat)
    data.update()
    for f in data.polygons: f.use_smooth=smooth
    ob=bpy.data.objects.new(name,data)
    group.objects.link(ob)
    return ob

def loft(name,rows,mat,group,loop=False,smooth=True):
    n=len(rows[0])
    f=[]
    for row in range(len(rows) if loop else len(rows)-1):
        a=row*n
        b=((row+1)%len(rows))*n
        for i in range(n):
            j=(i+1)%n
            f.append((a+i,a+j,b+j,b+i))
    return mesh(name,[v for row in rows for v in row],f,mat,group,smooth)

def pipe(name,path,r,mat,group,loop=False,res=8):
    points=list(map(Vector,path))
    rings=[]
    up=Vector((0,1,0))
    for i,p in enumerate(points):
        t=(points[(i+1)%len(points) if loop else min(i+1,len(points)-1)]-points[i-1 if loop else max(i-1,0)]).normalized()
        if abs(t.dot(up))>.98:up=Vector((0,0,1))
        u=t.cross(up).normalized()
        up=u.cross(t).normalized()
        rings.append([p+r*(cos(j*2*pi/res)*up+sin(j*2*pi/res)*u) for j in range(res)])
    return loft(name,rings,mat,group,loop)

def signed(x,p): return copysign(abs(x)**p,x)
def circle(n=48): return [i*2*pi/n for i in range(n)]
def sample(obj):
    return BVHTree.FromObject(obj,bpy.context.evaluated_depsgraph_get())
def view(location,delta,distance,lens=56):
    for a in bpy.context.screen.areas:
        if a.type!='VIEW_3D': continue
        space=a.spaces.active
        space.lens=lens
        space.clip_start=.012
        rv=space.region_3d
        rv.view_distance=distance
        rv.view_location=location
        rv.view_rotation=Vector(delta).to_track_quat('-Z','Y')
        a.tag_redraw()
# Bodywork
aero=bpy.data.collections.new('Competizione • Aero and optics')
scene.collection.children.link(aero)
# The upper blade follows the original deck crown. Roll its knife edge into the end plates.
def deck(t):
    x=.796*t
    y=-2.296+.114*t*t+.074*t**4
    z=.91-.043*t*t-.016*t**4
    w=1-.95*t**8
    return [(x,y+w*dy,z+w*dz-.005) for dy,dz in [
        (.104,-.019),(.084,.002),(.041,.015),(-.034,.043),(-.055,.05),
        (-.063,.049),(-.064,.042),(-.058,.033),(-.017,.006),(.004,-.022)]]
loft('01 • Carbon ducktail', [deck(i/40) for i in range(-40,41)],14,aero)
pipe('02 • Blade reveal',[deck(i/40)[5] for i in range(-39,40)],.0021,15,aero)
# Project the emitters onto the four individual optic housings.
lens=sample(next(o for o in parts if o.name.startswith('10 ')))
for sign in (-1,1):
    for x,z,rx,rz in [(.578,.797,.061,.036),(.744,.791,.058,.035)]:
        path=[]
        for a in circle():
            xx=x+rx*signed(cos(a),.63)
            zz=z+rz*signed(sin(a),.65)-.075*(xx-x)
            hit=lens.ray_cast((sign*xx,-2.5,zz),(0,1,0))[0]
            yy=hit.y if hit else (-2.464+.414*xx)
            path.append((sign*xx,yy-.004,zz))
        pipe('03 • Tail light guide',path,.0063,9,aero,True)
        pipe('04 • Brake filament',[(x1,y-.004,z1) for x1,y,z1 in path],.0037,8,aero,True)
    # Individually turned double-wall tips with a rolled polished rim.
    for mid,profile in [(15,[(.052,.038),(.057,.008),(.057,-.012),(.050,-.013),(.048,.026)]),
                        (5,[(.0572,-.009),(.0572,-.014),(.055,-.016),(.051,-.016),(.049,-.014),(.049,-.009)])]:
        loft('05 • Titanium exhaust',[
          [(sign*(.2286+r*cos(a)),-2.338+.19*r*cos(a)-.083*r*sin(a)+dy,.6177+r*sin(a)) for r,dy in profile]
          for a in circle(48)],mid,aero,True)
pipe('06 • Third brake light',[(.009*i,-2.302+.16*(.009*i)**2,.898) for i in range(-20,21)],.005,8,aero)
view((0,-1.65,.676),(1.3,5.7,-1.4),3.4)
print(len(aero.objects))

# Use a single pane over the engine in the working scene and runtime.
for ob in list(cabin.objects):
    if 'RearGlass' in ob.name: cabin.objects.unlink(ob)
bay=next(o for o in parts if o.name.startswith('05 '))
bay.hide_set(True)
bay.hide_render=True
# Eight induction runners and two crackle-red plenums under the rear screen.
for sign in (-1,1):
    def cover(u):
        taper=.55+.45*min(1,(1-abs(u))*8)
        return [(sign*(.121+.037*u+dx*taper),-1.59+.205*u,.809+.034*u+dz*taper)
                for dx,dz in [(-.061,-.038),(-.06,.015),(-.045,.035),(-.028,.04),(.042,.04),(.06,.024),(.061,-.038)]]
    loft('07 • Intake manifold',[cover(i/20) for i in range(-20,21)],16,aero)
    for j in (0,1,2):
        pipe('08 • Milled fins',[(sign*(.124+.037*u+j*.011),-1.59+.205*u,.85+.034*u) for u in (-.78,.78)],.0027,4,aero)
    for j in range(4):
        y=-1.714+.081*j
        pipe('09 • Induction runner',[(sign*.016,y,.735),(sign*.014,y,.792),(sign*.046,y,.809),(sign*.119,y,.782)],.016,15,aero)
    # Ground effects blades from intake to rear wheel.
    loft('10 • Rocker extension', [
        [(sign*(.934+.05*cos(t*pi)+dx),.73-t*1.82,.137+.024*(2*t-1)**4+dz)
         for dx,dz in [(-.11,.025),(.018,.027),(.032,.022),(.033,.009),(.017,.003),(-.11,.002)]]
        for t in [i/24 for i in range(25)]],14,aero)
# Registration – machined lettering on the raised plate.
strokes={'S':'abged','F':'abge','9':'abgcfd','0':'abcdef','1':'cf','8':'abcdefg'}
bars=dict(a=(0,2,1,2),b=(0,1,0,2),c=(1,1,1,2),d=(0,0,1,0),e=(0,0,0,1),f=(1,0,1,1),g=(0,1,1,1))
strokes['S']='abgfd'
for i,ch in enumerate('SF90190'):
    for segment in strokes[ch]:
        x,z,u,v=bars[segment]
        dx=(i-3)*.054-.011
        pipe('11 • Enamel type',[(dx+k*.031,-2.384,.487+t*.033) for k,t in [(x,z),(u,v)]],.0042,3,aero,False,6)
# Red lacquer over the original sculpt. High-gloss material preview and graphite plinth.
m=mats[0]
m.diffuse_color=(.79,.019,.008,1)
bsdf=next(n for n in m.node_tree.nodes if n.type=='BSDF_PRINCIPLED')
bsdf.inputs['Base Color'].default_value=m.diffuse_color
bsdf.inputs['Metallic'].default_value=.39
m.metallic=.39
for a in bpy.context.screen.areas:
    if a.type=='VIEW_3D':
        sh=a.spaces.active.shading
        sh.studio_light='paint.sl'
        sh.show_cavity=False
view((0,-.28,.58),(3.4,5,-1.8),4.25)
print('Aero:',len(aero.objects))

for ob in aero.objects:
    if 'Rocker extension' not in ob.name: continue
    for v in ob.data.vertices:
        t=(.73-v.co.y)/1.82
        v.co.x+=copysign(1,v.co.x)*(.009+.026*(2*t-1)**2-.05*cos(t*pi))
    ob.data.update()
# Rebuild the curved instrument glass from its measured perimeter and lay out continuous UVs.
def finish(name,color,rough=.4,metal=.1):
    m=bpy.data.materials.new(name)
    m.use_nodes=True
    n=next(n for n in m.node_tree.nodes if n.type=='BSDF_PRINCIPLED')
    m.diffuse_color=(*color,1)
    n.inputs['Base Color'].default_value=m.diffuse_color
    n.inputs['Roughness'].default_value=rough
    n.inputs['Metallic'].default_value=metal
    return m
screen=finish('Telemetry',(.012,.019,.024))
rosso=finish('Rosso piping',(.65,.013,.009))
satin=finish('Satin aluminium',(.32,.34,.37),.28,.72)
ochre=finish('Giallo',(.94,.56,.016))
# Collect just the instrument screen. Keep the original upholstery and switch UVs.
vs=[]
fs=[]
for ob in list(cabin.objects):
    if 'SF90_Cabin' not in ob.name or 'INT1' not in ob.name: continue
    for f in ob.data.polygons:
        x,y,z=f.center
        if -.565<x<-.13 and .508<y<.61 and .666<z<.849 and f.normal.y<-.85 and .14<f.normal.z<.31:
            fs.append(tuple(range(len(vs),len(vs)+len(f.vertices))))
            vs.extend(ob.data.vertices[i].co+Vector((0,-.002,.0006)) for i in f.vertices)
dash=mesh('SF90_Telemetry',vs,fs,screen,cabin,False)
uv=dash.data.uv_layers.new(name='UVMap')
for loop in dash.data.loops:
    x,y,z=vs[loop.vertex_index]
    uv.data[loop.index].uv=((x+.5664)/.44,(z-.666)/.18)
print('screen',len(fs),[(round(min(v[i] for v in vs),3),round(max(v[i] for v in vs),3)) for i in range(3)])
# Two collars recessed underneath the brow, contrast seam and a steering centre index.
for r,dy,w,material in [(.061,-.003,.0017,satin),(.059,-.003,.001,rosso)]:
    pipe('SF90_Cabin__Bezel',[(-.3464+r*cos(a),.571+dy+.259*r*sin(a),.769+r*sin(a)) for a in circle(72)],w,material,cabin,True)
for sign in (-1,1):
    path=[(-.3464+sign*x,y-.002,z+.002) for x,y,z in [(.0,.595,.842),(.047,.595,.842),(.088,.587,.825),(.146,.574,.808),(.166,.567,.799),(.184,.557,.776),(.205,.537,.719)]]
    pipe('SF90_Cabin__Brow',path,.0022,rosso,cabin)
    path=[(-.3464+sign*x,y,z) for x,y,z in [(.065,.554,.693),(.107,.545,.679),(.166,.535,.679),(.207,.53,.685)]]
    pipe('SF90_Cabin__LowerRail',path,.0025,satin,cabin)
# Recolour the workbench preview to separate the leather, switches and carbon.
for ob in cabin.objects:
    if ob.type!='MESH': continue
    m=ob.active_material
    if 'INT1' in m.name:m.diffuse_color=(.107,.114,.119,1)
    if 'MAT1' in m.name:m.diffuse_color=(.056,.059,.065,1)
    if 'Carbon' in m.name:m.diffuse_color=(.028,.03,.035,1)
view((-.346,.47,.757),(0,1,-.37),.57,37)
bpy.context.view_layer.update()
lens=sample(next(o for o in parts if o.name.startswith('10 ')))
for side in (-1,1):
    points=[]
    for i in range(41):
        x=.565+i*.0079
        z=.526+.018*(x-.565)+.072*max(0,(x-.85)/.031)**1.4
        hit=lens.ray_cast((side*x,2.4,z),(0,-1,0))[0]
        if hit:points.append((side*x,hit.y+.003,z))
    pipe('12 • DRL optic',points,.006,10,aero)
column=Matrix.Translation((-.3464,.3289,.7325)) @ Matrix.Rotation(-.3057,4,'X')
for side in (-1,1):
    path=[(side*x,y,z) for x,y,z in [(.072,-.057,.134),(.086,-.055,.126),(.107,-.054,.112),(.129,-.054,.093),(.15,-.054,.062),(.158,-.052,.044)]]
    pipe('SF90_Steer__Stitch',path,.0026,rosso,cabin).matrix_world=column
    path=[(side*x,y,z) for x,y,z in [(.159,-.052,-.055),(.148,-.053,-.076),(.13,-.054,-.101),(.105,-.053,-.12),(.079,-.05,-.139)]]
    pipe('SF90_Steer__Stitch',path,.0025,rosso,cabin).matrix_world=column
for i in range(-5,6):
    x=.011*i
    pipe('SF90_Steer__Shift',[(x+dx,-.058,.151-3.05*(x+dx)**2) for dx in [-.0035,.0035]],.0028,ochre,cabin).matrix_world=column
# Preview the instrument calibration in Blender. Runtime ticks are drawn on the same UVs.
preview=bpy.data.collections.new('Scale • Preview only')
scene.collection.children.link(preview)
for i in range(41):
    a=pi*(1.22-i*1.44/40)
    pipe('Speed graduation', [(-.3464+r*cos(a),.566+.259*r*sin(a),.769+r*sin(a)) for r in [.043 if i%5==0 else .049,.054]],.0012,ochre if i<35 else rosso,preview,False,5)
pipe('Speed needle',[(-.3464+r*cos(pi*1.22),.564+.259*r*sin(pi*1.22),.769+r*sin(pi*1.22)) for r in [-.007,.045]],.002,rosso,preview)
view((-.346,.47,.757),(0,1,-.37),.51,39)
print('mesh count',len(cabin.objects))


# Forged wheels • native parts in the same local space as the STR1 tyre master.
wheels=bpy.data.collections.new('Forgia • Y spoke wheels')
scene.collection.children.link(wheels)
wheelParts=[]
# Reuse the existing tyre carcass and steel brake discs; build the barrels, spokes and hubs.
carcass=master.copy()
carcass.data=master.data.copy()
carcass.name='Casing and steel rotor'
wheels.objects.link(carcass)
carcass.hide_viewport=carcass.hide_render=False
carcass.hide_set(False)
bm=bmesh.new()
bm.from_mesh(carcass.data)
bmesh.ops.delete(bm,geom=[f for f in bm.faces if f.material_index not in (6,17)],context='FACES')
bm.to_mesh(carcass.data)
bm.free()
wheelParts.append(carcass)
def lathe(name,profile,mid,y=0,z=0,steps=64):
    wheelParts.append(loft(name,[[(x,y+r*cos(a),z+r*sin(a)) for x,r in profile] for a in circle(steps)],mid,wheels,True))
lathe('01 • Barrel',[(-.135,.27),(-.134,.257),(.092,.251),(.12,.253),(.129,.26),(.126,.275),(-.135,.278)],15)
lathe('02 • Burnished lip',[(.126,.272),(.132,.269),(.133,.259),(.13,.255),(.119,.254),(.121,.266)],4)
lathe('03 • Centre boss',[(.043,.034),(.064,.063),(.091,.075),(.109,.068),(.112,.048),(.112,.001),(.043,.001)],15,steps=40)
lathe('04 • Gold cap',[(.114,.0001),(.119,.0001),(.119,.025),(.116,.029),(.108,.029)],13,steps=32)
lathe('05 • Retaining ring',[(.111,.026),(.118,.027),(.117,.03),(.112,.031)],5,steps=32)
for i,a in enumerate(circle(5)):
    for sign in (-1,1):
        # Seven sections describe the twin forks, swage line and concave face.
        rows=[]
        for r,splay,w,x in [(.049,.128,.014,.11),(.078,.124,.014,.113),(.117,.113,.011,.119),
                            (.148,.144,.010,.125),(.19,.203,.009,.129),(.233,.249,.01,.129),(.26,.26,.015,.126)]:
            b=a+sign*splay+.074*r
            rows.append([(x+d,r*cos(b)-w*t*sin(b),r*sin(b)+w*t*cos(b))
                         for d,t in [(0,-.63),(.003,.64),(-.001,1),(-.028,.88),(-.032,-.8),(-.004,-1)]])
        fork=loft('06 • Machined fork',rows,4,wheels)
        fork.data.materials.append(mats[15])
        for f in fork.data.polygons:
            f.material_index=int(f.index%6 in (2,3,4))
        wheelParts.append(fork)
    b=a+pi/5
    lathe('07 • Wheel bolt',[(.11,.01),(.12,.009),(.121,.006),(.118,.003),(.112,.002)],4,.046*cos(b),.046*sin(b),8)
for ob in [o for o in scene.objects if o.name.startswith(('SF90 • Front','SF90 • Rear'))]:
    ob.hide_set(True)
    ob.hide_render=True
    for item in wheelParts:
        instance=item.copy()
        wheels.objects.link(instance)
        instance.matrix_world=ob.matrix_world.copy()
for item in wheelParts:
    item.hide_set(True)
    item.hide_render=True
# Lower airfoil and corner winglets. A rolled lip projects 27 mm beyond the painted fascia.
nose=[(0,2.349),(.18,2.33),(.35,2.28),(.49,2.224),(.6,2.17),(.7,2.114),
      (.79,2.038),(.845,1.951),(.89,1.813),(.92,1.725),(.944,1.60)]
stations=[(-x,y) for x,y in nose[1:][::-1]]+nose
def airfoil(x,y):
    z=.142+.008*cos(x*8)+.026*max(0,(abs(x)-.81)/.134)
    return [(x,y+dy,z+dz) for dy,dz in [(-.245,.037),(-.094,.024),(.007,.016),(.023,.009),(.019,-.005),(-.012,-.01),(-.244,-.011)]]
loft('13 • Scalloped splitter',[airfoil(x,y) for x,y in stations],14,aero)
pipe('14 • Splitter reveal',[airfoil(x,y)[3] for x,y in stations],.003,15,aero)
for side in (-1,1):
    for x in [.125,.265,.404,.55,.69]:
        y=-2.288+.32*x*x
        loft('15 • Venturi strake',[
          [(side*(x+dx+.018*t),y+.362*t,h) for dx,h in [(-.006,.23),(.006,.23),(.005,.102+.032*t),(-.005,.102+.032*t)]]
          for t in [0,.46,1]],14,aero,False,False)
view((.6,.94,.44),(-4.2,-2.3,-1.1),2.28)
bpy.context.view_layer.update()
print('Forging complete',len(wheelParts))

# Runtime export. Keep the authoring objects editable, combine copies by rigid part and finish.
from collections import defaultdict
def export_cockpit():
    buckets=defaultdict(list)
    disposable=[]
    for ob in [*cabin.objects,bay]:
        steer=ob.name.startswith('SF90_Steer')
        role='Steer' if steer else 'RearGlass' if ob==bay else 'Cabin'
        src=ob.active_material
        target=ob.copy()
        target.data=ob.data.copy()
        scene.collection.objects.link(target)
        target.hide_render=False
        target.hide_viewport=False
        target.hide_set(False)
        if ob==bay:
            target.data.materials.clear()
            target.data.materials.append(mats[1])
            for f in target.data.polygons:f.material_index=0
            src=mats[1]
        if steer:target.matrix_world=column.inverted() @ ob.matrix_world
        buckets[(role,src.name)].append(target)
    for (role,material),objects in buckets.items():
        bpy.ops.object.select_all(action='DESELECT')
        for ob in objects:ob.select_set(True)
        active=objects[0]
        bpy.context.view_layer.objects.active=active
        if len(objects)>1:bpy.ops.object.join()
        active.name='SF90_'+role+'__'+material
        disposable.append(active)
    bpy.ops.object.select_all(action='DESELECT')
    for ob in disposable:ob.select_set(True)
    bpy.ops.export_scene.gltf(filepath=str(models/'sf90-studio.glb'),export_format='GLB',
        use_selection=True,use_active_scene=True,export_yup=True,export_materials='EXPORT',export_texcoords=True,export_normals=True)
    for obj in disposable:bpy.data.objects.remove(obj,do_unlink=True)
    print('Cabin batches:',len(disposable))
def export_body():
    from runpy import run_path
    kit=run_path(str(ROOT/'art'/'sf90_blend.py'))
    core=[o for o in parts if o!=master and not o.name.startswith(('12 ','13 ','14 ','15 '))]
    brakes=[o for o in parts if o.name.startswith(('12 ','13 ','14 ','15 '))]
    # Keep original window islands intact and calipers last for Strada's damage/ride solvers.
    packet=struct.pack('<4s6f',b'STR1',.848,.352,.349,1.524,-1.129,2.37)
    packet+=kit['pack_collection']([*core[:2],*aero.objects,*core[2:],*brakes],mats,'Studio')
    packet+=kit['pack_collection'](wheelParts,mats,'Forged wheel')
    (models/'sf90-studio.car').write_bytes(packet)
bpy.context.view_layer.update()
export_cockpit()
export_body()
view((0,-.14,.6),(3.7,5.3,-2.05),5.25)

# Studio shot, plus a driver camera for checking the gauge in the editable scene.
studio=bpy.data.collections.new('Studio • Lights and cameras')
scene.collection.children.link(studio)
def mount(data,position,aim):
    ob=bpy.data.objects.new(data.name,data)
    studio.objects.link(ob)
    ob.location=position
    ob.rotation_euler=(Vector(aim)-Vector(position)).to_track_quat('-Z','Y').to_euler()
    return ob
scene.world=bpy.data.worlds.new('Graphite')
scene.world.color=(.19,.215,.24)
for i,(xyz,energy,width,height) in enumerate([((-3,-1,4.7),540,5,.8),((3,2,3.4),630,4,1.3),((0,-5,2.6),370,3,.6),((0,1,5),360,3,2)]):
    lamp=bpy.data.lights.new('Softbox '+str(i+1),'AREA')
    lamp.energy=energy
    lamp.shape='RECTANGLE'
    lamp.size=width
    lamp.size_y=height
    mount(lamp,xyz,(0,0,.6))
floor=finish('Seamless • basalt',(.043,.05,.067),.36,.22)
platform=mesh('Seamless',[(-100,-100,-.008),(100,-100,-.008),(100,100,-.008),(-100,100,-.008)],[(0,1,2,3)],floor,studio,False)
platform.hide_set(True)
scene.camera=mount(bpy.data.cameras.new('Rear • studio'),(-4.6,-6.64,2.82),(0,-.32,.59))
scene.camera.data.lens=57
driver=mount(bpy.data.cameras.new('Driver'),(-.346,-.127,.949),(-.346,.535,.757))
driver.data.lens=23
driver.data.clip_start=.02
scene.render.resolution_x=1600
scene.render.resolution_y=960
scene.render.resolution_percentage=100
view((0,-.32,.61),(3.75,5.2,-1.95),5.3)
bpy.ops.object.select_all(action='DESELECT')
# Final studio lighting
scene.world.color=(.065,.072,.089)
for lamp in (ob for ob in scene.objects if ob.type=='LIGHT'):
    lamp.data.energy=[315,205,118,146][int(lamp.name.split()[1].split('.')[0])-1]
    lamp.data.size_y*=.63
floor=next(o for o in scene.objects if o.name.startswith('Seamless')).active_material
node=next(n for n in floor.node_tree.nodes if n.type=='BSDF_PRINCIPLED')
node.inputs['Base Color'].default_value=(.016,.022,.032,1)
node.inputs['Roughness'].default_value=.29
scene.camera.location=(-5.04,-6.66,2.35)
scene.camera.rotation_euler=(Vector((0,-.28,.54))-scene.camera.location).to_track_quat('-Z','Y').to_euler()
scene.camera.data.lens=60
# Leave an interactive solid preview while playing on the same GPU.
scene.name='SF90 • Studio'
scene.render.filepath='//../media/SF90-Studio.png'
for area in bpy.context.screen.areas:
    if area.type=='VIEW_3D':
        space=area.spaces.active
        space.shading.type='SOLID'
        space.shading.studio_light='studio.sl'
        space.region_3d.view_perspective='PERSP'
        space.region_3d.view_location=(0,-.22,.59)
        space.region_3d.view_distance=4.62
        space.region_3d.view_rotation=Vector((3.7,5.5,-1.89)).to_track_quat('-Z','Y')
        area.tag_redraw()
bpy.ops.wm.save_as_mainfile(filepath=str(ROOT/'art'/'SF90-Studio.blend'),compress=True)
