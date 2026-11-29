import * as THREE from 'three';
import {DEFAULT_ENV, ENV_FIELDS} from './sensors/presets.js';
import {createSceneAtmosphere} from './scene-atmosphere.js';
import {createSceneRain} from './scene-rain.js';

export function createSceneWeather({scene, camera, controls, mapCanvas}) {
  const frame = {value: new THREE.Vector4()};
  const rain = createSceneRain(scene, camera, controls, frame);
  const atmosphere = createSceneAtmosphere(scene, frame);
  const fog = new THREE.Fog(0x738792);
  let visibilityRange = Infinity;

  function setFrame({position, half}) {
    frame.value.set(position.x, position.y, position.z, half);
  }

  function setRegion(bounds, groundAt, materials) {
    const center = bounds.getCenter(new THREE.Vector3());
    center.y = bounds.min.y;
    const half = Math.max(bounds.max.x - bounds.min.x, bounds.max.z - bounds.min.z) * .54;
    setFrame({position: center, half});
    rain.setRegion(bounds);
    atmosphere.setRegion(bounds, groundAt, materials);
  }

  function apply({rainMmH, visibilityKm, illuminanceLux, windSpeed}, overcast) {
    rain.apply(rainMmH, windSpeed);
    scene.fog = visibilityKm < DEFAULT_ENV.visibilityKm ? fog : null;
    // Fade out smoothly at the default visibility. Distances in the scene are in metres.
    visibilityRange = 1000 / (1 / visibilityKm - 1 / DEFAULT_ENV.visibilityKm);
    const fogStrength = THREE.MathUtils.clamp(Math.log(DEFAULT_ENV.visibilityKm / visibilityKm) / Math.log(80), 0, 1);
    atmosphere.apply(overcast, (rainMmH / ENV_FIELDS.rainMmH.max) ** .55, fogStrength, windSpeed);

    const light = Math.min(1, illuminanceLux / DEFAULT_ENV.illuminanceLux);
    const brightness = (0.22 + 0.78 * Math.sqrt(light)) * (overcast ? 0.8 : 1);
    const filter = [];
    if (brightness < 1) filter.push(`brightness(${brightness})`);
    if (fogStrength > .02) filter.push(`blur(${(1.05 * fogStrength ** 1.4).toFixed(2)}px)`);
    mapCanvas.style.filter = filter.join(' ');
  }

  function update(dt) {
    if (scene.fog === fog) {
      const focusDistance = camera.position.distanceTo(controls.target);
      // Scale the clear foreground with the orbit distance so the city overview retains nearby detail.
      fog.near = focusDistance * 0.72;
      fog.far = fog.near + focusDistance * 0.56 + visibilityRange;
    }
    atmosphere.update(dt);
    rain.update(dt);
  }

  return {setRegion, setFrame, apply, resize: rain.resize, update};
}
