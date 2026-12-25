import * as T from 'three'
import {makeGrip} from './cockpit-hands.js'
import {createHandUniforms} from './sf90-cockpit.js'

// Bugatti Veyron Legend Ettore Bugatti steering column axis converted from Blender (-0.3899, 0.4848, 0.7395)
export const VEYRON_PIVOT = new T.Vector3(-.3899, .7395, -.4848)
export const VEYRON_EYE = new T.Vector3(-.3899, .978, .120)
const VEYRON_TILT = -.2754

const vertexShader = /*glsl*/`
varying vec2 vUv;
varying vec3 vNormal;
varying vec3 vLocal;
varying vec3 vWorld;
varying vec3 vViewDir;
void main(){
  vUv = uv;
  vLocal = position;
  vec4 wp = modelMatrix * vec4(position, 1.);
  vWorld = wp.xyz;
  vViewDir = cameraPosition - wp.xyz;
  vNormal = normalize(mat3(modelMatrix) * normal);
  gl_Position = projectionMatrix * viewMatrix * wp;
}
`

const fragmentShader = /*glsl*/`
uniform sampler2D albedo;
uniform sampler2D rearView;
uniform sampler2D ebCrest;
uniform vec3 base;
uniform vec3 sun;
uniform float under;
uniform samplerCube probe;
uniform vec4 shift; // x: rpmNorm, y: speedNorm, z: throttle, w: redlinePulse
uniform float insideCabin;
varying vec2 vUv;
varying vec3 vNormal;
varying vec3 vLocal;
varying vec3 vWorld;
varying vec3 vViewDir;

void main(){
  vec3 N = normalize(vNormal);
  vec3 V = normalize(vViewDir);
  if(dot(N, V) < 0.) N = -N;
  vec3 L = normalize(sun + vec3(0., .35, .15));
  float ndl = max(dot(N, L), 0.);
  float ndv = max(dot(N, V), .001);
  vec3 H = normalize(L + V);
  float ndh = max(dot(N, H), 0.);
  float rim = pow(1. - ndv, 3.);
  float sky = .5 + .5 * N.y;

#ifdef DISPLAY
  vec3 d = texture2D(albedo, vUv).rgb;
  float boost = 1.06 + .16 * shift.y;
  gl_FragColor = vec4(d * boost, .52);
  return;
#endif

#ifdef CBAR
  float rpm = clamp(shift.x, 0., 1.);
  float spd = clamp(shift.y, 0., 1.);
  float thr = clamp(shift.z, 0., 1.);
  float red = shift.w;
  vec3 ice = vec3(.72, .90, 1.0);
  vec3 cobalt = vec3(.24, .62, 1.0);
  vec3 alert = vec3(1.0, .22, .06);
  vec3 glow = mix(ice, cobalt, smoothstep(.25, .85, max(rpm, spd)));
  glow = mix(glow, alert, red);
  float gain = mix(.62, 1.65, clamp(rpm * .65 + spd * .35 + thr * .25, 0., 1.)) + red * .65;
  gl_FragColor = vec4(glow * gain, .08 + .08 * max(rpm, red));
  return;
#endif

#ifdef HAZARD_RED
  gl_FragColor = vec4(vec3(.92, .08, .05) * (.85 + .35 * ndl), .04);
  return;
#endif

#ifdef CENTER_MIRROR
  vec2 mp = (vUv - .5) * 2.;
  vec3 mir = texture2D(rearView, clamp(vec2(.5, .485) - mp * vec2(.404, .347), .004, .996)).rgb;
  float edge = smoothstep(.95, 1.0, length(mp));
  vec3 glassCol = mix(mir * vec3(.92, .95, 1.) + vec3(.02, .03, .04), vec3(.05, .055, .065), edge * .45);
  gl_FragColor = vec4(glassCol + textureLod(probe, reflect(-V, N), 1.0).rgb * (.05 + .12 * rim), .04);
  return;
#endif

#ifdef MIRROR
  vec2 uvM = clamp(vec2(vLocal.x < 0. ? .667 : .333, .48) - (vUv - .5) * vec2(.36, .735), .004, .996);
  vec3 mir = texture2D(rearView, uvM).rgb;
  vec3 skyRefl = textureLod(probe, reflect(-V, N), .9).rgb;
  gl_FragColor = vec4(mix(skyRefl * .9, mix(mir * .94, skyRefl, .04 + rim * .12), step(.5, insideCabin)), .04);
  return;
#endif

#ifdef BADGE
  vec2 bUv = clamp((vLocal.xy / vec2(.067, .040)) + .5, 0., 1.);
  vec4 b = texture2D(ebCrest, vec2(bUv.x, 1. - bUv.y));
  vec3 reflB = textureLod(probe, reflect(-V, N), 1.2).rgb;
  vec3 badgeCol = mix(vec3(.24, .13, .06), b.rgb, b.a);
  float lightB = (.68 + .32 * sky + .40 * ndl) * (1. - .35 * under);
  vec3 colB = badgeCol * lightB + reflB * (.10 + .34 * rim) + vec3(.95, .97, 1.) * pow(ndh, 52.) * .42;
  gl_FragColor = vec4(colB, .04);
  return;
#endif

  vec3 c = base;
#ifdef MAP
  vec3 t = texture2D(albedo, vUv).rgb;
  #ifdef PELLE
    float l = dot(t, vec3(.299, .587, .114));
    c = mix(base * .76, base * 1.14, smoothstep(.08, .70, l));
  #elif defined(NAPPA)
    c = mix(base * .82, t * .38, .40);
  #else
    c = t;
  #endif
#endif

  float rough = .54;
  float metal = .0;

#ifdef PELLE
  vec3 lp = vLocal * 340.;
  float peb = sin(lp.x + sin(lp.y * 1.37) + cos(lp.z * 1.19)) * cos(lp.y * 1.13 + sin(lp.z * 1.41 - lp.x * .7));
  float micro = sin(vLocal.x * 910. + vLocal.y * 830.) * cos(vLocal.z * 870. - vLocal.x * 640.);
  c *= .965 + .042 * (.55 * peb + .35 * micro);
  rough = .56;
#elif defined(NAPPA)
  float grain = sin(vLocal.x * 780. + vLocal.z * 740.) * cos(vLocal.y * 710.);
  c *= .97 + .035 * grain;
  rough = .56;
#elif defined(CARBON)
  float twill = sin(1250. * (vLocal.x + vLocal.y) + 920. * vLocal.z) * (.6 + .4 * sin(1250. * (vLocal.x - vLocal.y)));
  c = mix(vec3(.028, .032, .040), vec3(.065, .072, .084), .5 + .5 * twill);
  rough = .24;
  metal = .24;
#elif defined(METAL)
  float brush = sin(vLocal.x * 850. + vLocal.y * 140.) * .03;
  c = vec3(.58, .61, .65) * (1. + brush);
  rough = .22;
  metal = .88;
#elif defined(BLUE_BTN)
  float glowB = .35 + .55 * smoothstep(.2, .8, shift.x);
  c = vec3(.05, .30, .92) * (1.0 + glowB * .45);
  rough = .20;
  metal = .22;
#endif

  vec3 envUp = textureLod(probe, reflect(-V, N), 1.4 + rough * 5.).rgb;
  vec3 diff = c * (.58 + .26 * sky + .32 * ndl + .12 * envUp) * (1. - .42 * under);
  float sp = pow(ndh, mix(14., 88., 1. - rough)) * mix(.06, .75, 1. - rough);
  float fr = rim * mix(.04, .34, metal + (1. - rough) * .30);
  vec3 lit = mix(diff, diff * .34 + envUp * c * .95, metal * .74) + vec3(.94, .96, 1.) * (sp + fr);

  float cabBounce = smoothstep(.0, 1., shift.x) * .045 + .012;
  lit += vec3(.32, .68, 1.0) * cabBounce * (1. - metal * .55) * insideCabin;

  gl_FragColor = vec4(lit, .04);
}
`

function makeEBCrestTexture() {
  const cv = document.createElement('canvas')
  cv.width = 256
  cv.height = 160
  const ctx = cv.getContext('2d')
  ctx.clearRect(0, 0, 256, 160)

  ctx.save()
  ctx.translate(128, 80)
  ctx.fillStyle = '#dfe4ea'
  ctx.beginPath()
  ctx.ellipse(0, 0, 120, 72, 0, 0, Math.PI * 2)
  ctx.fill()

  const grad = ctx.createRadialGradient(-24, -22, 12, 0, 0, 118)
  grad.addColorStop(0, '#dc1f26')
  grad.addColorStop(0.7, '#b50c12')
  grad.addColorStop(1, '#6f0508')
  ctx.fillStyle = grad
  ctx.beginPath()
  ctx.ellipse(0, 0, 108, 61, 0, 0, Math.PI * 2)
  ctx.fill()

  ctx.fillStyle = '#f5f6f8'
  for (let i = 0; i < 42; i++) {
    const a = (i / 42) * Math.PI * 2
    ctx.beginPath()
    ctx.arc(Math.cos(a) * 100, Math.sin(a) * 53, 2.5, 0, Math.PI * 2)
    ctx.fill()
  }

  ctx.fillStyle = '#0e0e10'
  ctx.font = 'bold 54px Georgia, serif'
  ctx.textAlign = 'center'
  ctx.textBaseline = 'middle'
  ctx.fillText('EB', 2, 4)
  ctx.fillStyle = '#f4f6f9'
  ctx.fillText('EB', 0, 2)

  ctx.font = 'bold 14px "Helvetica Neue", Arial, sans-serif'
  ctx.fillStyle = '#ffffff'
  ctx.fillText('BUGATTI', 0, 38)
  ctx.restore()

  const tex = new T.CanvasTexture(cv)
  tex.colorSpace = T.SRGBColorSpace
  tex.flipY = false
  tex.needsUpdate = true
  return tex
}

// Authentic Bugatti Veyron 16.4 / Grand Sport Vitesse static dial plate:
// Full-bleed edge-to-edge fill (NO black ring gap inside chrome bezel!) with obsidian-anthracite metallic guilloche,
// silver-platinum outer chapter ring, crisp ticks & numerals!
function drawVeyronDialPlate(ctx, cx, cy, r, opts) {
  const {min = 0, max = 8, start = Math.PI * 0.75, sweep = Math.PI * 1.5, step = 1, minor = 5, unit = '', brand = '', redFrom = 0.85, lcd = false, compact = false} = opts
  ctx.save()
  ctx.translate(cx, cy)

  // Edge-to-edge obsidian anthracite metallic dial face (fills 100% of UV disc!)
  const bg = ctx.createRadialGradient(0, -r * 0.12, r * 0.08, 0, 0, r)
  bg.addColorStop(0, '#22272f')
  bg.addColorStop(0.55, '#12161c')
  bg.addColorStop(0.88, '#171c24')
  bg.addColorStop(1, '#262d36')
  ctx.fillStyle = bg
  ctx.beginPath()
  ctx.arc(0, 0, r, 0, Math.PI * 2)
  ctx.fill()

  // Signature Bugatti Veyron silver-platinum outer perimeter chapter ring flush to metal bezel
  ctx.strokeStyle = '#9aa6b4'
  ctx.lineWidth = Math.max(2, r * 0.025)
  ctx.beginPath()
  ctx.arc(0, 0, r * 0.96, 0, Math.PI * 2)
  ctx.stroke()

  ctx.strokeStyle = '#475364'
  ctx.lineWidth = Math.max(1.2, r * 0.015)
  ctx.beginPath()
  ctx.arc(0, 0, r * 0.77, 0, Math.PI * 2)
  ctx.stroke()

  // Redline warning arc (RPM / Oil temp)
  if (redFrom < 1) {
    ctx.strokeStyle = '#df261e'
    ctx.lineWidth = Math.max(5, r * 0.055)
    ctx.beginPath()
    ctx.arc(0, 0, r * 0.87, start + sweep * redFrom, start + sweep)
    ctx.stroke()
  }

  // Crisp Bugatti silver-white tick marks + numerals
  const majors = Math.round((max - min) / step)
  for (let i = 0; i <= majors * minor; i++) {
    const t = i / (majors * minor)
    const a = start + sweep * t
    const isMaj = i % minor === 0
    const r0 = r * (isMaj ? 0.74 : 0.81)
    const r1 = r * 0.91
    ctx.strokeStyle = t >= redFrom ? '#ff3a2d' : (isMaj ? '#f4f7fb' : '#96a2b0')
    ctx.lineWidth = isMaj ? Math.max(2.6, r * 0.026) : Math.max(1.1, r * 0.012)
    ctx.beginPath()
    ctx.moveTo(Math.cos(a) * r0, Math.sin(a) * r0)
    ctx.lineTo(Math.cos(a) * r1, Math.sin(a) * r1)
    ctx.stroke()

    if (isMaj) {
      const val = Math.round(min + (i / minor) * step)
      const rt = r * (compact ? 0.56 : 0.60)
      ctx.fillStyle = t >= redFrom ? '#ff5548' : '#f2f5f9'
      const fs = compact ? Math.round(r * 0.16) : (majors > 12 ? Math.round(r * 0.11) : Math.round(r * 0.145))
      ctx.font = `bold ${fs}px "Helvetica Neue", Arial, sans-serif`
      ctx.textAlign = 'center'
      ctx.textBaseline = 'middle'
      ctx.fillText(String(val), Math.cos(a) * rt, Math.sin(a) * rt)
    }
  }

  if (brand) {
    ctx.fillStyle = '#c8d2de'
    ctx.font = `bold ${Math.round(r * 0.10)}px Georgia, serif`
    ctx.textAlign = 'center'
    ctx.fillText(brand, 0, -r * 0.34)
  }
  ctx.fillStyle = '#b4c0cf'
  ctx.font = `600 ${Math.round(r * (compact ? 0.135 : 0.105))}px "Helvetica Neue", Arial, sans-serif`
  ctx.textAlign = 'center'
  ctx.fillText(unit, 0, compact ? -r * 0.16 : -r * 0.21)

  // Signature small Bugatti digital LCD inset at 6 o'clock on central tachometer
  if (lcd) {
    ctx.fillStyle = '#090d14'
    ctx.fillRect(-r * 0.27, r * 0.29, r * 0.54, r * 0.25)
    ctx.strokeStyle = '#6c7989'
    ctx.lineWidth = 2
    ctx.strokeRect(-r * 0.27, r * 0.29, r * 0.54, r * 0.25)
  }
  ctx.restore()
}

function drawVeyronDialDynamic(ctx, cx, cy, r, opts) {
  const {min = 0, max = 8, val = 0, start = Math.PI * 0.75, sweep = Math.PI * 1.5, redFrom = 0.85, lcdText = '', sub = ''} = opts
  const frac = Math.max(0, Math.min(1, (val - min) / (max - min)))
  ctx.save()
  ctx.translate(cx, cy)

  if (lcdText) {
    ctx.fillStyle = '#090d14'
    ctx.fillRect(-r * 0.25, r * 0.31, r * 0.50, r * 0.21)
    ctx.fillStyle = '#e8f1fa'
    ctx.font = `bold ${Math.round(r * 0.145)}px "Helvetica Neue", Arial, sans-serif`
    ctx.textAlign = 'center'
    ctx.textBaseline = 'middle'
    ctx.fillText(lcdText, 0, r * 0.42)
  } else if (sub) {
    ctx.fillStyle = '#e6edf6'
    ctx.font = `bold ${Math.round(r * 0.165)}px "Helvetica Neue", Arial, sans-serif`
    ctx.textAlign = 'center'
    ctx.textBaseline = 'middle'
    ctx.fillText(sub, 0, r * 0.36)
  }

  // Luminous Bugatti Crimson-Orange needle
  const na = start + sweep * frac
  ctx.save()
  ctx.rotate(na)
  ctx.fillStyle = frac >= redFrom ? '#ff2c1e' : '#ef3b28'
  ctx.beginPath()
  ctx.moveTo(-r * 0.17, -r * 0.030)
  ctx.lineTo(r * 0.84, 0)
  ctx.lineTo(-r * 0.17, r * 0.030)
  ctx.closePath()
  ctx.fill()
  ctx.fillStyle = '#fff3f0'
  ctx.fillRect(r * 0.06, -r * 0.008, r * 0.72, r * 0.016)
  ctx.restore()

  // Machined aluminum center needle hub cap
  ctx.fillStyle = '#d3dbe4'
  ctx.beginPath()
  ctx.arc(0, 0, r * 0.11, 0, Math.PI * 2)
  ctx.fill()
  ctx.fillStyle = '#1b212a'
  ctx.beginPath()
  ctx.arc(0, 0, r * 0.06, 0, Math.PI * 2)
  ctx.fill()
  ctx.restore()
}

function buildStaticPlates(ctx, imperial) {
  // Warm dark anthracitic background matching dial edges so ZERO seam appears
  ctx.fillStyle = '#161b22'
  ctx.fillRect(0, 0, 1024, 512)

  // Power 0..1200 PS (left Bugatti signature dial) -> fills full 126px cell radius!
  drawVeyronDialPlate(ctx, 170, 128, 126, {
    min: 0, max: 1200, step: 200, minor: 4,
    unit: 'POWER · PS', brand: 'VEYRON 16.4', redFrom: 0.92,
  })
  // Main Tachometer 0..8 x 1000 RPM (center big dial with LCD gear/speed inset)
  drawVeyronDialPlate(ctx, 512, 128, 126, {
    min: 0, max: 8, step: 1, minor: 5,
    unit: '1/MIN ×1000', brand: 'BUGATTI', redFrom: 0.875, lcd: true,
  })
  // Speedometer 0..420 km/h (step 60 -> exact 7 majors 0..420 with 20 km/h subticks) or 0..260 mph (step 20)
  drawVeyronDialPlate(ctx, 854, 128, 126, {
    min: 0, max: imperial ? 260 : 420,
    step: imperial ? 20 : 60, minor: imperial ? 2 : 3,
    unit: imperial ? 'MPH' : 'KM/H', brand: 'VITESSE', redFrom: 0.95,
  })

  // Top-left Oil Temp & Top-right Fuel Level (compact readable scales filling full cell)
  drawVeyronDialPlate(ctx, 128, 384, 124, {
    min: 50, max: 150, step: 50, minor: 5, unit: '°C', compact: true, redFrom: 0.80,
  })
  drawVeyronDialPlate(ctx, 384, 384, 124, {
    min: 0, max: 100, step: 50, minor: 4, unit: 'FUEL', compact: true, redFrom: 0.99,
  })

  // Center Console Luxury Parmigiani-style Analog Clock (full-bleed r=124)
  ctx.save()
  ctx.translate(640, 384)
  const cbg = ctx.createRadialGradient(0, -16, 8, 0, 0, 124)
  cbg.addColorStop(0, '#222830')
  cbg.addColorStop(0.85, '#12161c')
  cbg.addColorStop(1, '#272d37')
  ctx.fillStyle = cbg
  ctx.beginPath()
  ctx.arc(0, 0, 124, 0, Math.PI * 2)
  ctx.fill()
  ctx.strokeStyle = '#aeb9c7'
  ctx.lineWidth = 4
  ctx.beginPath()
  ctx.arc(0, 0, 118, 0, Math.PI * 2)
  ctx.stroke()
  for (let i = 0; i < 12; i++) {
    const a = (i / 12) * Math.PI * 2 - Math.PI / 2
    ctx.strokeStyle = '#eef3f9'
    ctx.lineWidth = i % 3 === 0 ? 5 : 2.5
    ctx.beginPath()
    ctx.moveTo(Math.cos(a) * 90, Math.sin(a) * 90)
    ctx.lineTo(Math.cos(a) * 109, Math.sin(a) * 109)
    ctx.stroke()
  }
  ctx.fillStyle = '#d4dde8'
  ctx.font = 'bold 18px Georgia, serif'
  ctx.textAlign = 'center'
  ctx.fillText('EB', 0, -50)
  ctx.fillStyle = '#9aa6b4'
  ctx.font = '600 10px "Helvetica Neue", Arial, sans-serif'
  ctx.fillText('PARMIGIANI', 0, 52)
  ctx.restore()
}

function instruments() {
  const fixed = document.createElement('canvas')
  fixed.width = 1024; fixed.height = 512
  const fctx = fixed.getContext('2d', {alpha: false})

  const cv = document.createElement('canvas')
  cv.width = 1024; cv.height = 512
  const ctx = cv.getContext('2d', {alpha: false})

  const map = new T.CanvasTexture(cv)
  map.generateMipmaps = false
  map.flipY = false
  map.minFilter = T.LinearFilter
  map.magFilter = T.LinearFilter

  const shift = {value: new T.Vector4(0.12, 0, 0, 0)}
  const api = {map, shift, update, onFrame: null, syncPaint: () => {}}
  let lastT = -1, lastImp = null, lastKey = ''

  function update(s, imperial = false, seated = false, showHands = true, camPos = null, pose = null) {
    if (api.onFrame) api.onFrame(seated, showHands, camPos, pose)

    const rpm = Math.max(0, Math.min(8000, s.rpm || 900))
    const kmh = Math.max(0, Math.abs(s.vel || 0) * 3.6)
    const speedVal = imperial ? Math.min(260, kmh * 0.621371) : Math.min(420, kmh)
    const gear = s.gear === 0 ? 'N' : s.gear < 0 ? 'R' : String(s.gear)
    const thr = Math.max(0, Math.min(1, s.throttle || 0))
    const ps = Math.round(Math.min(1200, Math.max(12, (rpm / 7200) * (160 + thr * 1040))))
    const rpmNorm = Math.min(1, rpm / 7200)
    const spdNorm = Math.min(1, kmh / 407)
    const now = performance.now()
    const redPulse = rpm > 6500 ? (0.5 + 0.5 * Math.sin(now * 0.025)) * Math.min(1, (rpm - 6500) / 700) : 0
    shift.value.set(rpmNorm, spdNorm, thr, redPulse)

    const dNow = new Date()
    const sec = dNow.getSeconds()
    const key = `${Math.round(rpm / 40)}_${Math.round(speedVal)}_${gear}_${Math.round(ps / 15)}_${sec}_${imperial ? 1 : 0}`
    if (key === lastKey || (now - lastT < 40)) return
    lastT = now
    lastKey = key

    if (lastImp !== imperial) {
      buildStaticPlates(fctx, imperial)
      lastImp = imperial
    }
    ctx.drawImage(fixed, 0, 0)

    drawVeyronDialDynamic(ctx, 170, 128, 126, {min: 0, max: 1200, val: ps, sub: `${ps}`, redFrom: 0.92})
    drawVeyronDialDynamic(ctx, 512, 128, 126, {
      min: 0, max: 8, val: rpm / 1000,
      lcdText: `${gear}  ${Math.round(speedVal)}`, redFrom: 0.875,
    })
    drawVeyronDialDynamic(ctx, 854, 128, 126, {
      min: 0, max: imperial ? 260 : 420, val: speedVal, sub: `${Math.round(speedVal)}`, redFrom: 0.95,
    })

    const oilT = 84 + Math.min(46, kmh * 0.12 + rpmNorm * 16)
    drawVeyronDialDynamic(ctx, 128, 384, 124, {min: 50, max: 150, val: oilT, redFrom: 0.80})
    drawVeyronDialDynamic(ctx, 384, 384, 124, {min: 0, max: 100, val: 78 - spdNorm * 12, redFrom: 0.99})

    // Analog Console Clock hands
    const mins = dNow.getMinutes() + sec / 60
    const hrs = (dNow.getHours() % 12) + mins / 60
    ctx.save()
    ctx.translate(640, 384)
    const drawHand = (ang, len, w, col) => {
      ctx.strokeStyle = col; ctx.lineWidth = w; ctx.lineCap = 'round'
      ctx.beginPath(); ctx.moveTo(0, 0); ctx.lineTo(Math.cos(ang) * len, Math.sin(ang) * len); ctx.stroke()
    }
    drawHand((hrs / 12) * Math.PI * 2 - Math.PI / 2, 54, 6.5, '#eef3f9')
    drawHand((mins / 60) * Math.PI * 2 - Math.PI / 2, 82, 4.5, '#eef3f9')
    drawHand((sec / 60) * Math.PI * 2 - Math.PI / 2, 94, 2.2, '#ef3424')
    ctx.fillStyle = '#d3dbe4'
    ctx.beginPath(); ctx.arc(0, 0, 8, 0, Math.PI * 2); ctx.fill()
    ctx.restore()

    map.needsUpdate = true
  }

  return api
}

export function attachVeyron(car, data, common) {
  const cluster = car.cluster = instruments()
  const ebCrest = makeEBCrestTexture()

  const column = new T.Group()
  column.name = 'Veyron • steering column'
  column.position.copy(VEYRON_PIVOT)
  column.rotation.x = VEYRON_TILT

  const wheel = car.steeringWheel = new T.Group()
  wheel.name = 'Veyron • steering wheel'
  column.add(wheel)

  const cabin = car.cabin = new T.Group()
  cabin.name = 'Veyron • cabin'
  cabin.add(column)
  car.shell.add(cabin)

  const leatherBase = new T.Color().setRGB(.76, .435, .210)
  const nappaBase = new T.Color().setRGB(.055, .052, .056)

  let hands = null, handMat = null, grip = null
  const m4 = new T.Matrix4()
  if (common.sf90Hands?.geometry && common.sf90Hands?.trim) {
    grip = makeGrip()
    handMat = new T.ShaderMaterial({uniforms: createHandUniforms(car, common, grip), side: T.DoubleSide, ...common.sf90Hands.trim})
    hands = new T.Mesh(common.sf90Hands.geometry, handMat)
    hands.name = 'Veyron • racing gloves'
    hands.position.set(0, 0, -.016)
    hands.scale.setScalar(.96)
    hands.visible = false
    column.add(hands)
  }

  cluster.onFrame = (seated, showHands, camPos, pose) => {
    if (!hands) return
    hands.visible = !seated && showHands
    if (hands.visible) grip.pose(4, wheel.rotation.z)
    else grip.release()
    if (pose && camPos) {
      handMat.uniforms.carInverse.value.setFromMatrix4(m4.makeRotationFromQuaternion(pose.quaternion)).transpose()
      handMat.uniforms.cabinEye.value.copy(camPos).sub(pose.position).applyMatrix3(handMat.uniforms.carInverse.value)
    }
  }

  data.detail.updateMatrixWorld(true)
  data.detail.traverse(obj => {
    if (!obj.isMesh) return
    const matInfo = obj.material
    const name = matInfo?.name || ''
    const objName = obj.name || ''
    const wing = objName.startsWith('Veyron_Wing')
    const centerMir = objName.startsWith('Veyron_CenterMirror')
    const isBadge = name.includes('Badge') && objName.startsWith('Veyron_Steer') && !name.includes('Hub') && !objName.includes('Collar')
    const isHubSkip = objName.includes('BadgeHub')
    if (isHubSkip) return
    const isSteer = objName.startsWith('Veyron_Steer__')
    const display = name.includes('Telemetry')
    const cbar = name.includes('ShiftCBar')
    const blueBtn = name.includes('ButtonBlue')
    const hazRed = objName.includes('HazardRed')

    const defines = centerMir ? {CENTER_MIRROR: 1}
      : wing ? {MIRROR: 1}
      : isBadge ? {BADGE: 1}
      : display ? {DISPLAY: 1}
      : cbar ? {CBAR: 1}
      : hazRed ? {HAZARD_RED: 1}
      : {}
    if (isSteer) defines.STEER = 1
    if (matInfo.map && !display && !cbar && !isBadge && !hazRed) defines.MAP = 1
    if (name.includes('Pelle') || objName.includes('HubPad')) defines.PELLE = 1
    else if (name.includes('Carbon')) defines.CARBON = 1
    else if (name.includes('Nappa') || objName.includes('MirrorRim') || objName.includes('ConsoleCaps')) defines.NAPPA = 1
    else if (name.includes('Alluminio') || objName.includes('ButtonRing') || objName.includes('BadgeCollar')) defines.METAL = 1
    else if (blueBtn) defines.BLUE_BTN = 1

    const baseUniform = (name.includes('Pelle') || objName.includes('HubPad'))
      ? leatherBase
      : (name.includes('Nappa') || objName.includes('MirrorRim') || objName.includes('ConsoleCaps'))
        ? nappaBase
        : (matInfo.color ? matInfo.color.clone().convertLinearToSRGB() : new T.Color(0.5, 0.5, 0.5))

    const mat = new T.ShaderMaterial({
      defines,
      side: isBadge ? T.FrontSide : T.DoubleSide,
      polygonOffset: isBadge,
      polygonOffsetFactor: isBadge ? -2 : 0,
      polygonOffsetUnits: isBadge ? -2 : 0,
      vertexShader,
      fragmentShader,
      uniforms: {
        albedo: {value: display ? cluster.map : (matInfo.map || null)},
        ebCrest: {value: ebCrest},
        base: {value: baseUniform},
        rearView: common.sf90Mirror,
        sun: common.sun,
        under: common.under,
        probe: common.probe,
        shift: cluster.shift,
        insideCabin: car.params.insideCabin,
      },
    })

    const mesh = new T.Mesh(obj.geometry, mat)
    mesh.name = objName
    if (isSteer) {
      wheel.add(mesh)
    } else if (wing) {
      mesh.applyMatrix4(obj.matrixWorld)
      car.shell.add(mesh)
    } else {
      mesh.applyMatrix4(obj.matrixWorld)
      cabin.add(mesh)
    }
  })
}
