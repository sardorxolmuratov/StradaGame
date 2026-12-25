import * as T from 'three'
import {clamp} from './route.js'
import {makeGrip} from './cockpit-hands.js'

// The UV rectangle of the curved glass is 440 x 180 mm. Paint the static
// scale once per unit change. The dynamic texture is shared across views.
const gold='#ffcc30',white='#f7fbff',red='#ff3421',grey='#b1c0cf'
const cx=440,cy=154,start=.78*Math.PI,sweep=1.44*Math.PI
function panel(){
  const c=document.createElement('canvas')
  c.width=880;c.height=360
  return c.getContext('2d',{alpha:false})
}
function text(c,str,x,y,size,color=white,weight=700){
  c.textAlign='center'
  c.textBaseline='middle'
  c.font=weight+' '+size+'px Arial, sans-serif'
  c.fillStyle=color
  c.fillText(str,x,y)
}
function arc(c,r,a,b,width,color){
  c.beginPath()
  c.arc(cx,cy,r,a,b)
  c.lineWidth=width
  c.strokeStyle=color
  c.stroke()
}
function base(c,imperial){
  const max=imperial?240:360
  const bg=c.createLinearGradient(0,0,0,360)
  bg.addColorStop(0,'#03060c');bg.addColorStop(.6,'#13202b');bg.addColorStop(1,'#060a10')
  c.fillStyle=bg;c.fillRect(0,0,880,360)
  arc(c,112,start,start+sweep,4,'#5f6974')
  arc(c,111,start+sweep*.84,start+sweep,9,red)
  for(let i=0;i<=36;i++){
    const a=start+sweep*i/36,major=i%6===0
    arc(c,major?102:106,a-.009,a+.009,major?16:8,major?white:grey)
    if(major)text(c,Math.round(i*max/36),cx+82*Math.cos(a),cy+82*Math.sin(a),17)
  }
  text(c,imperial?'MPH':'KM/H',cx,219,19,grey)
  text(c,'SF90',184,161,32,white,800)
  text(c,'STRADALE',184,194,17,grey)
  text(c,'RPM',683,165,20,grey)
  for(let i=0;i<3;i++){
    c.fillStyle=['#30d177',white,red][i]
    c.fillRect(142+i*28,216,28,4)
  }
}
function instruments(){
  const fixed=panel(),c=panel()
  const map=new T.CanvasTexture(c.canvas)
  map.flipY=false
  map.minFilter=T.LinearFilter
  map.generateMipmaps=false
  return {map,speed:-1,shift:{value:0},update(s,imperial,seated,showHands,camPos,pose){
    this.onFrame?.(seated,showHands,camPos,pose)
    const speed=Math.round(Math.abs(s.kmh??s.vel*3.6)*(imperial?.621371:1))
    const rpm=Math.round(s.rpm/50)*50,gear=s.gear<0?'R':s.gear||'N'
    this.shift.value=clamp(s.rpm/s.maxRPM,0,1)
    if(this.speed===speed&&this.gear===gear&&this.rpm===rpm&&this.imperial===imperial)return
    if(this.imperial!==imperial)base(fixed,imperial)
    Object.assign(this,{speed,gear,rpm,imperial})
    c.drawImage(fixed.canvas,0,0)
    map.needsUpdate=true
    this.angle=start+sweep*Math.min(1,speed/(imperial?240:360))
    arc(c,111,start,this.angle,6,gold)
    c.save()
    c.translate(cx,cy);c.rotate(this.angle)
    c.beginPath();c.moveTo(48,-5);c.lineTo(117,-1);c.lineTo(117,1);c.lineTo(48,5)
    c.fillStyle=red;c.fill();c.restore()
    text(c,speed,cx,151,54,white,800)
    text(c,gear,cx,262,49,gold,800)
    text(c,rpm,683,211,35,this.shift.value>.9?red:white)
    for(let i=0;i<16;i++){
      c.fillStyle=i>=this.shift.value*16?'#33414c':i>=13?red:gold
      c.fillRect(597+i*11,248,8,12)
    }
  }}
}

// Strada composites in display RGB. Read the source albedo in linear space
// then return it to the same range as the car. Sample the existing cube
// directly so a camera cut never requires building a physical-material PMREM.
const vertexShader=`
varying vec3 normalW,eye,local;
varying vec2 tex;
void main(){
  vec4 p=modelMatrix*vec4(position,1.);
  eye=cameraPosition-p.xyz;
  normalW=mat3(modelMatrix)*normal;
  local=position;
  tex=uv;
  gl_Position=projectionMatrix*viewMatrix*p;
}`
const fragmentShader=`
varying vec3 normalW,eye,local;
varying vec2 tex;
uniform sampler2D albedo,rearView;
uniform samplerCube probe;
uniform vec3 sun,base;
uniform float under,shift,insideCabin;
void main(){
  vec3 n=normalize(normalW),v=normalize(eye);
  if(dot(n,v)<0.)n=-n;
  vec3 r=reflect(-v,n);
  float rim=pow(1.-max(0.,dot(n,v)),3.);
  float edge=pow(max(0.,dot(r,normalize(vec3(.4,.8,-.33)))),14.);
  float sky=.5+.5*n.y;
  float key=max(0.,dot(n,sun));
  vec3 refl=textureLod(probe,r,3.5).rgb;
  #ifdef GLASS
    gl_FragColor=vec4(textureLod(probe,r,1.5).rgb,.18+.46*rim);
  #elif defined(CENTER_MIRROR)
    vec2 mp=tex-.5;
    vec2 mUv=vec2(.5-mp.x*.62,.49-mp.y*.48);
    vec3 liveRear=texture2D(rearView,clamp(mUv,.004,.996)).rgb;
    float border=smoothstep(.475,.498,max(abs(mp.x),abs(mp.y)));
    vec3 glassCol=mix(liveRear*vec3(.92,.95,1.),vec3(.04,.045,.052),border);
    gl_FragColor=vec4(glassCol+textureLod(probe,r,1.0).rgb*(.06+.14*rim),.04);
  #elif defined(MIRROR)
    vec3 skyRefl=textureLod(probe,r,.9).rgb;
    vec3 outsideMirror=mix(vec3(.11,.13,.16),skyRefl,.84)+vec3(.04)*(edge+.5*rim);
    vec2 mp=tex-.5;
    bool leftSide=local.x<0.;
    float mCx=leftSide?.71:.29;
    vec2 mUv=vec2(mCx-mp.x*.34,.48-mp.y*.68)+vec2(-mp.x,-mp.y)*dot(mp,mp)*.02;
    vec3 liveRear=texture2D(rearView,clamp(mUv,.004,.996)).rgb;
    vec3 cabinMirror=mix(liveRear*vec3(.90,.94,.99),skyRefl,.06+.18*rim);
    gl_FragColor=vec4(mix(outsideMirror,cabinMirror,step(.5,insideCabin)),.04);
  #elif defined(BADGE)
    vec3 pigment=pow(texture2D(albedo,tex).rgb,vec3(.4545));
    float badgeLight=(.68+.34*sky+.42*key)*(1.-.38*under);
    vec3 sharpRefl=textureLod(probe,r,1.2).rgb;
    vec3 rgb=pigment*badgeLight+sharpRefl*(.12+.42*rim)+vec3(.9,.95,1.)*edge*.14;
    gl_FragColor=vec4(rgb,.04);
  #elif defined(DISPLAY)
    // Reduce temporal history on changing digits without blurring the dial.
    gl_FragColor=vec4(texture2D(albedo,tex).rgb,.52);
  #elif defined(SHIFT)
    float i=round(local.x/.011)+5.;
    float on=step(.46+i*.05,shift);
    vec3 led=i<6.?vec3(1.,.045,.009):i<9.?vec3(1.,.66,.015):vec3(.32,.72,1.);
    gl_FragColor=vec4(mix(vec3(.07,.08,.09),led*1.12,on),.04+.116*on);
  #else
    vec3 pigment=base;
    #ifdef MAP
      pigment*=pow(texture2D(albedo,tex).rgb,vec3(.4545));
    #endif
    float light=(.56+.32*sky+.32*key)*(1.-.42*under);
    float ao=1.;
    #ifdef CABIN_SPACE
      ao=.58+.42*smoothstep(.22,.86,local.y);
    #endif
    #ifdef PELLE
      vec3 lp=local*340.;
      float peb=sin(lp.x+sin(lp.y*1.37)+cos(lp.z*1.19))*cos(lp.y*1.13+sin(lp.z*1.41-lp.x*.7));
      float micro=sin(local.x*910.+local.y*830.)*cos(local.z*870.-local.x*640.);
      pigment*=.96+.045*(.55*peb+.35*micro);
      vec3 rgb=pigment*light*ao+vec3(.024,.022,.024)*(.35+.65*sky);
      rgb+=pigment*rim*(.16+.10*rim)+refl*(.028+.09*rim*rim);
      rgb+=vec3(.75,.82,.9)*edge*.022*ao;
      gl_FragColor=vec4(rgb,.04);
    #else
      vec3 rgb=pigment*light+vec3(.021,.027,.035)*(.34+sky);
      #ifdef CABIN_SPACE
        rgb*=ao;
        rgb+=vec3(.8,.9,1.)*(edge*.055+.068*rim)*ao;
      #endif
      #ifdef METAL
        float brush=sin(local.x*900.+local.y*120.)*.035;
        vec3 alloy=rgb*.42*(1.+brush);
        #ifdef CABIN_SPACE
          if(local.y<.42&&local.x>.18){
            vec2 g=abs(fract(vec2(local.x*52.,(local.y+local.z*.45)*46.))-.5);
            float hole=1.-smoothstep(.18,.28,length(g));
            alloy*=1.35*(1.-.62*hole);
          }
        #endif
        rgb=alloy+refl*(.18+.36*rim)+vec3(.88,.92,1.)*edge*.14;
      #elif defined(CARBON)
        float twill=sin(1300.*(local.x+local.y)+950.*local.z)*(.6+.4*sin(1300.*(local.x-local.y)));
        rgb*=1.+.075*twill;
        rgb+=refl*(.11+.29*rim);
      #elif defined(NAPPA)
        float grain=sin(local.x*820.+local.z*790.)*cos(local.y*760.);
        rgb*=.97+.035*grain;
        rgb+=refl*(.02+.055*rim);
      #else
        rgb+=refl*(.042+.15*rim);
      #endif
      gl_FragColor=vec4(rgb,.04);
    #endif
  #endif
}`

export function createHandUniforms(car,common,grip){
  const {sf90Hands,shadeDepth,...shared}=common
  const hideValue=typeof document!=='undefined'&&sf90Hands?.makeHide?sf90Hands.makeHide():null
  return {
    ...shared,shadeDepth,...grip.uniforms,
    carInverse:{value:new T.Matrix3()},modelID:{value:0},
    cabinEye:{value:new T.Vector3(-.346,.949,.126)},brakeIndicators:{value:new T.Vector3()},
    paintRGB:car.params.paintRGB,revs:{value:0},rearView:shared.sf90Mirror,
    chronoTime:{value:0},driveLoad:{value:0},lateralG:{value:0},
    rainRate:{value:0},wingRig:{value:[new T.Vector4(),new T.Vector4()]},crashLight:{value:new T.Vector4()},
    hideMap:{value:hideValue},dialAngle:{value:new T.Vector4()},shiftPull:{value:new T.Vector2()},
    controls:{value:new T.Vector4()},clutch:{value:0},
    cabinStep:{value:0},cabinShadow:shadeDepth??{value:null},cabinVP:{value:new T.Matrix4()},
    instruments:{value:null},navigation:{value:null},engraving:{value:null},
  }
}

export function attachSF90(car,data,common){
  const cluster=car.cluster=instruments()
  const column=new T.Group()
  column.position.set(-.3464,.7182,-.3243)
  column.rotation.x=-.3057
  const wheel=car.steeringWheel=new T.Group()
  wheel.name='SF90 • steering'
  column.add(wheel)
  const cabin=car.cabin=new T.Group()
  cabin.add(column)
  car.shell.add(cabin)

  const leatherBase=new T.Color()
  const sellaBase=new T.Color()
  const pipingBase=new T.Color()
  const syncPaint=cluster.syncPaint=()=>{
    const {r,g,b}=car.params.paintRGB.value
    const isRed=r>.36&&r>g*1.85&&r>b*1.85
    const deepRed=isRed&&b>g*1.2
    if(isRed){
      if(deepRed)leatherBase.setRGB(.38,.048,.066)
      else leatherBase.setRGB(.58,.068,.054)
      sellaBase.setRGB(.84,.56,.34)
      pipingBase.setRGB(.66,.085,.065)
    }else{
      leatherBase.setRGB(.062,.066,.074)
      sellaBase.setRGB(.78,.50,.22)
      pipingBase.setRGB(.36,.38,.42)
    }
  }
  syncPaint()

  let hands=null,handMat=null,grip=null
  const m=new T.Matrix4()
  if(common.sf90Hands?.geometry&&common.sf90Hands?.trim){
    grip=makeGrip()
    handMat=new T.ShaderMaterial({uniforms:createHandUniforms(car,common,grip),side:T.DoubleSide,...common.sf90Hands.trim})
    hands=new T.Mesh(common.sf90Hands.geometry,handMat)
    hands.name='SF90 • racing gloves'
    hands.position.set(0,-.002,.028)
    hands.scale.setScalar(.95)
    hands.visible=false
    column.add(hands)
  }
  cluster.onFrame=(seated,showHands,camPos,pose)=>{
    syncPaint()
    if(!hands)return
    hands.visible=!seated&&showHands
    if(hands.visible)grip.pose(0,wheel.rotation.z)
    else grip.release()
    if(pose&&camPos){
      handMat.uniforms.carInverse.value.setFromMatrix4(m.makeRotationFromQuaternion(pose.quaternion)).transpose()
      handMat.uniforms.cabinEye.value.copy(camPos).sub(pose.position).applyMatrix3(handMat.uniforms.carInverse.value)
    }
  }

  data.detail.traverse(obj=>{
    if(!obj.isMesh)return
    const matInfo=obj.material,name=matInfo.name,objName=obj.name
    const glass=objName.startsWith('SF90_RearGlass')
    const wing=objName.startsWith('SF90_Wing')
    const centerMir=objName.startsWith('SF90_CenterMirror')
    const badge=objName.startsWith('SF90_Badge')
    const cap=objName.startsWith('SF90_WheelCap')
    const isCabin=objName.startsWith('SF90_Cabin')
    const isSteer=objName.startsWith('SF90_Steer__')
    const display=name.includes('Telemetry')
    const defines=glass?{GLASS:1}:centerMir?{CENTER_MIRROR:1}:wing?{MIRROR:1}:(badge||cap)?{BADGE:1}:display?{DISPLAY:1}:name.includes('Giallo')?{SHIFT:1}:{}
    if(matInfo.map&&!display)defines.MAP=1
    if(isCabin&&!display)defines.CABIN_SPACE=1
    if(name.includes('Pelle'))defines.PELLE=1
    else if(name.includes('Carbon'))defines.CARBON=1
    else if(name.includes('Nappa'))defines.NAPPA=1
    else if(name.includes('Alluminio')||name.includes('aluminium'))defines.METAL=1

    const baseUniform=name.includes('Pelle')?leatherBase:name.includes('Sella')?sellaBase:name.includes('Rosso piping')?pipingBase:matInfo.color.clone().convertLinearToSRGB()
    const mat=new T.ShaderMaterial({defines,side:T.DoubleSide,vertexShader,fragmentShader,
      uniforms:{albedo:{value:display?cluster.map:matInfo.map},base:{value:baseUniform},
        rearView:common.sf90Mirror,sun:common.sun,under:common.under,probe:common.probe,
        shift:cluster.shift,insideCabin:car.params.insideCabin}})
    if(glass){
      mat.transparent=true
      mat.depthWrite=false
      mat.forceSinglePass=true
      mat.blending=T.CustomBlending
      mat.blendSrc=T.SrcAlphaFactor;mat.blendDst=T.OneMinusSrcAlphaFactor
      mat.blendSrcAlpha=T.ZeroFactor;mat.blendDstAlpha=T.OneFactor
    }
    if(cap){
      for(const rim of car.rims){
        const mesh=new T.Mesh(obj.geometry,mat)
        mesh.name=objName
        mesh.applyMatrix4(obj.matrixWorld)
        rim.add(mesh)
      }
      return
    }
    const mesh=new T.Mesh(obj.geometry,mat)
    mesh.name=objName
    mesh.applyMatrix4(obj.matrixWorld)
    if(glass||wing||badge)car.shell.add(mesh)
    else if(isSteer)wheel.add(mesh)
    else cabin.add(mesh)
  })
}
