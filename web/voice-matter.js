/* Organic wireframe from the .72 login page, with playback-clock audio motion. */
(function () {
  "use strict";
  const VERTEX_SHADER = `
            uniform float time;
            uniform float lowBand;
            uniform float midBand;
            uniform float highBand;
            uniform float centroid;
            varying vec3 vNormal;
            varying vec3 vWorldPosition;

            vec3 mod289(vec3 x) { return x - floor(x * (1.0 / 289.0)) * 289.0; }
            vec4 mod289(vec4 x) { return x - floor(x * (1.0 / 289.0)) * 289.0; }
            vec4 permute(vec4 x) { return mod289(((x * 34.0) + 1.0) * x); }
            vec4 taylorInvSqrt(vec4 r) { return 1.79284291400159 - 0.85373472095314 * r; }

            float snoise(vec3 v) {
              const vec2 C = vec2(1.0 / 6.0, 1.0 / 3.0);
              const vec4 D = vec4(0.0, 0.5, 1.0, 2.0);
              vec3 i = floor(v + dot(v, C.yyy));
              vec3 x0 = v - i + dot(i, C.xxx);
              vec3 g = step(x0.yzx, x0.xyz);
              vec3 l = 1.0 - g;
              vec3 i1 = min(g.xyz, l.zxy);
              vec3 i2 = max(g.xyz, l.zxy);
              vec3 x1 = x0 - i1 + C.xxx;
              vec3 x2 = x0 - i2 + C.yyy;
              vec3 x3 = x0 - D.yyy;
              i = mod289(i);
              vec4 p = permute(permute(permute(
                i.z + vec4(0.0, i1.z, i2.z, 1.0))
                + i.y + vec4(0.0, i1.y, i2.y, 1.0))
                + i.x + vec4(0.0, i1.x, i2.x, 1.0));
              float n_ = 0.142857142857;
              vec3 ns = n_ * D.wyz - D.xzx;
              vec4 j = p - 49.0 * floor(p * ns.z * ns.z);
              vec4 x_ = floor(j * ns.z);
              vec4 y_ = floor(j - 7.0 * x_);
              vec4 x = x_ * ns.x + ns.yyyy;
              vec4 y = y_ * ns.x + ns.yyyy;
              vec4 h = 1.0 - abs(x) - abs(y);
              vec4 b0 = vec4(x.xy, y.xy);
              vec4 b1 = vec4(x.zw, y.zw);
              vec4 s0 = floor(b0) * 2.0 + 1.0;
              vec4 s1 = floor(b1) * 2.0 + 1.0;
              vec4 sh = -step(h, vec4(0.0));
              vec4 a0 = b0.xzyw + s0.xzyw * sh.xxyy;
              vec4 a1 = b1.xzyw + s1.xzyw * sh.zzww;
              vec3 p0 = vec3(a0.xy, h.x);
              vec3 p1 = vec3(a0.zw, h.y);
              vec3 p2 = vec3(a1.xy, h.z);
              vec3 p3 = vec3(a1.zw, h.w);
              vec4 norm = taylorInvSqrt(vec4(dot(p0, p0), dot(p1, p1), dot(p2, p2), dot(p3, p3)));
              p0 *= norm.x;
              p1 *= norm.y;
              p2 *= norm.z;
              p3 *= norm.w;
              vec4 m = max(0.6 - vec4(dot(x0, x0), dot(x1, x1), dot(x2, x2), dot(x3, x3)), 0.0);
              m = m * m;
              return 42.0 * dot(m * m, vec4(dot(p0, x0), dot(p1, x1), dot(p2, x2), dot(p3, x3)));
            }

            void main() {
              vNormal = normalize(mat3(modelMatrix) * normal);
              float displacement = snoise(position * 2.0 + time * 0.5) * 0.2;
              displacement += lowBand * 0.09 * sin(time * 0.65 + position.y * 2.0);
              displacement += midBand * 0.10 * snoise(position * 4.0 + time * 1.2);
              displacement += highBand * 0.035 * snoise(position * 13.0 + time * (3.0 + centroid * 3.0));
              vec3 newPosition = position + normal * displacement;
              vec4 worldPosition = modelMatrix * vec4(newPosition, 1.0);
              vWorldPosition = worldPosition.xyz;
              gl_Position = projectionMatrix * viewMatrix * worldPosition;
            }
          `;
  const FRAGMENT_SHADER = `
            uniform vec3 color;
            uniform float brightness;
            uniform float time;
            uniform float lightMode;
            uniform vec3 pointLightPosition;
            varying vec3 vNormal;
            varying vec3 vWorldPosition;

            void main() {
              vec3 normal = normalize(vNormal);
              vec3 lightDir = normalize(pointLightPosition - vWorldPosition);
              float diffuse = max(dot(normal, lightDir), 0.0);
              float fresnel = 1.0 - abs(dot(normal, vec3(0.0, 0.0, 1.0)));
              fresnel = pow(fresnel, 2.0);
              if (lightMode > 0.5) {
                float phase = vWorldPosition.x * 0.95 + vWorldPosition.y * 0.85 + vWorldPosition.z * 0.65 + time * 1.1;
                vec3 rainbow = 0.50 + 0.45 * cos(6.28318 * (phase * 0.36 + vec3(0.0, 0.33, 0.67)));
                rainbow = mix(rainbow, rainbow * vec3(1.06, 0.96, 1.08), fresnel);
                float shade = 0.78 + 0.22 * diffuse + fresnel * 0.18;
                float alpha = clamp(0.40 + (diffuse * 0.38 + fresnel * 0.36) * clamp(brightness, 0.55, 1.5), 0.30, 0.95);
                gl_FragColor = vec4(clamp(rainbow * shade, 0.0, 1.0), alpha);
              } else {
                vec3 finalColor = color * diffuse + color * fresnel * 0.55;
                gl_FragColor = vec4(finalColor * brightness, 1.0);
              }
            }
          `;

  window.createVoiceMatter = function createVoiceMatter(canvas, readAudioState) {
    if (!canvas) return { reset() {}, destroy() {} };
    let disposed = false, frame = null, renderer = null, geometry = null, material = null;
    let mesh = null, camera = null, scene = null, fallback = null, fallbackContext = null;
    let width = 164, height = 164, previousTime = null, nextLightAt = 0;
    let brightness = 0.56, angle = Math.random() * Math.PI * 2;
    const bands = { low: 0, mid: 0, high: 0, centroid: 0 };
    let targetAngle = angle, elevation = 0.3, targetElevation = elevation;
    const reducedMotion = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    const isLightTheme = () => document.documentElement?.dataset?.resolvedTheme === "light";
    const clamp = (value, max = 1) => Math.min(max, Math.max(0, Number(value) || 0));

    function disposeWebGL() {
      geometry?.dispose(); material?.dispose(); renderer?.dispose();
      geometry = material = renderer = mesh = camera = scene = null;
    }

    function useFallback() {
      disposeWebGL();
      if (fallback) return;
      // A canvas that once owned WebGL cannot acquire a 2D context afterwards.
      fallback = document.createElement("canvas");
      fallback.className = "voice-matter-canvas voice-matter-fallback";
      fallback.setAttribute("aria-hidden", "true");
      canvas.parentNode?.appendChild(fallback);
      fallbackContext = fallback.getContext("2d");
      canvas.hidden = true;
      resize();
    }

    function resize() {
      if (disposed) return;
      width = canvas.clientWidth || 164; height = canvas.clientHeight || 164;
      const ratio = Math.min(window.devicePixelRatio || 1, 1.75);
      if (renderer) {
        renderer.setPixelRatio(ratio); renderer.setSize(width, height, false);
        camera.aspect = width / Math.max(height, 1); camera.updateProjectionMatrix();
      }
      if (fallbackContext) {
        fallback.width = Math.round(width * ratio); fallback.height = Math.round(height * ratio);
        fallbackContext.setTransform(ratio, 0, 0, ratio, 0, 0);
      }
    }

    function contextLost(event) {
      event.preventDefault();
      if (!disposed) useFallback();
    }

    // The same simplex deformation, icosahedron topology and lit wireframe
    // shader as the reference. Light direction is autonomous, never pointer based.
    try {
      const THREE = window.THREE;
      if (!THREE) throw new Error("WebGL runtime unavailable");
      scene = new THREE.Scene();
      camera = new THREE.PerspectiveCamera(52, 1, 0.1, 100);
      camera.position.set(0, 0, 3.3); camera.lookAt(0, 0, 0);
      renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true });
      renderer.setClearColor(0x000000, 0);
      geometry = new THREE.IcosahedronGeometry(1.12, 4);
      material = new THREE.ShaderMaterial({
        uniforms: {
          time: { value: 0 }, brightness: { value: brightness }, lightMode: { value: 0 },
          lowBand: { value: 0 }, midBand: { value: 0 }, highBand: { value: 0 }, centroid: { value: 0 },
          pointLightPosition: { value: new THREE.Vector3(0, 0, 5) },
          color: { value: new THREE.Color(0x24a8f2) },
        },
        vertexShader: VERTEX_SHADER, fragmentShader: FRAGMENT_SHADER,
        wireframe: true, transparent: true,
      });
      mesh = new THREE.Mesh(geometry, material); scene.add(mesh);
    } catch { useFallback(); }

    // Low-cost wireframe projection when WebGL is unavailable or loses context.
    // It shares the same normalized spectrum and moving light, without blocking voice.
    function drawFallback(time) {
      if (!fallbackContext) return;
      const ctx = fallbackContext, radius = Math.min(width, height) * (0.36 + bands.low * Math.sin(time * 0.0002) * 0.01);
      ctx.clearRect(0, 0, width, height); ctx.save(); ctx.translate(width / 2, height / 2);
      const light = isLightTheme();
      ctx.lineWidth = light ? 0.9 : 0.65;
      if (!light) ctx.strokeStyle = "#24a8f2";
      const rings = 17, segments = 48, rotation = time * 0.00014;
      const project = (latitude, longitude) => {
        const noise = Math.sin(longitude * 3 + time * 0.0005) * Math.sin(latitude * 4 - time * 0.0003);
        const midWave = Math.sin(longitude * 6 + time * 0.0007) * Math.sin(latitude * 5) * bands.mid * 0.055;
        const highWave = Math.sin(longitude * 19 + latitude * 13 + time * (0.002 + bands.centroid * 0.002)) * bands.high * 0.018;
        const r = radius * (1 + noise * 0.075 + midWave + highWave);
        const x = Math.cos(latitude) * Math.cos(longitude + rotation);
        const z = Math.cos(latitude) * Math.sin(longitude + rotation);
        const y = Math.sin(latitude);
        return { x: x * r, y: (y * 0.94 + z * 0.25) * r, z, light: Math.max(0.08, x * Math.cos(angle) + z * Math.sin(angle)) };
      };
      for (let row = 0; row < rings; row++) {
        const latitude = -Math.PI / 2 + (row + 0.5) / rings * Math.PI;
        for (let col = 0; col < segments; col++) {
          const longitude = col / segments * Math.PI * 2;
          const a = project(latitude, longitude), b = project(latitude, longitude + Math.PI * 2 / segments);
          const c = project(Math.min(Math.PI / 2, latitude + Math.PI / rings), longitude + Math.PI / segments);
          if (light) {
            const hue = ((row / rings) * 200 + (col / segments) * 160 + time * 0.04) % 360;
            ctx.strokeStyle = `hsl(${hue.toFixed(0)}, 86%, 50%)`;
          }
          ctx.globalAlpha = Math.min(1, brightness * (light ? (0.28 + a.light * 0.45) : (0.12 + a.light * 0.5 + Math.abs(a.z) * 0.13)));
          ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); ctx.lineTo(c.x, c.y); ctx.stroke();
        }
      }
      ctx.restore();
    }

    function render(now) {
      if (disposed) return;
      const dt = previousTime === null ? 16 : Math.min(64, Math.max(0, now - previousTime)); previousTime = now;
      let state = {};
      try { state = readAudioState?.() || {}; } catch { /* Visual failure never affects audio. */ }
      const output = clamp(state.output), input = clamp(state.input);
      const speaking = state.phase === "speaking" && output > 0.003;
      const base = state.phase === "locked" ? 0.38 : ["listening", "speaking"].includes(state.phase) ? 0.48 : 0.62;
      const targetBrightness = speaking ? 2.0 : base;
      const spectrum = speaking ? state.outputSpectrum : input > 0.003 ? state.inputSpectrum : null;
      const strength = speaking ? 1 : 0.18;
      for (const name of Object.keys(bands)) {
        const target = clamp(spectrum?.[name]) * strength;
        // Fast spectral attack, gentle release; RMS is only a silence gate.
        bands[name] += (target - bands[name]) * (1 - Math.exp(-dt / (target > bands[name] ? 35 : 100)));
      }
      brightness += (targetBrightness - brightness) * (1 - Math.exp(-dt / (speaking ? 32 : 140)));
      if (now >= nextLightAt) {
        targetAngle += (Math.random() * 1.5 + 0.45) * (Math.random() < 0.5 ? -1 : 1);
        targetElevation = (Math.random() - 0.5) * 1.1; nextLightAt = now + 1800 + Math.random() * 2600;
      }
      const lightBlend = 1 - Math.exp(-dt / 1600);
      angle += (targetAngle - angle) * lightBlend; elevation += (targetElevation - elevation) * lightBlend;
      try {
        if (renderer) {
          const light = isLightTheme();
          material.uniforms.lightMode.value = light ? 1.0 : 0.0;
          material.uniforms.color.value.setHex(0x24a8f2);
          material.uniforms.time.value = now * (reducedMotion ? 0.00006 : 0.0003);
          material.uniforms.brightness.value = brightness;
          material.uniforms.lowBand.value = bands.low; material.uniforms.midBand.value = bands.mid;
          material.uniforms.highBand.value = bands.high; material.uniforms.centroid.value = bands.centroid;
          material.uniforms.pointLightPosition.value.set(Math.cos(angle) * 4.5, elevation * 4, 2.5 + Math.sin(angle) * 2);
          mesh.rotation.y = now * (reducedMotion ? 0.000005 : 0.00003);
          mesh.rotation.x = Math.sin(now * 0.00008) * 0.12;
          mesh.scale.setScalar(1 + bands.low * Math.sin(now * 0.0002) * 0.025);
          renderer.render(scene, camera);
        } else drawFallback(reducedMotion ? now * 0.2 : now);
      } catch { useFallback(); }
      frame = requestAnimationFrame(render);
    }

    window.addEventListener("resize", resize);
    canvas.addEventListener("webglcontextlost", contextLost);
    const observer = window.ResizeObserver ? new window.ResizeObserver(resize) : null;
    observer?.observe(canvas);
    resize(); frame = requestAnimationFrame(render);
    return {
      reset() { brightness = 0.56; for (const name of Object.keys(bands)) bands[name] = 0; previousTime = null; },
      destroy() {
        if (disposed) return;
        disposed = true; cancelAnimationFrame(frame);
        window.removeEventListener("resize", resize); canvas.removeEventListener("webglcontextlost", contextLost);
        observer?.disconnect(); disposeWebGL(); fallback?.remove(); fallback = fallbackContext = null; canvas.hidden = false;
      },
    };
  };
})();
