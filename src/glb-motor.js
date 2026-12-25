import * as T from 'three'
import {GLTFLoader} from 'three/examples/jsm/loaders/GLTFLoader.js'
import {asset,binary} from './asset.js'
import {designFor} from './livery.js'
import {clamp} from './route.js'
const WHEEL_NODES=[
  ['3DWheel Rear L','3DWheel_Rear_L'],
  ['3DWheel Rear R','3DWheel_Rear_R'],
  ['3DWheel Front L','3DWheel_Front_L'],
  ['3DWheel Front R','3DWheel_Front_R']
]
const STEER_NODE_KEY='SteeringWheel'
const STEER_PIVOT=new T.Vector3(-.3464,.7325,-.3289)
const STEER_TILT=-.3057

// Bake the 100x scale and 180 deg Y rotation into Strada coordinates (-Z forward, +Y up, -X left)
const WORLD_XFORM=new T.Matrix4().makeRotationY(Math.PI).multiply(new T.Matrix4().makeScale(100,100,100))

function cloneMaterial(mat){
  const m=mat.clone()
  m.side=T.DoubleSide
  const name=m.name||''
  const isGlass=m.transparent||name.includes('Glass')||name.includes('glass')
  if(isGlass){
    m.transparent=true
    m.depthWrite=false
    m.blending=T.CustomBlending
    m.blendSrc=T.SrcAlphaFactor
    m.blendDst=T.OneMinusSrcAlphaFactor
    m.blendSrcAlpha=T.ZeroFactor
    m.blendDstAlpha=T.OneFactor
    if(name.includes('MAT_Glass1')){
      m.color.setRGB(.06,.08,.10)
      m.opacity=1
      m.roughness=.05
      m.metalness=.25
      m.envMapIntensity=1.5
    }
  }else{
    // Tag opaque car pixels with alpha=0.04 so Optics TAA & motion blur isolate the car silhouette cleanly
    m.customProgramCacheKey=()=>'strada-glb-opaque'
    m.onBeforeCompile=shader=>{
      shader.fragmentShader=shader.fragmentShader.replace(
        '#include <dithering_fragment>',
        '#include <dithering_fragment>\ngl_FragColor.a = 0.04;'
      )
    }
  }
  return m
}

function collectMeshes(node,out=[]){
  if(node.isMesh)out.push(node)
  for(const c of node.children)collectMeshes(c,out)
  return out
}

function bakedGeometry(mesh,inv){
  const g=mesh.geometry.clone()
  g.applyMatrix4(mesh.matrixWorld)
  if(inv)g.applyMatrix4(inv)
  g.computeBoundingSphere()
  return g
}

export async function loadGlbVehicleData(id,spec){
  const res=await binary(spec.glb)
  if(!res.ok)throw Error('Vehicle '+id+' unavailable')
  const buf=await res.arrayBuffer()
  const loader=new GLTFLoader()
  const gltf=await loader.parseAsync(buf,asset('./models/'))
  const root=new T.Group()
  root.matrix.copy(WORLD_XFORM)
  root.matrixAutoUpdate=false
  root.add(gltf.scene)
  root.updateMatrixWorld(true)

  const wheelMeshSet=new Set()
  const wheels=[]
  for(const names of WHEEL_NODES){
    let node=null
    for(const name of names){node=gltf.scene.getObjectByName(name);if(node)break}
    const meshes=node?collectMeshes(node):[]
    for(const m of meshes)wheelMeshSet.add(m)
    const tireBox=new T.Box3()
    for(const m of meshes){
      if((m.name||'').includes('Brake'))continue
      const g=bakedGeometry(m)
      g.computeBoundingBox()
      tireBox.union(g.boundingBox)
      g.dispose()
    }
    const center=tireBox.getCenter(new T.Vector3())
    const inv=new T.Matrix4().makeTranslation(-center.x,-center.y,-center.z)
    const parts=meshes.map(m=>({
      name:m.name,
      caliper:(m.name||'').includes('Brake'),
      geometry:bakedGeometry(m,inv),
      material:m.material
    }))
    wheels.push({center,radius:center.y,parts})
  }

  const steerMatrix=new T.Matrix4().compose(
    STEER_PIVOT,
    new T.Quaternion().setFromAxisAngle(new T.Vector3(1,0,0),STEER_TILT),
    new T.Vector3(1,1,1)
  )
  const steerInv=steerMatrix.clone().invert()
  const bodyParts=[],steerParts=[]
  for(const m of collectMeshes(gltf.scene)){
    if(wheelMeshSet.has(m))continue
    if((m.name||'').includes(STEER_NODE_KEY)){
      steerParts.push({name:m.name,geometry:bakedGeometry(m,steerInv),material:m.material})
    }else{
      bodyParts.push({name:m.name,geometry:bakedGeometry(m),material:m.material})
    }
  }

  const rear=.5*(wheels[0].center.z+wheels[1].center.z)
  const front=.5*(wheels[2].center.z+wheels[3].center.z)
  const offset=.5*(Math.abs(wheels[2].center.x)+Math.abs(wheels[3].center.x))
  const radius=.5*(wheels[0].radius+wheels[1].radius)
  const frontRadius=.5*(wheels[2].radius+wheels[3].radius)

  return {
    id,variant:id,label:spec.name,lite:false,glb:true,
    offset,radius,frontRadius,rear,front,tail:2.37,
    wheels,bodyParts,steerParts
  }
}

export class GlbMotor extends T.Group{
  constructor(data,common,colours,paintFn,tint){
    super()
    this.data=data
    this.colours=colours
    this.paintFn=paintFn
    this.params={
      ...common,
      paintRGB:{value:paintFn(tint)},
      coachFinish:{value:new T.Vector4(0,0,0,data.id)},
      surfaceTag:{value:.04},
      coatState:{value:new T.Vector4(.85,.044,.044,.174)},
      sillState:{value:new T.Vector3(.018,.018,0)},
      mirrorLamps:{value:new T.Vector4(1,1,1,1)},
      brake:{value:0},lamps:{value:0},reverse:{value:0},interiorShade:{value:1}
    }
    this.materialMap=new Map()
    this.paintMats=[]
    this.headlightMats=[]
    this.taillightMats=[]
    this.allMats=[]
    const getMat=src=>{
      let m=this.materialMap.get(src)
      if(!m){
        m=cloneMaterial(src)
        this.materialMap.set(src,m)
        this.allMats.push(m)
        const n=m.name||''
        if(n.includes('Carpaint_ROSSO_CORSA'))this.paintMats.push(m)
        if(n.includes('Lights1'))this.headlightMats.push(m)
        if(n.includes('red_glass'))this.taillightMats.push(m)
      }
      return m
    }

    this.shell=new T.Group()
    this.shell.name=data.label
    this.add(this.shell)
    for(const part of data.bodyParts){
      const mesh=new T.Mesh(part.geometry,getMat(part.material))
      mesh.name=part.name
      this.shell.add(mesh)
    }

    const steerCol=new T.Group()
    steerCol.position.copy(STEER_PIVOT)
    steerCol.rotation.x=STEER_TILT
    this.steeringWheel=new T.Group()
    this.steeringWheel.name=data.label+' steering wheel'
    steerCol.add(this.steeringWheel)
    for(const part of data.steerParts){
      const mesh=new T.Mesh(part.geometry,getMat(part.material))
      mesh.name=part.name
      this.steeringWheel.add(mesh)
    }
    this.shell.add(steerCol)

    this.rims=[]
    for(let i=0;i<4;i++){
      const w=data.wheels[i]
      const hub=new T.Group()
      hub.position.copy(w.center)
      hub.rotation.order='YXZ'
      hub.userData={radius:w.radius,rideOffset:0,hubShift:0}
      const spin=new T.Group()
      hub.userData.spinGroup=spin
      hub.add(spin)
      for(const part of w.parts){
        const mesh=new T.Mesh(part.geometry,getMat(part.material))
        mesh.name=part.name
        if(part.caliper)hub.add(mesh)
        else spin.add(mesh)
      }
      this.rims.push(hub)
      this.add(hub)
    }

    this.material=this.paintMats[0]||this.allMats[0]
    this.setPaint(tint)
    this.setEnv(common.probe?.value)
  }
  setEnv(probe){
    if(!probe||this.env===probe)return
    this.env=probe
    for(const m of this.allMats){
      m.envMap=probe
      m.envMapIntensity=(m.name||'').includes('Glass')?1.5:1.15
      m.needsUpdate=true
    }
  }
  setPaint(tint){
    this.params.paintRGB.value.copy(this.paintFn(tint))
    const hex=typeof tint==='string'?tint:this.colours[tint]?.[1]??'#ab1e0a'
    for(const m of this.paintMats)m.color.set(hex)
    this.partnerTint=undefined
  }
  setDesign(order){
    const [livery,clearcoat,rims]=designFor(order)
    this.params.coachFinish.value.set(livery,clearcoat,rims,this.data.id)
    for(const m of this.paintMats){
      m.roughness=clearcoat===1?.36:clearcoat===2?.09:.06
      m.metalness=clearcoat===2?.28:.12
    }
  }
  pose(rollRad,steer,pitch,roll,heave,brake,light,reverse=0,frontRad=rollRad,ride=null,shutter=null,angle=0){
    const turn=ride?Math.tan(steer):0
    const rack=turn*this.data.offset/(this.data.rear-this.data.front)
    for(let i=0;i<4;i++){
      const hub=this.rims[i],u=hub.userData
      if(u.spinGroup)u.spinGroup.rotation.x=i>1?-frontRad:-rollRad
      const contact=ride?.wheels[(i+2)%4]
      u.rideOffset=contact?.travel??0
      hub.position.y=u.radius+u.rideOffset+u.hubShift
      if(i>1)hub.rotation.y=ride?-Math.atan(turn/(1+(i===2?1:-1)*rack)):-steer
    }
    const steerVis=(steer||0)+(angle||0)*.32
    this.steeringWheel.rotation.z=clamp(-steerVis*9.52,-4.43,4.43)
    this.shell.rotation.set(pitch,0,roll)
    this.shell.position.y=heave
    this.params.brake.value=brake
    this.params.lamps.value=light
    this.params.reverse.value=reverse?1:0
    for(const m of this.headlightMats){
      m.emissive.setRGB(1,.96,.88)
      m.emissiveIntensity=.35+light*1.5
    }
    for(const m of this.taillightMats){
      m.emissive.setRGB(1,.05,.02)
      m.emissiveIntensity=.15+light*.35+brake*2.8
    }
  }
  poseTraffic(t,lamps,shutter=false){
    const rear=t.rearWheel==null?t.travel/this.data.radius:t.rearWheel
    const front=t.frontWheel==null?t.travel/this.data.frontRadius:t.frontWheel
    this.pose(rear,t.steer||0,t.pitch||0,t.roll||0,t.heave||0,
      t.brakeLight??t.brake??0,lamps,t.reverseLight,front,t.visualRide??t.ride,shutter?t:null)
  }
}
