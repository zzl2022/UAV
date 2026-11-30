import * as THREE from 'three';
import {createStreetFog} from './scene-street-fog.js';
import {weatherFrameShader} from './scene-weather-frame.js';

const cloudVertexShader = `
out vec3 vWorld;
void main() {
  vec4 world = modelMatrix * vec4(position, 1.0);
  vWorld = world.xyz;
  gl_Position = projectionMatrix * viewMatrix * world;
}`;

const cloudFragmentShader = `
precision highp sampler3D;
in vec3 vWorld;
out vec4 outColor;
#define gl_FragColor outColor
uniform sampler3D noiseVolume;
uniform vec3 center, halfSize;
uniform vec2 drift;
uniform float rain;
${weatherFrameShader}

float densityAt(vec3 p) {
  vec3 local = p - center;
  float h = .5 + .5 * local.y / halfSize.y;
  float envelope = smoothstep(0.0, .23, h) * (1.0 - smoothstep(.45, 1.0, h));
  envelope *= 1.0 - smoothstep(.52, 1.0, length(local.xz / halfSize.xz));
  envelope *= weatherEdge(p.xz);
  if (envelope <= .001) return 0.0;

  vec3 uv = (local - vec3(drift.x, 0.0, drift.y)) / vec3(6900.0, 1900.0, 5600.0);
  float body = texture(noiseVolume, uv + vec3(.38, .19, .61)).r;
  return smoothstep(.475 - .02 * rain, .71, body) * envelope;
}

void main() {
  if (weatherFrame.w <= 0.0) discard;
  vec3 ray = normalize(vWorld - cameraPosition);
  vec3 safeRay = mix(vec3(1e-6), ray, step(vec3(1e-6), abs(ray)));
  vec3 lower = center - halfSize, upper = center + halfSize;
  lower.xz = max(lower.xz, weatherFrame.xz - weatherFrame.w);
  upper.xz = min(upper.xz, weatherFrame.xz + weatherFrame.w);
  if (any(greaterThanEqual(lower, upper))) discard;
  vec3 a = (lower - cameraPosition) / safeRay;
  vec3 b = (upper - cameraPosition) / safeRay;
  vec3 lo = min(a, b), hi = max(a, b);
  float entry = max(0.0, max(lo.x, max(lo.y, lo.z)));
  float exit = min(min(hi.x, min(hi.y, hi.z)), entry + halfSize.y * 14.0);
  if (exit <= entry) discard;

  const int samples = 24;
  float stride = (exit - entry) / float(samples);
  vec4 sum = vec4(0.0);
  for (int i = 0; i < samples; ++i) {
    vec3 p = cameraPosition + ray * (entry + (float(i) + .5) * stride);
    float density = densityAt(p);
    if (density <= .004) continue;

    float shadow = densityAt(p + vec3(-155.0, 155.0, 70.0));
    float h = .5 + .5 * (p.y - center.y) / halfSize.y;
    float light = clamp(.23 + .48 * h + 1.12 * (density - shadow), .08, 1.0);
    vec3 shade = mix(vec3(.058, .081, .12), vec3(.73, .77, .82), light);
    shade *= 1.0 - .29 * rain;
    float opacity = 1.0 - exp(-density * stride * .0055);
    float weight = (1.0 - sum.a) * opacity;
    sum += vec4(shade * weight, weight);
    if (sum.a > .94) break;
  }
  if (sum.a < .005) discard;
  gl_FragColor = vec4(sum.rgb / sum.a, sum.a * (.84 - .13 * rain));
  #include <colorspace_fragment>
}`;

const mistVertexShader = `
attribute vec3 puffCenter;
attribute vec2 puffSize;
attribute float puffPhase;
uniform vec2 drift;
uniform float elapsed;
varying vec2 vUv;
varying float phase, distanceFade;
varying vec2 mistWorld;
void main() {
  vUv = uv;
  phase = puffPhase;
  vec2 sway = vec2(sin(phase + elapsed * .39), cos(phase + elapsed * .27)) * 42.0;
  vec3 center = puffCenter + vec3(sway.x + drift.x, 0.0, sway.y + drift.y);
  vec4 viewPosition = modelViewMatrix * vec4(center, 1.0);
  distanceFade = smoothstep(18.0, 155.0, -viewPosition.z);
  vec2 offset = position.xy * puffSize;
  viewPosition.xy += offset;
  mistWorld = (center + transpose(mat3(viewMatrix)) * vec3(offset, 0.0)).xz;
  gl_Position = projectionMatrix * viewPosition;
}`;

const mistFragmentShader = `
precision highp sampler3D;
uniform sampler3D noiseVolume;
uniform float strength, elapsed;
varying vec2 vUv;
varying float phase, distanceFade;
varying vec2 mistWorld;
${weatherFrameShader}
void main() {
  float mapMask = weatherEdge(mistWorld);
  if (mapMask <= 0.0) discard;
  float edge = 1.0 - smoothstep(.06, .5, length(vUv - .5));
  float billow = texture(noiseVolume, vec3(vUv * .43 - elapsed * vec2(.016, .006), phase * .137)).r;
  float grain = texture(noiseVolume, vec3(vUv * 2.5, phase * .31 - elapsed * .007)).r;
  float density = smoothstep(.25, .72, billow + (grain - .5) * .37);
  gl_FragColor = vec4(.48, .56, .61, edge * density * strength * distanceFade * .50 * mapMask);
  #include <colorspace_fragment>
}`;

function seededRandom(seed) {
  return () => {
    seed = (Math.imul(1664525, seed) + 1013904223) >>> 0;
    return seed / 4294967296;
  };
}

function createNoiseVolume() {
  const size = 64;
  const field = new Float32Array(size ** 3);
  const random = seededRandom(14227);
  for (const [cells, weight] of [[4, .50], [8, .27], [16, .15], [32, .08]]) {
    const lattice = Float32Array.from({length: cells ** 3}, random);
    const axis = Array.from({length: size}, (_, i) => {
      const position = i * cells / size;
      const low = Math.floor(position), f = position - low;
      return [low, (low + 1) % cells, f * f * (3 - 2 * f)];
    });
    const at = (x, y, z) => lattice[(z * cells + y) * cells + x];
    const lerp = THREE.MathUtils.lerp;
    let index = 0;
    for (const [z0, z1, fz] of axis) {
      for (const [y0, y1, fy] of axis) {
        for (const [x0, x1, fx] of axis) {
          const front = lerp(lerp(at(x0, y0, z0), at(x1, y0, z0), fx),
            lerp(at(x0, y1, z0), at(x1, y1, z0), fx), fy);
          const back = lerp(lerp(at(x0, y0, z1), at(x1, y0, z1), fx),
            lerp(at(x0, y1, z1), at(x1, y1, z1), fx), fy);
          field[index++] += lerp(front, back, fz) * weight;
        }
      }
    }
  }
  const texture = new THREE.Data3DTexture(Uint8Array.from(field, value => Math.round(value * 255)), size, size, size);
  texture.format = THREE.RedFormat;
  texture.minFilter = texture.magFilter = THREE.LinearFilter;
  texture.wrapS = texture.wrapT = texture.wrapR = THREE.RepeatWrapping;
  texture.needsUpdate = true;
  return texture;
}

function createMist(noiseVolume, weatherFrame) {
  const uniforms = {
    noiseVolume, weatherFrame, elapsed: {value: 0}, strength: {value: 0}, drift: {value: new THREE.Vector2()},
  };
  const material = new THREE.ShaderMaterial({
    vertexShader: mistVertexShader, fragmentShader: mistFragmentShader, uniforms,
    transparent: true, depthWrite: false, toneMapped: false,
  });
  const plane = new THREE.PlaneGeometry(1, 1);
  const geometry = new THREE.InstancedBufferGeometry();
  geometry.index = plane.index;
  geometry.setAttribute('position', plane.attributes.position);
  geometry.setAttribute('uv', plane.attributes.uv);
  const columns = 38, rows = 29;
  const capacity = columns * rows;
  const centers = new THREE.InstancedBufferAttribute(new Float32Array(capacity * 3), 3);
  const sizes = new THREE.InstancedBufferAttribute(new Float32Array(capacity * 2), 2);
  const phases = new THREE.InstancedBufferAttribute(new Float32Array(capacity), 1);
  geometry.setAttribute('puffCenter', centers);
  geometry.setAttribute('puffSize', sizes);
  geometry.setAttribute('puffPhase', phases);
  const mesh = new THREE.Mesh(geometry, material);
  mesh.name = 'Weather_Street_Mist';
  mesh.frustumCulled = false;
  mesh.renderOrder = 4;
  mesh.visible = false;

  function setRegion(bounds, groundAt) {
    const {min, max} = bounds;
    const random = seededRandom(3850);
    const span = Math.max(max.x - min.x, max.z - min.z);
    const puffWidth = THREE.MathUtils.clamp(span * .034, 70, 330);
    let count = 0;
    for (let z = 0; z < rows; z++) {
      for (let x = 0; x < columns; x++) {
        const px = THREE.MathUtils.lerp(min.x, max.x, (x + random()) / columns);
        const pz = THREE.MathUtils.lerp(min.z, max.z, (z + random()) / rows);
        const groundY = groundAt(px, pz);
        if (groundY === null) continue;
        centers.setXYZ(count, px, groundY + 8 + random() * 44, pz);
        sizes.setXY(count, puffWidth * (.58 + random() * .72), puffWidth * (.15 + random() * .30));
        phases.setX(count++, random() * 40);
      }
    }
    centers.needsUpdate = sizes.needsUpdate = phases.needsUpdate = true;
    geometry.instanceCount = count;
  }
  return {mesh, uniforms, setRegion};
}

export function createSceneAtmosphere(scene, weatherFrame) {
  const noiseVolume = {value: null};
  const streetFog = createStreetFog(noiseVolume, weatherFrame);
  const uniforms = {
    noiseVolume, weatherFrame, center: {value: new THREE.Vector3()}, halfSize: {value: new THREE.Vector3()},
    drift: {value: new THREE.Vector2()}, rain: {value: 0},
  };
  const material = new THREE.ShaderMaterial({
    glslVersion: THREE.GLSL3, vertexShader: cloudVertexShader, fragmentShader: cloudFragmentShader, uniforms,
    side: THREE.BackSide, transparent: true, depthWrite: false, toneMapped: false,
  });
  const clouds = new THREE.Mesh(new THREE.BoxGeometry(2, 2, 2), material);
  clouds.name = 'Weather_Volumetric_Clouds';
  clouds.renderOrder = 5;
  clouds.visible = false;
  const mist = createMist(noiseVolume, weatherFrame);
  scene.add(clouds, mist.mesh);

  let wind = 0, pendingMistRegion = null;
  function refreshMistRegion() {
    if (!mist.mesh.visible || !pendingMistRegion) return;
    mist.setRegion(...pendingMistRegion);
    pendingMistRegion = null;
  }

  function setRegion(bounds, groundAt, materials) {
    const span = Math.max(bounds.max.x - bounds.min.x, bounds.max.z - bounds.min.z);
    const halfHeight = THREE.MathUtils.clamp(span * .061, 250, 560);
    bounds.getCenter(clouds.position);
    clouds.position.y = bounds.max.y + THREE.MathUtils.clamp(span * .045, 190, 450) + halfHeight;
    clouds.scale.set(span * 1.02, halfHeight, span * .86);
    uniforms.center.value.copy(clouds.position);
    uniforms.halfSize.value.copy(clouds.scale);
    uniforms.drift.value.set(0, 0);
    mist.uniforms.elapsed.value = 0;
    pendingMistRegion = [bounds, groundAt];
    refreshMistRegion();
    streetFog.setRegion(bounds, groundAt, materials);
  }

  function apply(overcast, rain, fogStrength, windSpeed) {
    clouds.visible = overcast;
    uniforms.rain.value = rain;
    mist.mesh.visible = fogStrength > .02;
    mist.uniforms.strength.value = fogStrength ** .67;
    refreshMistRegion();
    if (clouds.visible || fogStrength > 0) noiseVolume.value ??= createNoiseVolume();
    streetFog.apply(fogStrength);
    wind = windSpeed;
  }

  function update(dt) {
    streetFog.update(dt, wind);
    if (clouds.visible) {
      uniforms.drift.value.x += (12 + wind * .65) * dt;
      uniforms.drift.value.y += 3 * dt;
    }
    if (mist.mesh.visible) {
      const time = mist.uniforms.elapsed.value += dt;
      mist.uniforms.drift.value.set(Math.sin(time * .14) * (55 + Math.abs(wind) * 2), Math.sin(time * .19) * 39);
    }
  }

  return {setRegion, apply, update};
}
