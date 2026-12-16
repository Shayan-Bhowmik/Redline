// The landing smoke (design direction, section 3): written for Redline, no textures or models.
// Fractal noise warped twice, masked to a diagonal band, darker behind the headline, with a
// vignette. The still fallback images in public/ are rendered from this same shader.

export const vertexShader = /* glsl */ `
varying vec2 vUv;
void main() {
  vUv = uv;
  gl_Position = vec4(position.xy, 0.0, 1.0);
}
`;

export const fragmentShader = /* glsl */ `
precision highp float;
varying vec2 vUv;
uniform float uTime;
uniform vec2 uRes;
uniform vec2 uPointer; // -1..1, damped
uniform float uSwirl;  // damped pointer speed

float hash(vec2 p) {
  p = fract(p * vec2(123.34, 456.21));
  p += dot(p, p + 45.32);
  return fract(p.x * p.y);
}

float noise(vec2 p) {
  vec2 i = floor(p);
  vec2 f = fract(p);
  vec2 u = f * f * (3.0 - 2.0 * f);
  return mix(mix(hash(i), hash(i + vec2(1.0, 0.0)), u.x),
             mix(hash(i + vec2(0.0, 1.0)), hash(i + vec2(1.0, 1.0)), u.x), u.y);
}

float fbm(vec2 p) {
  float v = 0.0;
  float a = 0.5;
  mat2 r = mat2(0.8, 0.6, -0.6, 0.8);
  for (int i = 0; i < 5; i++) {
    v += a * noise(p);
    p = r * p * 2.02 + 3.1;
    a *= 0.5;
  }
  return v;
}

void main() {
  float aspect = uRes.x / uRes.y;
  vec2 p = (vUv - 0.5) * vec2(aspect, 1.0);
  vec2 m = uPointer * vec2(aspect, 1.0) * 0.5;
  float t = uTime * 0.035;

  // Drift a little toward the pointer, and swirl around it while it moves.
  vec2 w = p - m * 0.12;
  vec2 d = w - m;
  float near = exp(-dot(d, d) * 5.0);
  float angle = near * uSwirl;
  w = mat2(cos(angle), -sin(angle), sin(angle), cos(angle)) * (w - m) + m;

  vec2 q = vec2(fbm(w * 1.5 + t), fbm(w * 1.5 - t + 4.7));
  vec2 r = vec2(fbm(w * 1.5 + 2.0 * q + vec2(1.7, 9.2) + t * 1.3),
                fbm(w * 1.5 + 2.0 * q + vec2(8.3, 2.8) - t));
  float f = fbm(w * 1.5 + 2.4 * r);

  float band = exp(-pow((p.y + p.x * 0.42) * 1.8, 2.0));       // one long diagonal sheet
  float smoke = smoothstep(0.28, 0.78, f) * (0.18 + 1.1 * band);
  float behindText = exp(-(p.x * p.x * 1.6 + p.y * p.y * 5.0));
  smoke *= 1.0 - 0.72 * behindText;                              // keep the copy readable
  smoke *= smoothstep(1.4, 0.3, length(p * vec2(0.65, 1.0)));    // vignette
  smoke = 1.15 * pow(smoke, 0.85);
  gl_FragColor = vec4(vec3(smoke), 1.0);
}
`;
