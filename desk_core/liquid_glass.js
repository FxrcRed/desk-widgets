// Single-surface optics adapted from unzoid/liquid-glass (MIT, see liquid_glass.LICENSE).
// https://github.com/unzoid/liquid-glass/tree/34a4e2a8af3003874159ad4a80c8674e771f8ef0/packages/liquid-glass/src
(() => {
  "use strict";
  const presets = {
    dark: {
      frost: 10.0, gamma: 0.80, bezel: 20.0, bezel_ratio: 0.25, pull_cap: 1.0,
      dispersion: 0.0, rim_sharp: 0.0, lift: 30/255, gain: 0.83, curve: 0.405, saturation: 1.30,
      shine: 0.275, sheen: 0.0825, hairline: 0.38, hairline_cap: 0.0,
    },
    light: {
      frost: 6.8, gamma: 1.22, bezel: 20.0, bezel_ratio: 0.28, pull_cap: 1.1,
      dispersion: 0.10, rim_sharp: 0.16, lift: 0.25, gain: 0.76, curve: 0.06, saturation: 1.36,
      shine: 0.23, sheen: 0.095, hairline: 0.34, hairline_cap: 0.22,
    },
    clear: {
      frost: 3.0, gamma: 1.00, bezel: 20.0, bezel_ratio: 0.36, pull_cap: 1.3,
      dispersion: 0.22, rim_sharp: 0.0, lift: 0.0, gain: 1.0, curve: 0.0, saturation: 1.00,
      shine: 0.22, sheen: 0.09, hairline: 0.34, hairline_cap: 0.18,
    },
  };

  const vertex = `#version 300 es
    out vec2 uv;
    void main() {
      uv = vec2((gl_VertexID << 1) & 2, gl_VertexID & 2);
      gl_Position = vec4(uv * 2.0 - 1.0, 0.0, 1.0);
    }`;

  // FBOs keep the JPEG's top row at v=0. Encode before averaging, decode after
  // the final filtered lookup (including ambient reflections).
  const frost = `#version 300 es
    precision highp float;
    in vec2 uv;
    out vec4 color;
    uniform sampler2D uSource;
    uniform vec2 uStep;
    uniform float uGamma, uSigma;
    void main() {
      vec3 sum = vec3(0.0);
      if (uSigma == 0.0) {
        for (int y = 0; y < 4; ++y) for (int x = 0; x < 4; ++x) {
          vec2 at = uv + (vec2(x,y) - 1.5) * uStep * 0.25;
          sum += pow(texture(uSource, at).rgb, vec3(uGamma));
        }
        sum *= 0.0625;
      } else {
        float norm = 1.0;
        sum = texture(uSource, uv).rgb;
        for (int i = 1; i <= 12; ++i) {
          if (float(i) > ceil(3.0 * uSigma)) break;
          float x = float(i) / uSigma;
          float w = exp(-0.5 * x * x);
          vec2 delta = float(i) * uStep;
          sum += w * (texture(uSource, uv + delta).rgb + texture(uSource, uv - delta).rgb);
          norm += 2.0 * w;
        }
        sum /= norm;
      }
      color = vec4(sum, 1.0);
    }`;

  const surface = `#version 300 es
    precision highp float;
    in vec2 uv;
    out vec4 color;
    uniform sampler2D uBackdrop, uFrost;
    uniform vec2 uSize, uOrigin, uInvScreen, uLight;
    uniform float uPixel, uInvGamma;
    uniform vec4 uFace, uLighting, uLens; // band, maximum pull, dispersion, rim sharpness
    const float SQUIRCLE = 0.8125;
    const float BEVEL = 1.2, SHADE_DEPTH = 18.0, SHEEN_DEPTH = 6.0;
    const float SHADE = 0.019, HAIRLINE_WIDTH = 0.85;
    const vec3 LUMA = vec3(0.2126, 0.7152, 0.0722);

    // All four shells fit a full 22px continuous corner. Fold only the angle
    // into one octant. Its circular middle has zero slope on both diagonals.
    float squircle(vec2 p, vec2 h, out vec2 n) {
      const float r = 22.0;
      vec2 q = abs(p) - (h - r);
      float major = max(q.x,q.y), minor = min(q.x,q.y);
      float d = major - r;
      n = q.x > q.y ? vec2(1,0) : vec2(0,1);
      if (major > 0.0 && minor >= -SQUIRCLE * major) {
        float span = length(q);
        vec2 unit = q / span;
        float rho = 1.0, slope = 0.0;
        if (minor < 0.7421 * major) {
          // Hermite fit to the continuous transition and its analytic derivative.
          float u = clamp((atan(major,minor) - 0.932660263) * 0.757316094, 0.0, 1.0);
          float v = 1.0 - u;
          float bump = u*u*v*v, k = -0.0616609565 + 0.5811269*u;
          rho += u*u*((3.0-2.0*u)*0.28847051 - v*1.38235843) + k*bump;
          slope = u*(6.0*v*0.28847051 + (3.0*u-2.0)*1.38235843)
                + k*2.0*u*v*(v-u) + 0.5811269*bump;
          slope *= (q.y > q.x ? 0.757316094 : -0.757316094) / rho;
        }
        float inv = inversesqrt(1.0 + slope*slope);
        n = (unit - slope * vec2(-unit.y,unit.x)) * inv;
        d = max(d, (span - r*rho) * inv);
      }
      n *= sign(p);
      return d;
    }

    float coverage(float d) {
      return 1.0 - smoothstep(-0.8*uPixel, 0.8*uPixel, d);
    }
    float rimCoverage(float d, float width) {
      float a = coverage(d - 0.173*width) + coverage(d - 0.827*width);
      return max((7.0*a + 16.0*coverage(d - 0.5*width))/30.0 - coverage(d), 0.0);
    }
    vec3 sharpAt(vec2 p) { return textureLod(uBackdrop, (p+uOrigin)*uInvScreen, 0.0).rgb; }
    vec3 frostAt(vec2 p) { return textureLod(uFrost, (p+uOrigin)*uInvScreen, 0.0).rgb; }
    vec3 decode(vec3 c) { return pow(c, vec3(uInvGamma)); }
    float chromaOf(vec3 c) { return max(c.r,max(c.g,c.b)) - min(c.r,min(c.g,c.b)); }

    vec3 face(vec3 c) {
      if (uFace.x == 0.0) return c;
      float l = dot(c,LUMA);
      float tl = uFace.x + l * (uFace.y - uFace.z * l);
      float saturation = uFace.w * (1.0 - 0.35 * smoothstep(0.12, 0.72, chromaOf(c)));
      return clamp(tl + (c-l) * saturation, 0.0, 1.0);
    }

    float lensProfile(float within, float band) {
      float t = clamp(within/band, 0.0, 1.0);
      return 1.0 - sqrt(t * (2.0 - t));
    }
    vec3 refractFace(vec2 p, vec2 n, float within, float halfMin) {
      float rim = lensProfile(within, uLens.x);
      float pull = uLens.y * rim;
      vec2 shift = -n * pull;
      float spread = uLens.z * rim;
      vec2 green = p + shift, red = green - shift*spread, blue = green + shift*spread;
      vec3 c = frostAt(green);
      if (spread > 0.001) c = vec3(frostAt(red).r,c.g,frostAt(blue).b);
      c = decode(c);
      float share = uLens.w * rim;
      if (share > 0.001) {
        vec3 detail = spread > 0.001
          ? vec3(sharpAt(red).r,sharpAt(green).g,sharpAt(blue).b) : sharpAt(green);
        c = mix(c, detail, share);
      }
      c = face(c);
      if (uFace.x > 0.0 && within < 1.0) {
        float outer = max(16.0, halfMin*0.5) * lensProfile(within, max(16.0, halfMin*0.4));
        c = mix(c, decode(frostAt(p+n*outer)), 0.6*(1.0-within));
      }
      return c;
    }

    vec3 finish(vec3 c, vec2 n, float d, float depth, float cover) {
      float facing = dot(n,uLight);
      float alignment = abs(facing);
      float bump = smoothstep(0.0,7.0,depth) * (1.0-smoothstep(7.0,SHADE_DEPTH,depth));
      float flank = (1.0-alignment) * (1.0-smoothstep(5.0,17.0,depth));
      c *= 1.0 - SHADE * (max(facing,0.0)*bump + flank);
      float shine = alignment*alignment*alignment;
      c += (1.0-c) * uLighting.y * shine * max(0.0,1.0-depth/SHEEN_DEPTH);
      float bevel = rimCoverage(-d, 0.85*BEVEL) / max(cover,0.0001);
      return min(c + uLighting.x * shine * bevel, vec3(1.0));
    }

    vec3 ambientRim(vec3 c, vec2 edge, vec2 n, float d, float cover, float wash, vec2 h) {
      vec2 ray = n * 60.0, side = vec2(-ray.y,ray.x);
      vec3 nearby = decode(0.30*frostAt(edge+0.33*ray)
        + 0.19*(frostAt(edge+0.60*ray-0.16*side) + frostAt(edge+0.60*ray+0.16*side))
        + 0.16*(frostAt(edge+0.91*ray-0.27*side) + frostAt(edge+0.91*ray+0.27*side)));
      float chroma = chromaOf(nearby);
      if (chroma > 0.008) {
        vec3 delta = max(nearby-decode(frostAt(edge)), vec3(0.0));
        float peak = max(delta.r,max(delta.g,delta.b));
        vec3 spill = delta * inversesqrt(0.05+peak) * smoothstep(0.008,0.075,chroma);
        float lateral = dot((edge-uSize*0.5)/h,vec2(-n.y,n.x));
        float glint = 1.0-smoothstep(0.0,0.75,abs(lateral));
        float bevel = rimCoverage(-d,BEVEL) / max(cover,0.0001);
        c += (1.0-c)*spill*(0.30*wash*wash + (0.66+0.20*glint)*bevel);
      }
      return c;
    }

    void main() {
      vec2 p = vec2(uv.x,1.0-uv.y)*uSize;
      // Reserve the outside stroke inside the transparent client rectangle.
      vec2 h = uSize*0.5 - HAIRLINE_WIDTH;
      vec2 n;
      float d = squircle(p-uSize*0.5, h, n);
      float cover = coverage(d);
      float line = 0.0;
      if (cover < 1.0) {
        float strength = uLighting.z * mix(uLighting.w,1.0,1.0-abs(n.y));
        line = rimCoverage(d,HAIRLINE_WIDTH) * min(strength/max(dot(sharpAt(p),LUMA),0.35),0.9);
      }
      vec3 c = vec3(0.0);
      if (d <= -max(uLens.x,SHADE_DEPTH)) {
        c = face(decode(frostAt(p)));
      } else if (cover > 0.0) {
        float depth = max(-d,0.0);
        c = refractFace(p,n,depth,min(h.x,h.y));
        c = finish(c,n,d,depth,cover);
        if (depth < 12.0) c = ambientRim(c,p-d*n,n,d,cover,1.0-depth/12.0,h);
      }
      color = vec4(c*cover, cover + line);
    }`;

  function renderer(gl) {
    function shader(type, source) {
      const s = gl.createShader(type);
      gl.shaderSource(s, source);
      gl.compileShader(s);
      if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw Error(gl.getShaderInfoLog(s));
      return s;
    }
    function program(source) {
      const id = gl.createProgram();
      for (const s of [shader(gl.VERTEX_SHADER, vertex), shader(gl.FRAGMENT_SHADER, source)]) {
        gl.attachShader(id, s);
        gl.deleteShader(s);
      }
      gl.linkProgram(id);
      if (!gl.getProgramParameter(id, gl.LINK_STATUS)) throw Error(gl.getProgramInfoLog(id));
      const uniforms = { id };
      for (let i = 0; i < gl.getProgramParameter(id, gl.ACTIVE_UNIFORMS); i++) {
        const { name } = gl.getActiveUniform(id, i);
        uniforms[name] = gl.getUniformLocation(id, name);
      }
      return uniforms;
    }
    function texture() {
      const tex = gl.createTexture();
      gl.bindTexture(gl.TEXTURE_2D, tex);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
      return tex;
    }
    const blur = program(frost), main = program(surface);
    const backdrop = texture(), scratch = texture(), blurred = texture();
    const fbo = gl.createFramebuffer();
    let uploaded, material, screenW, screenH;
    gl.useProgram(main.id);
    gl.uniform1i(main.uBackdrop, 0);
    gl.uniform1i(main.uFrost, 1);

    function prepare(image, wp, preset) {
      const { screen_lw: sw, screen_lh: sh } = wp;
      const w = Math.ceil(sw / 4), h = Math.ceil(sh / 4);
      gl.activeTexture(gl.TEXTURE0);
      if (uploaded !== image) {
        gl.bindTexture(gl.TEXTURE_2D, backdrop);
        gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, image);
      }
      for (const tex of [scratch, blurred]) {
        gl.bindTexture(gl.TEXTURE_2D, tex);
        gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA8, w, h, 0, gl.RGBA, gl.UNSIGNED_BYTE, null);
      }
      gl.useProgram(blur.id);
      gl.viewport(0, 0, w, h);
      gl.bindFramebuffer(gl.FRAMEBUFFER, fbo);
      gl.uniform1f(blur.uGamma, preset.gamma);
      gl.uniform1i(blur.uSource, 0);
      function pass(input, output, dx, dy, sigma) {
        gl.bindTexture(gl.TEXTURE_2D, input);
        gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, output, 0);
        if (gl.checkFramebufferStatus(gl.FRAMEBUFFER) !== gl.FRAMEBUFFER_COMPLETE) {
          throw Error("Incomplete frost framebuffer");
        }
        gl.uniform2f(blur.uStep, dx, dy);
        gl.uniform1f(blur.uSigma, sigma);
        gl.drawArrays(gl.TRIANGLES, 0, 3);
      }
      pass(backdrop, blurred, 1/w, 1/h, 0);
      pass(blurred, scratch, 1/w, 0, preset.frost * w/sw);
      pass(scratch, blurred, 0, 1/h, preset.frost * h/sh);
      gl.bindFramebuffer(gl.FRAMEBUFFER, null);
      gl.bindTexture(gl.TEXTURE_2D, backdrop);
      gl.activeTexture(gl.TEXTURE1);
      gl.bindTexture(gl.TEXTURE_2D, blurred);
      gl.useProgram(main.id);
      gl.uniform1f(main.uInvGamma, 1/preset.gamma);
      gl.uniform4f(main.uFace, preset.lift, preset.gain, preset.curve, preset.saturation);
      gl.uniform4f(main.uLighting, preset.shine, preset.sheen, preset.hairline, preset.hairline_cap);
      uploaded = image;
      material = preset;
      screenW = sw;
      screenH = sh;
    }

    let width, height, scale;
    return (image, wp, preset, w, h, angle) => {
      const changed = uploaded !== image || material !== preset ||
        screenW !== wp.screen_lw || screenH !== wp.screen_lh;
      if (changed) prepare(image, wp, preset);
      const dpr = wp.dpr || window.devicePixelRatio;
      if (changed || w !== width || h !== height || scale !== dpr) {
        width = w;
        height = h;
        scale = dpr;
        const pw = Math.max(1, Math.round(w*dpr)), ph = Math.max(1, Math.round(h*dpr));
        if (gl.canvas.width !== pw) gl.canvas.width = pw;
        if (gl.canvas.height !== ph) gl.canvas.height = ph;
        gl.viewport(0, 0, pw, ph);
        gl.uniform2f(main.uSize, w, h);
        gl.uniform1f(main.uPixel, 1/dpr);
        const shorter = Math.min(w, h);
        gl.uniform4f(main.uLens, Math.min(preset.bezel, shorter * preset.bezel_ratio),
          Math.min(60, shorter * 0.5 * preset.pull_cap), preset.dispersion, preset.rim_sharp);
      }
      gl.uniform2f(main.uOrigin, wp.win_lx, wp.win_ly);
      gl.uniform2f(main.uInvScreen, 1/wp.screen_lw, 1/wp.screen_lh);
      gl.uniform2f(main.uLight, Math.sin(angle), -Math.cos(angle));
      gl.drawArrays(gl.TRIANGLES, 0, 3);
      // Never force a GPU round trip on a drag or hover.
      if (changed && gl.getError() !== gl.NO_ERROR) throw Error("Glass draw failed");
    };
  }

  const root = document.documentElement;
  const layer = document.querySelector(".glass-wallpaper-layer");
  const shell = layer.parentElement;
  const canvas = document.createElement("canvas");
  canvas.className = "liquid-glass";
  canvas.setAttribute("aria-hidden", "true");
  shell.prepend(canvas);
  let width = shell.clientWidth, height = shell.clientHeight;
  let wp, image, render, requested, preset;
  let lost = false, disabled = false;
  let angle = 0, target = 0, frame = 0, last = 0;

  function fallback() {
    root.classList.remove("webgl-glass");
    cancelAnimationFrame(frame);
    angle = target = frame = last = 0;
  }
  function draw() {
    if (!image || !render || lost || disabled || !wp?.ok || !width || !height) return;
    try {
      render(image, wp, preset, width, height, angle);
      if (!root.classList.contains("webgl-glass")) root.classList.add("webgl-glass");
    } catch (error) {
      disabled = true;
      fallback();
      console.error("Liquid Glass", error);
    }
  }
  function initialize() {
    if (render || disabled || lost) return;
    const gl = canvas.getContext("webgl2", {
      alpha: true, premultipliedAlpha: true, antialias: false, depth: false, stencil: false,
    });
    if (!gl) {
      disabled = true;
      return;
    }
    try {
      render = renderer(gl);
    } catch (error) {
      disabled = true;
      console.error("Liquid Glass", error);
    }
  }
  canvas.addEventListener("webglcontextlost", e => {
    e.preventDefault();
    lost = true;
    render = null;
    fallback();
  });
  canvas.addEventListener("webglcontextrestored", () => {
    lost = disabled = false;
    initialize();
    draw();
  });

  async function load(version) {
    requested = version;
    // Keep the last good surface composited while the replacement decodes.
    try {
      const uri = await window.pywebview.api.get_wallpaper_data();
      if (version !== requested) return;
      if (!uri?.startsWith("data:image/jpeg;base64,")) throw Error("Wallpaper unavailable");
      const next = new Image();
      next.src = uri;
      await next.decode();
      if (version !== requested) return;
      image = next; // retained for context restoration without another bridge transfer
      draw();
    } catch (error) {
      if (version !== requested) return;
      requested = image = null;
      fallback();
      console.warn("Wallpaper load", error);
    }
  }

  function sync(next) {
    // A queued host state can arrive after a newer wallpaper push.
    if (!next || next.version < wp?.version) return;
    const style = layer.style;
    const nextPreset = presets[root.dataset.theme] || presets.dark;
    const resized = next.screen_lw !== wp?.screen_lw || next.screen_lh !== wp?.screen_lh;
    const moved = next.win_lx !== wp?.win_lx || next.win_ly !== wp?.win_ly;
    const changed = moved || resized || next.dpr !== wp?.dpr || preset !== nextPreset || !wp?.ok;
    if (!changed && next.ok && requested === next.version) return;
    if (resized) {
      style.setProperty("--wp-w", next.screen_lw + "px");
      style.setProperty("--wp-h", next.screen_lh + "px");
    }
    if (moved) {
      style.setProperty("--wp-x", -next.win_lx + "px");
      style.setProperty("--wp-y", -next.win_ly + "px");
    }
    if (next.version !== wp?.version || next.ok !== wp?.ok) {
      style.backgroundImage = next.ok ? 'url("wallpaper_blur.jpg?v=' + next.version + '")' : "none";
    }
    wp = { ...next };
    preset = nextPreset;
    if (!wp.ok) {
      requested = image = null;
      fallback();
      return;
    }
    initialize();
    if (!disabled && requested !== wp.version && window.pywebview?.api?.get_wallpaper_data) {
      load(wp.version);
    } else if (changed) draw();
  }
  window.LiquidGlass = { sync };
  new ResizeObserver(([{ contentRect }]) => {
    if (width === contentRect.width && height === contentRect.height) return;
    width = contentRect.width;
    height = contentRect.height;
    draw();
  }).observe(shell);

  function tick(now) {
    frame = 0;
    const dt = last ? Math.min((now-last)/1000, 0.032) : 1/60;
    last = now;
    // Monotone decay avoids overshooting the rim when the pointer reverses.
    angle += (target - angle) * (1 - Math.exp(-18 * dt));
    if (Math.abs(target-angle) < 0.002) {
      angle = target;
      last = 0;
    } else frame = requestAnimationFrame(tick);
    draw();
  }
  function aim(value) {
    target = value;
    if (!frame && Math.abs(angle-target) >= 0.002) frame = requestAnimationFrame(tick);
  }
  shell.addEventListener("pointermove", e => {
    if (!width || !height || e.buttons || e.target.closest(
      "button, input, select, textarea, label, a, [role=button], [data-resize], .top-actions, .segmented, .ctx-menu, .bar-hit, .c-ddl-row, .compact-health-main, .pelvic-row"
    )) return;
    const x = e.clientX/width, y = e.clientY/height;
    if (root.classList.contains("webgl-glass")) {
      aim((x - 0.5) * (0.8 - 0.3*y));
    } else {
      shell.style.setProperty("--mx", x*100 + "%");
      shell.style.setProperty("--my", y*100 + "%");
      shell.style.setProperty("--sheen-opacity", "1");
    }
  });
  shell.addEventListener("pointerleave", () => {
    shell.style.setProperty("--sheen-opacity", "0");
    aim(0);
  });
})();
