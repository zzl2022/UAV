import * as THREE from 'three';
import {ENV_FIELDS} from './sensors/presets.js';
import {weatherFrameShader} from './scene-weather-frame.js';
import {createOverviewRain} from './scene-overview-rain.js';

const vertexShader = `
attribute vec4 dropSeed;
uniform vec2 rainHeight, viewportSize, drift, wind;
uniform float elapsed, storm, cameraNear, localLayer, volumeOpacity;
${weatherFrameShader}
varying vec3 streakWorld;
varying vec2 streakUv;
varying float streakOpacity;

void main() {
  if (weatherFrame.w <= 0.0) {
    gl_Position = vec4(2.0, 2.0, 2.0, 1.0);
    return;
  }
  float localHalf = clamp(weatherFrame.w * .15, 300.0, 780.0);
  float width = 2.0 * mix(weatherFrame.w, localHalf, localLayer);
  vec2 center = mix(weatherFrame.xz, cameraPosition.xz, localLayer);
  // Wrap anchored positions around the camera so movement does not drag the drops.
  vec2 offset = (fract(dropSeed.xy + (weatherFrame.xz - center + drift) / width) - .5) * width;
  vec2 xz = center + offset;
  float fullHeight = rainHeight.y - rainHeight.x;
  float localHeight = min(fullHeight, 560.0);
  float localBase = clamp(cameraPosition.y - 185.0, rainHeight.x, rainHeight.y - localHeight);
  float ground = mix(rainHeight.x, localBase, localLayer);
  float span = mix(fullHeight, localHeight, localLayer);
  float speed = mix(mix(375.0, 705.0, dropSeed.w), mix(115.0, 245.0, dropSeed.w), localLayer);
  float phase = fract(dropSeed.z + (rainHeight.x - ground - elapsed * speed) / span);
  float altitude = ground + span * phase;
  float lengthM = mix(mix(33.0, 112.0, dropSeed.w), mix(5.0, 22.0, dropSeed.w), localLayer);
  lengthM *= 1.0 + storm * .27;

  vec3 tip = vec3(xz.x, altitude, xz.y);
  vec3 tail = tip + vec3(-wind.x, 1.0, -wind.y) * min(lengthM, ground + span - altitude);
  vec4 a = viewMatrix * vec4(tip, 1.0);
  vec4 b = viewMatrix * vec4(tail, 1.0);
  float distanceM = length(a.xyz);
  float detailEdge = 1.0 - smoothstep(.66, .99, max(abs(offset.x), abs(offset.y)) / localHalf);
  float detailFade = detailEdge * smoothstep(12.0, 48.0, distanceM);
  float distantFade = smoothstep(380.0, 1450.0, distanceM);
  float altitudeFade = smoothstep(0.0, .06, phase) * (1.0 - smoothstep(.91, 1.0, phase));
  streakOpacity = volumeOpacity * altitudeFade * mix(distantFade, detailFade, localLayer) * mix(.73, 1.0, dropSeed.w);
  streakUv = uv;
  streakWorld = mix(tail, tip, uv.y);
  float nearZ = -cameraNear * 1.01;
  if ((a.z >= nearZ && b.z >= nearZ) || weatherEdge(xz) <= 0.0 || streakOpacity < .004) {
    gl_Position = vec4(2.0, 2.0, 2.0, 1.0);
    return;
  }
  if (a.z > nearZ) a = mix(a, b, (nearZ - a.z) / (b.z - a.z));
  if (b.z > nearZ) b = mix(b, a, (nearZ - b.z) / (a.z - b.z));
  vec4 headClip = projectionMatrix * a, tailClip = projectionMatrix * b;
  vec2 axis = (headClip.xy / headClip.w - tailClip.xy / tailClip.w) * viewportSize;
  vec2 normal = vec2(-axis.y, axis.x) / max(length(axis), .0001);
  // Keep thin streaks readable at a distance while their endpoints retain world depth.
  float closeWidth = mix(2.55, .85, smoothstep(45.0, 760.0, distanceM));
  float farWidth = mix(1.4, .60, smoothstep(1500.0, 11500.0, distanceM));
  float radius = mix(farWidth, closeWidth, localLayer) * (.79 + dropSeed.w * .52) * (1.0 + .20 * storm);
  vec4 point = mix(tailClip, headClip, uv.y);
  point.xy += normal * (uv.x * 2.0 - 1.0) * radius * 2.0 / viewportSize * point.w;
  gl_Position = point;
}
`;

const fragmentShader = `
uniform float storm;
${weatherFrameShader}
varying vec3 streakWorld;
varying vec2 streakUv;
varying float streakOpacity;
void main() {
  float span = mix(.11, .46, pow(streakUv.y, .66));
  float distanceToAxis = abs(streakUv.x - .5);
  float core = 1.0 - smoothstep(span * .26, span, distanceToAxis);
  float tail = smoothstep(0.0, .78, streakUv.y) * (1.0 - smoothstep(.88, 1.0, streakUv.y));
  float alpha = streakOpacity * tail * core * (.48 + .24 * storm) * weatherEdge(streakWorld.xz);
  if (alpha < .007) discard;
  gl_FragColor = vec4(.49, .69, .88, alpha);
  #include <colorspace_fragment>
}
`;

function makeRainLayer(capacity, local, sharedUniforms) {
  const plane = new THREE.PlaneGeometry(1, 1);
  const geometry = new THREE.InstancedBufferGeometry();
  geometry.index = plane.index;
  geometry.setAttribute('position', plane.getAttribute('position'));
  geometry.setAttribute('uv', plane.getAttribute('uv'));
  const seeds = Float32Array.from({length: capacity * 4}, Math.random);
  geometry.setAttribute('dropSeed', new THREE.InstancedBufferAttribute(seeds, 4));
  geometry.instanceCount = 0;
  const material = new THREE.ShaderMaterial({
    uniforms: {...sharedUniforms, localLayer: {value: Number(local)}},
    vertexShader, fragmentShader,
    transparent: true, depthWrite: false, side: THREE.DoubleSide, forceSinglePass: true, toneMapped: false,
  });
  const mesh = new THREE.Mesh(geometry, material);
  mesh.name = local ? 'Weather_Rain_Close' : 'Weather_Rain_Volume';
  mesh.frustumCulled = false;
  mesh.renderOrder = local ? 7 : 6;
  mesh.visible = false;
  return {mesh, capacity};
}

export function createSceneRain(scene, camera, controls, weatherFrame) {
  const uniforms = {
    weatherFrame, rainHeight: {value: new THREE.Vector2(0, 1)}, viewportSize: {value: new THREE.Vector2(1, 1)},
    drift: {value: new THREE.Vector2()}, wind: {value: new THREE.Vector2()},
    elapsed: {value: 0}, storm: {value: 0}, cameraNear: {value: camera.near}, volumeOpacity: {value: 1},
  };
  const layers = [makeRainLayer(32000, false, uniforms), makeRainLayer(6500, true, uniforms)];
  scene.add(...layers.map(layer => layer.mesh));
  const overview = createOverviewRain(scene, uniforms);
  let windSpeed = 0, density = 0;

  function setRegion(bounds) {
    const span = Math.max(bounds.max.x - bounds.min.x, bounds.max.z - bounds.min.z);
    const ceiling = bounds.max.y + THREE.MathUtils.clamp(span * .145, 530, 1500);
    uniforms.rainHeight.value.set(bounds.min.y - 8, ceiling);
    uniforms.drift.value.set(0, 0);
  }

  function apply(rainMmH, wind) {
    const level = rainMmH / ENV_FIELDS.rainMmH.max;
    density = .68 * level ** .63 + .32 * level ** 1.3;
    uniforms.storm.value = THREE.MathUtils.smoothstep(level, .17, 1);
    windSpeed = wind;
    for (const {mesh, capacity} of layers) {
      mesh.visible = density > 0;
      mesh.geometry.instanceCount = Math.ceil(density * capacity);
    }
    if (!density) overview.update(0, 0, 0);
  }

  function resize(width, height) {
    uniforms.viewportSize.value.set(Math.max(1, width), Math.max(1, height));
  }

  function update(dt) {
    if (!density) return;
    const time = uniforms.elapsed.value += dt;
    const gust = Math.sin(time * .9) * .038;
    uniforms.wind.value.set(.17 + windSpeed * .007 + gust, .075 + gust * .5);
    uniforms.drift.value.x += (23 + windSpeed * 1.35 + gust * 100) * dt;
    uniforms.drift.value.y += (10 + gust * 42) * dt;
    const distance = camera.position.distanceTo(controls.target);
    const relativeDistance = distance / Math.max(1, weatherFrame.value.w * 2);
    const pitch = (camera.position.y - controls.target.y) / Math.max(1, distance);
    const blend = THREE.MathUtils.smoothstep(relativeDistance, .35, .75)
      * THREE.MathUtils.smoothstep(pitch, .18, .37);
    uniforms.volumeOpacity.value = 1 - blend;
    for (const {mesh} of layers) mesh.visible = blend < .99;
    overview.update(blend, density, uniforms.wind.value.x);
  }

  return {setRegion, apply, resize, update};
}
