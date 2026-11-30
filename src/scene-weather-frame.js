export const weatherFrameShader = `
uniform vec4 weatherFrame;
float weatherEdge(vec2 point) {
  if (weatherFrame.w <= 0.0) return 0.0;
  vec2 offset = abs(point - weatherFrame.xz);
  return 1.0 - smoothstep(weatherFrame.w * .94, weatherFrame.w, max(offset.x, offset.y));
}
`;
