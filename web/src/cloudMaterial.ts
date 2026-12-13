import * as THREE from "three";

/**
 * Round, size-attenuated points with depth shading, shared by the Mission scene and the Evidence preview.
 * Far points are darkened and each disc is brighter at its centre, so the structure of a dense cloud
 * (frames, engines, wing roots) reads instead of a flat silhouette. When a point projects below about a
 * pixel it is thinned out at random (a stable hash of its position), so a 2 M point airliner seen from
 * across the hall shows as a cloud with gaps, not a solid blob. Size stays between 1 and 7 device pixels.
 * Uniforms: uScale = viewport height in device pixels / (2 tan(fov/2)), uSize = world size of a point,
 * uNear and uFar = camera distance to the near and far side of the cloud.
 */
export function cloudMaterial(): THREE.ShaderMaterial {
  return new THREE.ShaderMaterial({
    uniforms: { uScale: { value: 500 }, uSize: { value: 0.03 }, uNear: { value: 1 }, uFar: { value: 100 } },
    vertexShader: /* glsl */ `
      uniform float uScale; uniform float uSize; uniform float uNear; uniform float uFar;
      attribute vec3 color;
      varying vec3 vCol; varying float vShade;
      float hash(vec3 p) { return fract(sin(dot(p, vec3(12.9898, 78.233, 37.719))) * 43758.5453); }
      void main() {
        vec4 mv = modelViewMatrix * vec4(position, 1.0);
        float d = -mv.z;
        float s = uSize * uScale / max(d, 0.01);
        float keep = clamp(s * s * 0.6, 0.12, 1.0);
        if (hash(position) > keep) { gl_Position = vec4(2.0, 2.0, 2.0, 1.0); gl_PointSize = 0.0; return; }
        gl_PointSize = clamp(s, 1.0, 7.0);
        float f = clamp((d - uNear) / max(uFar - uNear, 1e-3), 0.0, 1.0);
        vShade = mix(1.18, 0.42, f);
        vCol = color;
        gl_Position = projectionMatrix * mv;
      }`,
    fragmentShader: /* glsl */ `
      varying vec3 vCol; varying float vShade;
      void main() {
        vec2 q = gl_PointCoord * 2.0 - 1.0;
        float r2 = dot(q, q);
        if (r2 > 1.0) discard;
        gl_FragColor = vec4(vCol * vShade * (1.05 - 0.35 * r2), 1.0);
        #include <colorspace_fragment>
      }`,
  });
}

/** Per-frame uniform update for a cloud of centre `c` and radius `r`. */
export function updateCloudMaterial(mat: THREE.ShaderMaterial, cam: THREE.PerspectiveCamera, heightPx: number, world: number, c: THREE.Vector3 | null, r: number) {
  mat.uniforms.uScale.value = heightPx / (2 * Math.tan((cam.fov * Math.PI) / 360));
  mat.uniforms.uSize.value = world;
  if (c) {
    const d = cam.position.distanceTo(c);
    mat.uniforms.uNear.value = Math.max(d - r, 0.05);
    mat.uniforms.uFar.value = d + r;
  }
}
