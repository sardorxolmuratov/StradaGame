import test from 'node:test'
import assert from 'node:assert/strict'
import {profiles,pixelBudget,screenScale,renderPixelCap} from '../src/fidelity.js'
import {resolutionPlan,nextScale,WorkTimer} from '../src/driving-resolution.js'
import {reflectionBand} from '../src/reflection-band.js'
import {Matrix4} from 'three'
import {readFileSync} from 'node:fs'

test('Adaptive never changes the chosen landscape or photo detail',()=>{
  for(const [i,p] of profiles.entries())for(const w of [530,1080,1920,3900])for(const d of [1,2.4]){
    const h=w*.625,plan=resolutionPlan(p,w,h,d)
    assert(plan.floor<=plan.initial&&plan.initial<=plan.maxScale&&plan.floor>0)
    const open=pixelBudget(i,plan.floor,true,true),moving=pixelBudget(i,plan.floor,false,true)
    assert.equal(open.view,p)
    assert.equal(moving.view,p)
    assert.equal(open.scale,p.scale||1)
    assert.equal(moving.scale,plan.floor)
    assert(open.mirrorScale>=moving.mirrorScale)
    const fixed=pixelBudget(i,plan.floor,false,false)
    assert.equal(fixed.scale,p.scale||1)
    assert.equal(fixed.driving,false)
    assert.equal(moving.driving,true)
    for(const part of [open,moving]){
      const r=screenScale(w,h,d,part.scale,p.pixels)
      assert(w*h*r*r<=p.pixels+2)
    }
  }
})
test('Ultra protects native detail in motion, even with adaptive resolution enabled',()=>{
  for(const [w,h,d] of [[1280,720,1],[1920,1080,1],[1920,1080,2],[3840,2160,1]]){
    const area=w*h*d*d
    const width=(q,scale)=>Math.round(w*screenScale(w,h,d,scale,renderPixelCap(q,false,area)))
    const low=profiles[1],ultra=profiles.at(-1),plan=resolutionPlan(ultra,w,h,d)
    assert(width(ultra,plan.floor)>=w*d)
    assert(width(ultra,plan.floor)>width(low,low.scale))
    if(w===1280)assert.equal(width(ultra,ultra.scale),1920)
  }
})
test('Adaptive measures actual cost and avoids softening during CPU-limited play',()=>{
  const plan=resolutionPlan(profiles[5],1920,1200,1)
  const late={seconds:1,lag:18,steady:35,fast:15},ok={seconds:1,lag:0,steady:60,fast:60}
  const current=(plan.floor+plan.maxScale)/2
  assert.equal(nextScale(current,plan,late,60,8),current)
  assert.equal(nextScale(current,plan,ok,60,13),current)
  assert(nextScale(current,plan,ok,60,9)>current)
  assert(nextScale(current,plan,late,30,18)>=current)
  assert(nextScale(current,plan,late,60,18)<current)
  assert.equal(nextScale(plan.floor,plan,late,60,42),plan.floor)
  assert(nextScale(current,plan,late,60,0)<current)
  assert(nextScale(current,plan,ok,60,0)>current)
})
test('Disjoint, delayed or unavailable hardware queries cannot block the frame',()=>{
  const no=new WorkTimer({getExtension:()=>null})
  assert.equal(no.begin(),false)
  let live=0,stale=false,available=false
  const gl={getExtension:()=>({TIME_ELAPSED_EXT:60}),getParameter:()=>stale,
    QUERY_RESULT_AVAILABLE:11,QUERY_RESULT:12,
    getQueryParameter:(q,k)=>k===11?available:13230000,
    createQuery:()=>({n:++live}),beginQuery(){},endQuery(){},deleteQuery:()=>--live,
    isContextLost:()=>false}
  const tick=()=>{for(let i=0;i<42;i++)if(m.begin())m.end()}
  const m=new WorkTimer(gl)
  tick();assert.equal(live,4);assert.equal(m.cost(),0)
  available=true;tick();assert.equal(live,1);assert.equal(m.cost(),13.23)
  stale=true;tick();assert.equal(m.cost(),0)
  stale=false;tick();assert.equal(m.cost(),13.23)
})
test('Mirror guard band encloses every projected asphalt triangle, including eye crossings',()=>{
  const h=880,m=new Matrix4()
  m.elements[15]=0;m.elements[11]=1
  const band=p=>reflectionBand([{visible:true,userData:{asphalt:new Float32Array(p)}}],m,h)
  assert(band([1,-.314,1,-1,.27,1,0,.1,1])>=Math.ceil(.635*h))
  assert(band([1,-.314,1,-1,.27,1,0,.1,1])<h)
  assert.equal(band([1,.41,1,1,.2,-1,-1,-.6,1]),h)
  assert.equal(band([1,.41,1,1,.003,0,-1,-.6,1]),h)
  assert.equal(band([0,.999,1]),h)
})
test('First-run speed units are imperial, with a saved metric choice restored separately',()=>{
  const main=readFileSync(new URL('../src/main.js',import.meta.url),'utf8')
  assert.match(main,/imperial:true/)
  assert.match(main,/typeof value==='boolean'&&typeof p\[key\]==='boolean'/)
})
