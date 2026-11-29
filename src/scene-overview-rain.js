import * as THREE from 'three';
import {weatherFrameShader} from './scene-weather-frame.js';

const capacity = 3000;
const vertexShader = `
attribute vec2 frameUv;
attribute vec3 rainSeed;
uniform vec2 viewportSize;
uniform float elapsed, slant, storm, opacity;
${weatherFrameShader}
varying vec2 streakUv;
varying float streakOpacity;

void main() {
  vec2 landingXZ = weatherFrame.xz + (frameUv * 2.0 - 1.0) * weatherFrame.w;
  vec4 landingClip = projectionMatrix * viewMatrix * vec4(landingXZ.x, weatherFrame.y, landingXZ.y, 1.0);
  streakUv = uv;
  float mapMask = weatherEdge(landingXZ);
  if (landingClip.w <= 0.0 || mapMask <= 0.0) {
    gl_Position = vec4(2.0, 2.0, 2.0, 1.0);
    return;
  }
  vec2 landing = (landingClip.xy / landingClip.w * vec2(.5, -.5) + .5) * viewportSize;
  if (landing.y < 1.0 || landing.x < -42.0 || landing.x > viewportSize.x + 42.0) {
    gl_Position = vec4(2.0, 2.0, 2.0, 1.0);
    return;
  }
  // Project the display frame, including the grid around the city, as the rain's landing surface.
  float lengthPx = mix(13.0, 36.0, rainSeed.z) * (1.0 + storm * .27);
  float speed = mix(350.0, 920.0, rainSeed.y);
  float endY = min(landing.y, viewportSize.y + lengthPx);
  float travel = endY + lengthPx;
  float headY = fract(rainSeed.x + elapsed * speed / travel) * travel - lengthPx;
  float y = headY - (1.0 - uv.y) * lengthPx;
  float slope = slant + mix(-.019, .023, rainSeed.y);
  float x = landing.x + clamp((y - landing.y) * slope, -40.0, 40.0);
  float radius = mix(.60, 1.46, rainSeed.z) * (1.0 + storm * .16);
  x += (uv.x * 2.0 - 1.0) * radius;
  float landingFade = smoothstep(0.0, lengthPx * .72, landing.y - headY);
  float upperFade = mix(.67, 1.0, smoothstep(0.0, viewportSize.y * .37, headY));
  streakOpacity = opacity * mapMask * landingFade * upperFade * mix(.66, 1.0, rainSeed.y);
  gl_Position = vec4(x / viewportSize.x * 2.0 - 1.0, 1.0 - y / viewportSize.y * 2.0, 0.0, 1.0);
}
`;

const fragmentShader = `
uniform float storm;
varying vec2 streakUv;
varying float streakOpacity;
void main() {
  float width = mix(.12, .48, pow(streakUv.y, .71));
  float core = 1.0 - smoothstep(width * .20, width, abs(streakUv.x - .5));
  float tail = smoothstep(0.0, .78, streakUv.y) * (1.0 - smoothstep(.9, 1.0, streakUv.y));
  float alpha = streakOpacity * core * tail * (.49 + .24 * storm);
  if (alpha < .008) discard;
  gl_FragColor = vec4(.49, .68, .85, alpha);
  #include <colorspace_fragment>
}
`;

export function createOverviewRain(scene, {weatherFrame, viewportSize, elapsed, storm}) {
  const plane = new THREE.PlaneGeometry(1, 1);
  const geometry = new THREE.InstancedBufferGeometry();
  geometry.index = plane.index;
  geometry.setAttribute('position', plane.getAttribute('position'));
  geometry.setAttribute('uv', plane.getAttribute('uv'));
  geometry.setAttribute('frameUv', new THREE.InstancedBufferAttribute(Float32Array.from({length: capacity * 2}, Math.random), 2));
  geometry.setAttribute('rainSeed', new THREE.InstancedBufferAttribute(Float32Array.from({length: capacity * 3}, Math.random), 3));
  geometry.instanceCount = 0;

  const uniforms = {
    weatherFrame, viewportSize, elapsed, storm, opacity: {value: 0}, slant: {value: .034},
  };
  const material = new THREE.ShaderMaterial({
    uniforms, vertexShader, fragmentShader,
    transparent: true, depthTest: false, depthWrite: false, toneMapped: false,
    side: THREE.DoubleSide, forceSinglePass: true,
  });
  const mesh = new THREE.Mesh(geometry, material);
  mesh.name = 'Weather_Rain_Overview';
  mesh.frustumCulled = false;
  mesh.renderOrder = 8;
  mesh.visible = false;
  scene.add(mesh);

  function update(blend, density, wind) {
    mesh.visible = blend > .01 && density > 0;
    if (!mesh.visible) return;
    geometry.instanceCount = Math.ceil(capacity * density);
    uniforms.opacity.value = blend;
    uniforms.slant.value = THREE.MathUtils.clamp(.034 + wind * .19, -.065, .083);
  }

  return {update};
}
