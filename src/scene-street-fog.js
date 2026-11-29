import * as THREE from 'three';
import {weatherFrameShader} from './scene-weather-frame.js';

const fogPosition = `
#include <fog_vertex>
#if defined(USE_FOG) && !defined(FOG_EXP2)
  vec4 streetPosition = vec4(transformed, 1.0);
  #ifdef USE_BATCHING
    streetPosition = batchingMatrix * streetPosition;
  #endif
  #ifdef USE_INSTANCING
    streetPosition = instanceMatrix * streetPosition;
  #endif
  vStreetPosition = (modelMatrix * streetPosition).xyz;
#endif
`;

const fogUniforms = `
#if defined(USE_FOG) && !defined(FOG_EXP2)
  precision highp sampler3D;
  varying vec3 vStreetPosition;
  uniform sampler3D streetNoise;
  uniform sampler2D streetTerrain;
  uniform vec4 streetFootprint;
  uniform vec2 streetElevation, streetDrift;
  uniform vec3 streetFogTint;
  uniform float streetFogStrength;
  ${weatherFrameShader}
#endif
`;

const fogShading = `
#if defined(USE_FOG) && !defined(FOG_EXP2)
  vec3 fogSample = vStreetPosition - vec3(streetDrift.x, 0.0, streetDrift.y);
  float wisps = texture(streetNoise, fogSample / vec3(970.0, 370.0, 730.0)).r;
  float grain = texture(streetNoise, fogSample / vec3(265.0, 150.0, 218.0) + .37).r;
  float density = smoothstep(.30, .70, wisps + (grain - .5) * .24);
  float mapMask = weatherEdge(vStreetPosition.xz);

  float distanceFog = smoothstep(fogNear, fogFar, vFogDepth);
  float driftingFog = 1.0 - pow(1.0 - distanceFog, mix(.73, 1.38, density));
  vec3 lowFogColor = linearToOutputTexel(vec4(streetFogTint, 1.0)).rgb;
  vec3 distanceFogColor = mix(fogColor, lowFogColor, .12 + density * .15);
  gl_FragColor.rgb = mix(gl_FragColor.rgb, distanceFogColor, driftingFog * mapMask);

  // Integrate a decaying ground layer along the view ray to this visible surface.
  vec2 terrainUv = (vStreetPosition.xz - streetFootprint.xy) / streetFootprint.zw;
  float terrainY = streetElevation.x + texture2D(streetTerrain, terrainUv).r * streetElevation.y;
  float startHeight = max(0.0, cameraPosition.y - terrainY);
  float endHeight = max(0.0, vStreetPosition.y - terrainY);
  float heightSpan = abs(startHeight - endHeight);
  float meanDensity = exp(-min(startHeight, endHeight) / 52.0);
  if (heightSpan > .1) meanDensity *= 52.0 * (1.0 - exp(-heightSpan / 52.0)) / heightSpan;
  float path = length(vStreetPosition - cameraPosition) * meanDensity;
  float extinction = streetFogStrength * .0051 * mix(.48, 1.57, density);
  float nearFog = (1.0 - exp(-path * extinction)) * .78;
  gl_FragColor.rgb = mix(gl_FragColor.rgb, lowFogColor, nearFog * mapMask);
#else
  #include <fog_fragment>
#endif
`;

export function createStreetFog(noiseVolume, weatherFrame) {
  const size = 96;
  const heights = new Uint8Array(size * size);
  const terrain = new THREE.DataTexture(heights, size, size, THREE.RedFormat);
  terrain.minFilter = terrain.magFilter = THREE.LinearFilter;
  const uniforms = {
    streetNoise: noiseVolume, weatherFrame, streetTerrain: {value: terrain}, streetFootprint: {value: new THREE.Vector4()},
    streetElevation: {value: new THREE.Vector2()}, streetDrift: {value: new THREE.Vector2()},
    streetFogTint: {value: new THREE.Color(0xb9c9cf)}, streetFogStrength: {value: 0},
  };
  const patched = new WeakSet();
  let pendingRegion = null, elapsed = 0;

  function refreshTerrain() {
    if (!pendingRegion || !uniforms.streetFogStrength.value) return;
    const [bounds, groundAt] = pendingRegion;
    const {min, max} = bounds;
    const width = Math.max(1, max.x - min.x), depth = Math.max(1, max.z - min.z);
    const elevationRange = Math.max(1, max.y - min.y);
    const fallback = groundAt((min.x + max.x) / 2, (min.z + max.z) / 2) ?? min.y;
    for (let row = 0; row < size; row++) {
      for (let column = 0; column < size; column++) {
        const x = min.x + width * (column + .5) / size;
        const z = min.z + depth * (row + .5) / size;
        const normalized = ((groundAt(x, z) ?? fallback) - min.y) / elevationRange;
        heights[row * size + column] = Math.round(255 * THREE.MathUtils.clamp(normalized, 0, 1));
      }
    }
    uniforms.streetFootprint.value.set(min.x, min.z, width, depth);
    uniforms.streetElevation.value.set(min.y, elevationRange);
    terrain.needsUpdate = true;
    pendingRegion = null;
  }

  function setRegion(bounds, groundAt, materials) {
    for (const material of materials) {
      if (!material.fog || patched.has(material)) continue;
      patched.add(material);
      const previousCompile = material.onBeforeCompile;
      const previousKey = material.customProgramCacheKey();
      material.onBeforeCompile = function (shader, renderer) {
        previousCompile.call(this, shader, renderer);
        Object.assign(shader.uniforms, uniforms);
        shader.vertexShader = `
          #if defined(USE_FOG) && !defined(FOG_EXP2)
            varying vec3 vStreetPosition;
          #endif
          ${shader.vertexShader.replace('#include <fog_vertex>', fogPosition)}
        `;
        shader.fragmentShader = shader.fragmentShader
          .replace('#include <fog_pars_fragment>', `#include <fog_pars_fragment>\n${fogUniforms}`)
          .replace('#include <fog_fragment>', fogShading);
      };
      material.customProgramCacheKey = () => `${previousKey}|street-fog`;
      material.needsUpdate = true;
    }
    pendingRegion = [bounds, groundAt];
    refreshTerrain();
  }

  function apply(strength) {
    uniforms.streetFogStrength.value = strength ** .7;
    refreshTerrain();
  }

  function update(dt, wind) {
    if (!uniforms.streetFogStrength.value) return;
    elapsed += dt;
    const drift = uniforms.streetDrift.value;
    drift.x += (8 + wind * .55) * dt;
    drift.y += (3 + 2 * Math.sin(elapsed * .31)) * dt;
  }

  return {setRegion, apply, update};
}
