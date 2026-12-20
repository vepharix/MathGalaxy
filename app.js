/* Nebula preview for model 2.0, drawn with WebGL. Colours, glow and fog belong to this app only. */
(function () {
  "use strict";
  // D and R are kept as columns, with the relations of each star found by position: half a million relation
  // objects would cost most of the page's memory. of(i) lists the relations of star i in the data's order.
  function grouped(size, ...ends) {
    const start = new Uint32Array(size + 1);
    for (const end of ends) for (const i of end) start[i + 1]++;
    for (let i = 0; i < size; i++) start[i + 1] += start[i];
    const next = start.slice(), list = new Uint32Array(start[size]);
    for (let k = 0; k < ends[0].length; k++) for (const end of ends) list[next[end[k]]++] = k;
    return (i) => list.subarray(start[i], start[i + 1]);
  }
  // Relations come packed (_viewer_payload in cli.py): `order` lists the stars by id; for each in turn, counts says
  // how many relations start there, gaps the steps between their other ends in that order, codes value * 4 + flags.
  // Saved versions before that hold a flat list of [a, b, value, flags].
  function relations(order, packed, flat, size) {
    const length = packed ? packed.codes.length : flat.length / 4;
    const from = new Uint32Array(length), to = new Uint32Array(length), value = new Uint16Array(length), flags = new Uint8Array(length);
    if (packed) {
      let k = 0;
      packed.counts.forEach((count, i) => {
        for (let at = 0, end = k + count; k < end; k++) {
          at += packed.gaps[k];
          from[k] = order[i]; to[k] = order[at]; value[k] = packed.codes[k] >> 2; flags[k] = packed.codes[k] & 3;
        }
      });
    } else for (let k = 0; k < length; k++) { from[k] = flat[4 * k]; to[k] = flat[4 * k + 1]; value[k] = flat[4 * k + 2]; flags[k] = flat[4 * k + 3]; }
    return { length, from, to, value, flags, size };
  }
  function readRelations(data) {
    const size = data.nodes.length, { order, D, R } = data.links || {};
    return {
      H: data.H || order.flatMap((i) => data.nodes[i].parents.map((p) => ({ broader: p.id, narrower: data.nodes[i].id, share: p.share, primary: p.id === data.nodes[i].primaryParent }))),
      D: relations(order, D, data.Dflat, size),  // value in hundredths; flags 1 strong, 2 displayed
      R: relations(order, R, data.Rflat, size),  // value in thousandths; flags 1 excluded, 2 used by the layout
    };
  }
  // On phones use the other side of a star near the right edge. Long names fit above it.
  function labelBox(p, gap, width, height, screen, inset) {
    const box = { x: p.x + gap, y: p.y, w: width, h: height };
    if (!inset || box.x + width <= screen - inset) return box;
    box.x = p.x - gap - width;
    if (box.x < inset) {
      box.w = Math.min(width, screen - 2 * inset);
      box.x = Math.max(inset, Math.min(screen - inset - box.w, p.x - box.w / 2));
      box.y -= height + gap;
    }
    return box;
  }

  function starLink(href, id) {
    const url = new URL(href), data = url.searchParams.get("data");
    // Keep the dataset, but never forward a proof (it would take the camera), dev flags or unrelated parameters.
    url.search = url.hash = url.username = url.password = "";
    if (data) url.searchParams.set("data", data);
    url.searchParams.set("star", id);
    const local = url.protocol === "file:" || /^(localhost|127\..*|\[::1\]|0\.0\.0\.0)$/.test(url.hostname);
    return { href: url.href, local };
  }

  function descriptionZh(language, id, routes) {
    const text = routes?.descriptionsZh?.[id];
    return language === "zh" && typeof text === "string" ? text.trim() : "";
  }

  if (typeof module !== "undefined" && module.exports) {
    module.exports = { readRelations, grouped, starLink, descriptionZh, labelBox };
    return;
  }

  const data = window.KNOWLEDGE_GALAXY_NEBULA;
  const canvas = document.getElementById("sky");
  const info = document.getElementById("info");
  // Problems are reported on the opening screen, which stays up.
  const fail = (message) => (window.__loadStatus ? window.__loadStatus(message, null, true) : alert(message));
  if (!data) {
    fail("缺少星表数据：请先运行 build-math-nebula，或检查 ?data= 参数。");
    return;
  }

  const nodes = data.nodes;
  const { H, D, R } = readRelations(data);
  data.links = data.Dflat = data.Rflat = null;  // read once; the columns replace them
  const indexOf = new Map(nodes.map((n, i) => [n.id, i]));
  const byId = new Map(nodes.map((n) => [n.id, n]));
  const kids = new Map();
  for (const n of nodes) {
    if (n.primaryParent) {
      if (!kids.has(n.primaryParent)) kids.set(n.primaryParent, []);
      kids.get(n.primaryParent).push(n);
    }
  }
  // Connections of each node: H (parents, children), D in/out, R.
  const dOut = grouped(nodes.length, D.from), dIn = grouped(nodes.length, D.to), rOf = grouped(nodes.length, R.from, R.to);
  const strongOut = (n) => dOut(indexOf.get(n.id)).filter((k) => D.flags[k] & 1);
  // Magnitude: a star is bright when it holds many members or much is built directly on it.
  const magnitude = new Map(nodes.map((n) => [n.id, Math.log10(1 + n.mass + strongOut(n).length)]));
  // Two kinds of star. Concepts are diffuse stars: a soft halo that grows with what they hold (H members).
  // Theorems are compact stars: a sharp point with no halo. Importance is brightness only, ranked inside
  // each kind separately and put on one scale, so the brightest theorem shines like the brightest concept.
  const COMPACT = new Set(["theorem", "result", "axiom"]);
  const compact = (n) => COMPACT.has(n.kind);
  const rank = new Map();
  for (const group of [nodes.filter(compact), nodes.filter((n) => !compact(n))]) {
    group.sort((a, b) => magnitude.get(a.id) - magnitude.get(b.id) || (a.id < b.id ? -1 : 1));
    group.forEach((n, i) => rank.set(n.id, group.length > 1 ? i / (group.length - 1) : 1));
  }
  // Famous theorems (mathlib docs/1000.yaml) shine near the top of the scale: fame comes from the outside
  // list, not from how often Lean uses them (their in-degree is 0-10).
  const FAMOUS = "1000-theorems";
  for (const n of nodes) if (n.origin === FAMOUS) rank.set(n.id, 0.88 + 0.12 * rank.get(n.id));
  const maxMass = Math.max(...nodes.map((n) => n.mass));
  const haloOf = (n) => (compact(n) ? 0 : 0.15 + 0.85 * Math.log(1 + n.mass) / Math.log(1 + maxMass));

  const rootOf = (n) => { while (n.primaryParent) n = byId.get(n.primaryParent); return n; };
  const roots = nodes.filter((n) => !n.primaryParent).sort((a, b) => b.mass - a.mass);
  // Base hue of each nebula: spread by the golden angle in order of size, so no two nebulae share one.
  const hueOf = new Map(roots.map((r, i) => [r.id, (212 + 137.508 * i) % 360]));
  // Option "galaxy band": the order of the fields in a chain of ties, filled in once the ties are known.
  const maxLevel = Math.max(...nodes.map((n) => n.level));
  const maxRadius = Math.max(...nodes.map((n) => n.radius));
  const config = data.configuration;

  const state = { yaw: 0.6, pitch: 0.35, zoom: 1, target: [0, 0, 0], expand: maxLevel + 1, fog: 0.8,
    showH: true, showD: false, showR: false, spin: nodes.length <= 300, selected: null,
    labels: "some", language: "zh", colour: "ties", speed: 1, tour: false, presenting: false,
    proofDim: new URLSearchParams(location.search).get("dim") !== "0",  // while a proof plays, dim the stars it does not touch
    eye: null };  // eye: camera distance from the target while a proof flies through the map; null is the usual far view
  let proof = null;  // proof-route player from route.js, attached below
  const el = (id) => document.getElementById(id);
  el("expand").max = String(maxLevel + 1);
  const nameOf = (n) => (state.language === "zh" ? n.nameZh || n.name : n.name);

  function visibleAnchor(n) {
    // A node is shown as a star when every ancestor on its primary chain is expanded.
    let anchor = n;
    let cur = n;
    while (cur.primaryParent) {
      const parent = byId.get(cur.primaryParent);
      if (parent.level >= state.expand) anchor = parent;
      cur = parent;
    }
    return anchor;
  }

  // The view orbits state.target from a camera eye() away: far by default (a near-flat view that zoom only
  // magnifies), near while a proof flies through the map, where perspective is strong and the zoom is set
  // from the eye distance for a fixed field of view. Points behind the camera are marked front: false.
  const eye = () => state.eye || maxRadius * 3.2;
  // What project() needs of the view. A loop over many points reads it once and passes it along.
  function viewNow() {
    const camera = eye();
    return { target: state.target, cy: Math.cos(state.yaw), sy: Math.sin(state.yaw), cp: Math.cos(state.pitch), sp: Math.sin(state.pitch),
      camera, size: span() * state.zoom * camera, midX: canvas.width / 2, midY: canvas.height / 2 };
  }
  function project(p, view = viewNow()) {
    const { target, cy, sy, cp, sp, camera, size, midX, midY } = view;
    const px = p.x - target[0], py = p.y - target[1], z0 = p.z - target[2];
    const x1 = px * cy - py * sy;
    const y1 = px * sy + py * cy;
    const y2 = y1 * cp - z0 * sp;
    const z2 = y1 * sp + z0 * cp;
    // Camera on the -y side looking toward +y: screen right = +x, up = +z, a right-handed view (not mirrored).
    const scale = size / (maxRadius * (camera + y2));
    return { x: midX + x1 * scale, y: midY - z2 * scale, s: scale, depth: y2, front: camera + y2 > camera * 0.01 };
  }

  // Screen radius of the whole map in device pixels: a bit larger on a portrait screen, where the width is short.
  function span() { return Math.min(canvas.width, canvas.height) * (canvas.width < canvas.height ? 0.6 : 0.42); }
  function resize() {
    const dpr = window.devicePixelRatio || 1;
    for (const c of [canvas, overlay]) {
      c.width = innerWidth * dpr;
      c.height = innerHeight * dpr;
    }
  }

  // WebGL renderer: geometry lives in one GPU buffer that is rebuilt only when visibility changes
  // (expand level, fog, toggles, selection); rotation and zoom only change uniforms.
  const gl = canvas.getContext("webgl2", { antialias: true, premultipliedAlpha: false })
    || canvas.getContext("webgl", { antialias: true, premultipliedAlpha: false });
  const overlay = document.createElement("canvas");
  overlay.id = "labels";
  overlay.style.cssText = "position:fixed;inset:0;width:100%;height:100%;pointer-events:none";
  canvas.after(overlay);
  const octx = overlay.getContext("2d");
  if (!gl) { fail("此浏览器不支持 WebGL。"); return; }
  // Kinds: 0 fog (size in world units), 1 star (size packs rank and halo), 2 ring (size in pixels), 3 line.
  const VERT = `
    attribute vec3 a_pos; attribute vec4 a_color; attribute float a_size; attribute float a_kind;
    uniform vec4 u_view; uniform vec3 u_target; uniform float u_camera, u_scale, u_star, u_maxPoint, u_gain, u_px; uniform vec2 u_canvas;
    varying vec4 v_color; varying float v_kind, v_core, v_halo, v_light, v_pixel;
    void main() {
      vec3 p = a_pos - u_target;
      float z0 = p.z;
      float x1 = p.x * u_view.x - p.y * u_view.y;
      float y1 = p.x * u_view.y + p.y * u_view.x;
      float y2 = y1 * u_view.z - z0 * u_view.w;
      float z2 = y1 * u_view.w + z0 * u_view.z;
      float w = u_camera + y2, near = u_camera * 0.01;
      float s = u_scale / max(w, near);
      // Homogeneous w clips whatever lies behind the near plane (only possible with a near camera).
      gl_Position = vec4(x1 * u_scale / (u_canvas.x * 0.5), z2 * u_scale / (u_canvas.y * 0.5), w - 2.0 * near, w);
      v_color = a_color; v_kind = a_kind;
      float d = (u_camera + y2) / u_camera;  // distance from the camera, relative to the orbit centre's
      if (a_kind < 0.5) { gl_PointSize = clamp(a_size * s * 2.0, 2.0, u_maxPoint); v_color.a *= clamp(pow(d, -2.0), 0.35, 2.5); return; }
      if (a_kind > 1.5) { gl_PointSize = clamp(a_size * u_star, 2.0, u_maxPoint); return; }
      // a_size = rank + 2 * round(50 * halo): rank in [0, 1] inside the star's kind, halo 0 for compact stars.
      float hq = floor(a_size * 0.5);
      float rank = a_size - 2.0 * hq;
      float halo = hq / 50.0;
      // Light: about 1.8 orders of magnitude from the faintest to the brightest of a kind; zooming in brings
      // the view nearer, so everything brightens (as the square root of the zoom, keeping the contrast); distance falls off close to an inverse cube with a floor.
      float light = 1.4 * pow(10.0, 1.8 * (rank - 1.0)) * u_gain * clamp(pow(d, -3.0), 0.2, 3.5);
      // Size follows the zoom a little and blooms with light above saturation; the halo is the diffuse part.
      float core = u_px * sqrt(1.0 + 0.35 * max(light - 1.0, 0.0));
      // Diffuse stars spread a halo; compact stars need room for their thin four-point spikes.
      // Seen from afar (zoom below 1, u_gain = sqrt(zoom)) halos shrink further, so crowded fields do not merge.
      float far = clamp(u_gain, 0.5, 1.0);
      float glow = halo > 0.0 ? core * (2.0 + 5.0 * halo * far) : core * (3.0 + 1.2 * min(light, 2.0));
      float size = clamp(2.0 * glow, 3.0, u_maxPoint);
      gl_PointSize = size;
      v_core = 2.0 * core / size;
      v_pixel = 2.0 / size;
      v_halo = halo;
      v_light = light;
    }`;
  const FRAG = `
    precision mediump float; uniform float u_white; varying vec4 v_color; varying float v_kind, v_core, v_halo, v_light, v_pixel;
    void main() {
      if (v_kind > 2.5) { gl_FragColor = v_color; return; }
      float r = length(gl_PointCoord * 2.0 - 1.0);
      if (r > 1.0) discard;
      if (v_kind < 0.5) { gl_FragColor = vec4(v_color.rgb, v_color.a * exp(-r * r * 3.5) * (1.0 - r)); return; }
      if (v_kind > 1.5) { gl_FragColor = vec4(v_color.rgb, v_color.a * smoothstep(0.78, 0.88, r) * (1.0 - smoothstep(0.94, 1.0, r))); return; }
      // Diffuse star (concept): a soft core inside a halo that grows with its members.
      // Compact star (theorem): a hard, white-hot point with thin four-point spikes and no halo.
      vec2 q = gl_PointCoord * 2.0 - 1.0;
      float core, glow;
      if (v_halo > 0.0) {
        core = exp(-pow(r / v_core, 2.0) * 2.2) * min(v_light, 1.0);
        glow = (0.12 + 0.24 * v_halo) * exp(-r * r * 4.0) * (1.0 - r) * min(v_light, 3.0);
      } else {
        core = (1.0 - smoothstep(v_core * 0.35, v_core * 0.8, r)) * min(v_light, 1.2);
        float w = 0.7 * v_pixel;
        float spikes = exp(-pow(q.y / w, 2.0)) * pow(1.0 - abs(q.x), 3.0) + exp(-pow(q.x / w, 2.0)) * pow(1.0 - abs(q.y), 3.0);
        glow = 0.8 * spikes * min(v_light, 1.5);
      }
      // u_white 1: white-hot cores, the colour in the halo; lower in the galaxy band, whose star colours must show.
      vec3 rgb = mix(v_color.rgb, vec3(1.0), (v_halo > 0.0 ? 0.55 : 0.8) * u_white);
      gl_FragColor = vec4((rgb * core + v_color.rgb * glow) * v_color.a, 1.0);
    }`;
  function compile(type, source) {
    const shader = gl.createShader(type);
    gl.shaderSource(shader, source);
    gl.compileShader(shader);
    if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(shader));
    return shader;
  }
  const program = gl.createProgram();
  gl.attachShader(program, compile(gl.VERTEX_SHADER, VERT));
  gl.attachShader(program, compile(gl.FRAGMENT_SHADER, FRAG));
  gl.linkProgram(program);
  gl.useProgram(program);
  const uniforms = Object.fromEntries(["u_view", "u_target", "u_camera", "u_scale", "u_star", "u_maxPoint", "u_canvas", "u_gain", "u_px", "u_white"]
    .map((n) => [n, gl.getUniformLocation(program, n)]));
  function bindLayout(prog, buf, fields) {
    const stride = fields.reduce((a, f) => a + f[1], 0);
    for (let i = 0; i < 16; i++) gl.disableVertexAttribArray(i);
    gl.bindBuffer(gl.ARRAY_BUFFER, buf);
    let offset = 0;
    for (const [name, size] of fields) {
      const at = gl.getAttribLocation(prog, name);
      if (at >= 0) { gl.enableVertexAttribArray(at); gl.vertexAttribPointer(at, size, gl.FLOAT, false, stride * 4, offset * 4); }
      offset += size;
    }
  }
  const buffer = gl.createBuffer();
  const STRIDE = 9, FIELDS = [["a_pos", 3], ["a_color", 4], ["a_size", 1], ["a_kind", 1]];
  bindLayout(program, buffer, FIELDS);

  const maxPoint = gl.getParameter(gl.ALIASED_POINT_SIZE_RANGE)[1];

  // Fog is summed into its own half-resolution float layer and then tone-mapped onto the sky with
  // 1 - exp(-x): faint fog looks as before, while dense overlaps brighten gradually instead of clipping to white.
  // Needs WebGL 2 with float render targets; otherwise the fog is drawn straight onto the sky as before.
  const tone = (() => {
    if (!(typeof WebGL2RenderingContext !== "undefined" && gl instanceof WebGL2RenderingContext) || !gl.getExtension("EXT_color_buffer_float")) return null;
    const vao = gl.createVertexArray();
    const prog = gl.createProgram();
    gl.attachShader(prog, compile(gl.VERTEX_SHADER, "attribute vec2 a_xy; varying vec2 v_uv; void main() { v_uv = a_xy * 0.5 + 0.5; gl_Position = vec4(a_xy, 0.0, 1.0); }"));
    gl.attachShader(prog, compile(gl.FRAGMENT_SHADER, "precision mediump float; uniform sampler2D u_fog; uniform float u_exposure; varying vec2 v_uv;" +
      " void main() { vec3 x = texture2D(u_fog, v_uv).rgb * u_exposure; gl_FragColor = vec4(1.0 - exp(-x), 1.0); }"));
    gl.linkProgram(prog);
    gl.bindVertexArray(vao);
    const quad = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, quad);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW);
    const at = gl.getAttribLocation(prog, "a_xy");
    gl.enableVertexAttribArray(at);
    gl.vertexAttribPointer(at, 2, gl.FLOAT, false, 0, 0);
    gl.bindVertexArray(null);
    gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
    const texture = gl.createTexture(), frame = gl.createFramebuffer();
    let size = [0, 0];
    return {
      begin() {
        const w = Math.max(1, canvas.width >> 1), h = Math.max(1, canvas.height >> 1);
        gl.bindTexture(gl.TEXTURE_2D, texture);
        if (w !== size[0] || h !== size[1]) {
          size = [w, h];
          gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA16F, w, h, 0, gl.RGBA, gl.HALF_FLOAT, null);
          gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
          gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
          gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
          gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
          gl.bindFramebuffer(gl.FRAMEBUFFER, frame);
          gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, texture, 0);
        }
        gl.bindFramebuffer(gl.FRAMEBUFFER, frame);
        gl.viewport(0, 0, w, h);
        gl.clearColor(0, 0, 0, 0);
        gl.clear(gl.COLOR_BUFFER_BIT);
      },
      end(exposure) {
        gl.bindFramebuffer(gl.FRAMEBUFFER, null);
        gl.viewport(0, 0, canvas.width, canvas.height);
        gl.useProgram(prog);
        gl.bindVertexArray(vao);
        gl.bindTexture(gl.TEXTURE_2D, texture);
        gl.uniform1f(gl.getUniformLocation(prog, "u_exposure"), exposure);
        gl.blendFunc(gl.ONE, gl.ONE);
        gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
        gl.bindVertexArray(null);
        gl.useProgram(program);
        gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
      },
    };
  })();

  const rgbCache = new Map();
  function hsl(h, s, l) {
    const key = `${h},${s},${l}`;
    if (rgbCache.has(key)) return rgbCache.get(key);
    const a = s * Math.min(l, 1 - l);
    const f = (n) => { const k = (n + h / 30) % 12; return l - a * Math.max(-1, Math.min(k - 3, 9 - k, 1)); };
    const rgb = [f(0), f(8), f(4)];
    rgbCache.set(key, rgb);
    return rgb;
  }
  // Star colours. "ties" (default): a star starts from its own nebula's colour and turns toward the colours
  // of the other nebulae its D and R neighbours belong to (a field adds its members' ties). How far it turns
  // grows with the share p of its ties that leave its field, as SHIFT * sqrt(p): a star with a quarter of its
  // ties outside turns 30%, one with all of them 60%. Mixing is done in Oklab with the chroma kept at the
  // weighted mean of the mixed colours, so a blend of two hues stays a clear colour instead of greying.
  // The fog uses the same mix, so a part of a nebula full of such stars takes on the other field's tint. Breadth of use, the
  // effective number of fields among a star's D successors (exponential of their entropy), pulls the colour
  // toward a warm white (fully at 6 fields, never more than 3/4 so some hue stays): the Lean core feeds about
  // 15 fields, an outer theorem 1, so foundations glow like a
  // galactic centre without any use of position. Nebula stars keep their base colour.
  const lin = (c) => (c <= 0.04045 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4));
  const gamma = (c) => (c <= 0.0031308 ? 12.92 * c : 1.055 * Math.pow(c, 1 / 2.4) - 0.055);
  function oklab(rgb) {
    const [r, g, b] = rgb.map(lin);
    const l = Math.cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b);
    const m = Math.cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b);
    const s = Math.cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b);
    return [0.2104542553 * l + 0.793617785 * m - 0.0040720468 * s, 1.9779984951 * l - 2.428592205 * m + 0.4505937099 * s,
      0.0259040371 * l + 0.7827717662 * m - 0.808675766 * s];
  }
  function fromOklab([L, A, B]) {
    const l = Math.pow(L + 0.3963377774 * A + 0.2158037573 * B, 3);
    const m = Math.pow(L - 0.1055613458 * A - 0.0638541728 * B, 3);
    const s = Math.pow(L - 0.0894841775 * A - 1.291485548 * B, 3);
    return [4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s, -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
      -0.0041960863 * l - 0.7034186147 * m + 1.707614701 * s].map((c) => gamma(Math.max(0, Math.min(1, c))));
  }
  const rootIndex = new Map(roots.map((r, i) => [r.id, i]));
  // By position in nodes, like the columns of D and R.
  const home = nodes.map((n) => rootIndex.get(rootOf(n).id));
  const perField = () => nodes.map(() => new Float64Array(roots.length));
  const ties = perField(), uses = perField();
  const tie = (a, b, v) => { ties[a][home[b]] += v; ties[b][home[a]] += v; };
  for (let k = 0; k < D.length; k++) { const a = D.from[k], b = D.to[k], v = D.value[k] / 100; tie(a, b, v); uses[a][home[b]] += v; }
  for (let k = 0; k < R.length; k++) if (!(R.flags[k] & 1)) tie(R.from[k], R.to[k], R.value[k] / 1000);
  for (const n of nodes.slice().sort((a, b) => b.level - a.level)) {
    if (!n.primaryParent) continue;
    for (const map of [ties, uses]) {
      const t = map[indexOf.get(n.id)], p = map[indexOf.get(n.primaryParent)];
      for (let i = 0; i < t.length; i++) p[i] += t[i];
    }
  }
  const SHIFT = 0.6, WARM = [0.02, 0.075];
  const breadth = (t) => {
    const sum = t.reduce((s, v) => s + v, 0);
    let h = 0;
    for (const v of t) if (v > 0) h -= (v / sum) * Math.log(v / sum);
    return sum > 0 ? Math.exp(h) : 1;
  };
  const mixOf = new Map(nodes.map((n, at) => {
    const t = ties[at], own = home[at], sum = n.primaryParent ? t.reduce((s, v) => s + v, 0) : 0;
    const out = sum - t[own], turn = out > 0 ? SHIFT * Math.sqrt(out / sum) : 0;
    const w = t.map((v, i) => (i === own ? 1 - turn : out > 0 ? turn * v / out : 0));
    const b = n.primaryParent ? breadth(uses[at]) : 1;
    return [n.id, { w, warm: 0.6 * Math.min(1, Math.log(b) / Math.log(6)) }];
  }));
  // Galaxy band: "ties" the way a photograph of a galaxy would show it. The fog turns each tie hue into the colour
  // of a real nebula, one to one (SKY below). A star mostly takes the colour of a black body, as real stars do, with
  // a trace of its tie colour; its temperature runs from about 3300 K (orange) to 16000 K (blue-white): it rises
  // with the star's distance from the centre (its rank among all radii) and falls with its breadth of use, like the
  // old core and young arms of a galaxy; a fixed hash of its id spreads it, and one star in ten is a red dwarf.
  const kelvin = (T) => {
    const t = T / 100, c = (v) => Math.max(0, Math.min(255, v)) / 255;
    return [c(t <= 66 ? 255 : 329.698727446 * Math.pow(t - 60, -0.1332047592)),
      c(t <= 66 ? 99.4708025861 * Math.log(t) - 161.1195681661 : 288.1221695283 * Math.pow(t - 60, -0.0755148492)),
      c(t >= 66 ? 255 : t <= 19 ? 0 : 138.5177312231 * Math.log(t - 10) - 305.0447927307)];
  };
  const unit = (id, salt) => {
    let h = 2166136261;
    for (const ch of id + salt) h = Math.imul(h ^ ch.charCodeAt(0), 16777619);
    return ((h >>> 0) % 100000) / 100000;
  };
  const radiusRank = new Map(nodes.slice().sort((a, b) => a.radius - b.radius).map((n, i) => [n.id, i / Math.max(1, nodes.length - 1)]));
  function spectral(n) {
    const x = radiusRank.get(n.id), broad = mixOf.get(n.id).warm / 0.6;
    const hot = unit(n.id, "dwarf") < 0.1 ? 0.06 * unit(n.id, "m")
      : Math.max(0, Math.min(1, 0.15 + 0.85 * x - 0.4 * broad + 0.4 * (unit(n.id, "t") - 0.5)));
    const lab = oklab(kelvin(3300 * Math.pow(16000 / 3300, hot)));
    return lab;
  }
  // The colours real nebulae have in photographs, one for each tie hue (degrees on the colour wheel): hydrogen
  // rose, dust amber and gold, oxygen teal, reflection blue, violet. The map from hue to colour is one to one, so
  // nebulae that differ in "ties" still differ here.
  const SKY = [[0, [0.8, 0.2, 0.3]], [30, [0.82, 0.45, 0.18]], [60, [0.86, 0.6, 0.18]], [95, [0.26, 0.66, 0.46]], [140, [0.12, 0.58, 0.6]],
    [190, [0.16, 0.48, 0.74]], [230, [0.22, 0.34, 0.82]], [270, [0.44, 0.26, 0.78]], [315, [0.72, 0.2, 0.58]], [360, [0.8, 0.2, 0.3]]]
    .map(([h, c]) => [h, oklab(c)]);
  function nebular(rgb) {
    const max = Math.max(...rgb), d = max - Math.min(...rgb), [r, g, b] = rgb;
    if (d < 1e-6) return rgb;
    const h = ((max === r ? (g - b) / d : max === g ? 2 + (b - r) / d : 4 + (r - g) / d) * 60 + 360) % 360;
    const i = SKY.findIndex(([x]) => x > h), [h0, a] = SKY[i - 1], [h1, c] = SKY[i], t = (h - h0) / (h1 - h0);
    const pure = Math.min(1, d / max / 0.8);  // broadly used, whitish stars give whitish fog
    return fromOklab(a.map((v, j) => (v + (c[j] - v) * t) * (j ? pure : 0.82)));
  }
  const palettes = new Map();
  function palette() {
    const mode = state.colour === "galaxy" ? "galaxy" : "ties";
    if (palettes.has(mode)) return palettes.get(mode);
    const table = { star: new Map(), fog: new Map() };
    if (mode === "galaxy") {
      const prev = state.colour;
      state.colour = "ties";
      const ties = palette();
      state.colour = prev;
      for (const n of nodes) {
        const star = oklab(ties.star.get(n.id));
        table.fog.set(n.id, nebular(ties.fog.get(n.id)));
        if (!n.primaryParent) { table.star.set(n.id, ties.star.get(n.id)); continue; }
        const heat = spectral(n);
        table.star.set(n.id, fromOklab([0.76, 0.12 * star[1] + 2 * heat[1], 0.12 * star[2] + 2 * heat[2]]));
      }
      palettes.set(mode, table);
      return table;
    }
    const hue = (r) => hueOf.get(r.id);
    for (const [level, saturation, lightness] of [["star", 0.68, 0.69], ["fog", 0.74, 0.48]]) {
      const base = roots.map((r) => oklab(hsl(((hue(r) % 360) + 360) % 360, saturation, lightness)));
      for (const n of nodes) {
        const { w, warm: k } = mixOf.get(n.id);
        const lab = [0, 0, 0];
        let chroma = 0;
        w.forEach((v, i) => { if (v) { for (let j = 0; j < 3; j++) lab[j] += v * base[i][j]; chroma += v * Math.hypot(base[i][1], base[i][2]); } });
        const c = Math.hypot(lab[1], lab[2]);
        if (c > 1e-6) { lab[1] *= chroma / c; lab[2] *= chroma / c; }
        table[level].set(n.id, fromOklab([lab[0] * (1 + 0.12 * k), lab[1] + (WARM[0] - lab[1]) * k, lab[2] + (WARM[1] - lab[2]) * k]));
      }
    }
    palettes.set(mode, table);
    return table;
  }

  // Colours of the four kinds of connection of the selected star.
  const LINK = { parent: [1, 1, 1], child: [0.75, 0.8, 1], foundation: [1, 0.62, 0.3], dependent: [0.45, 1, 0.55], related: [0.4, 0.85, 1] };
  // Wording of the information column, tooltip and statistics line; "zh" keeps the existing Chinese text.
  const WORDS = {
    zh: { parent: "所属", child: "下级", foundation: "前置", dependent: "后继", related: "相关",
      primary: "主", strong: "强", weak: "弱", layout: "布局",
      copy: "复制链接", local: "仅本机可用", copied: "已复制", manual: "请手动复制下方链接",
      more: (k) => `另有 ${k} 个`,
      kind: { axiom: "公理", quotient: "商类型", directory: "领域", entry: "词条", theorem: "定理", structure: "结构", inductive: "归纳类型",
        definition: "定义", function: "函数", concept: "概念", field: "领域", result: "结果",
        "1000-theorems": "著名定理", "named-theorem": "定理" } },
    en: { parent: "Belongs to", child: "Members", foundation: "Prerequisites", dependent: "Successors", related: "Related",
      primary: "primary", strong: "strong", weak: "weak", layout: "layout",
      copy: "Copy link", local: "Only on this device", copied: "Copied", manual: "Copy the link below manually",
      more: (k) => `${k} more`,
      kind: { axiom: "axiom", quotient: "quotient type", directory: "field", entry: "entry", theorem: "theorem", structure: "structure", inductive: "inductive type",
        definition: "definition", function: "function", concept: "concept", field: "field", result: "result",
        "1000-theorems": "famous theorem", "named-theorem": "theorem" } },
  };
  const words = () => WORDS[state.language] || WORDS.zh;
  const kindOf = (n) => words().kind[n.origin] || words().kind[n.kind] || n.kind || "";
  // A private lemma is stored as _private.<module>.0.<name>; only its own name is shown.
  const leanName = (n) => n.id.replace(/^math:(decl|dir)\//, "").replace(/^_private\..*?\.0\./, "");
  // Optional local diagnostics add figures to the panels.
  const dev = window.KnowledgeGalaxyDeveloper ? window.KnowledgeGalaxyDeveloper({ state, data, nodes, roots,
    magnitudeOf: (n) => magnitude.get(n.id), strongOutOf: (n) => strongOut(n),
    refresh: () => { showInfo(state.selected && byId.get(state.selected)); sync(); } }) : null;
  const LINK_TEXT = new Proxy({}, { get: (_, type) => words()[type] });
  function connections(n) {
    const list = [];
    for (const p of n.parents) list.push({ type: "parent", id: p.id, value: p.share, note: p.id === n.primaryParent ? words().primary : "" });
    for (const c of kids.get(n.id) || []) list.push({ type: "child", id: c.id, value: 1 });
    const at = indexOf.get(n.id), { strong, weak, layout } = words();
    for (const k of dIn(at)) list.push({ type: "foundation", id: nodes[D.from[k]].id, value: D.value[k] / 100, note: D.flags[k] & 1 ? strong : weak });
    for (const k of dOut(at)) list.push({ type: "dependent", id: nodes[D.to[k]].id, value: D.value[k] / 100, note: D.flags[k] & 1 ? strong : weak });
    for (const k of rOf(at)) if (!(R.flags[k] & 1)) list.push({ type: "related", id: nodes[R.from[k] === at ? R.to[k] : R.from[k]].id, value: R.value[k] / 1000, note: R.flags[k] & 2 ? layout : "" });
    return list;
  }

  function strongest(list, cap) {
    const out = [];
    for (const type of Object.keys(LINK)) {
      out.push(...list.filter((c) => c.type === type && byId.has(c.id))
        .sort((a, b) => b.value - a.value || magnitude.get(b.id) - magnitude.get(a.id)).slice(0, cap));
    }
    return out;
  }

  let ranges = null;
  let stars = [];
  let labelOrder = [];
  let neighbours = new Map(); // id -> link type, for the selected star
  let limitBase = 0;
  function rebuild() {
    const anchor = new Map(nodes.map((n) => [n.id, visibleAnchor(n)]));
    const selected = state.selected && byId.get(state.selected);
    // A hub can have thousands of connections; the map shows the strongest and brightest 120 of each kind.
    const shown = selected ? strongest(connections(selected), 120) : [];
    neighbours = new Map();
    for (const c of shown) if (!neighbours.has(c.id)) neighbours.set(c.id, c.type);
    const focus = selected && dev && dev.on();
    const fog = [], lines = [], focusLines = [], points = [];
    const put = (out, c, rgb, alpha, size, kind) => out.push(c.x, c.y, c.z, rgb[0], rgb[1], rgb[2], alpha, size, kind);

    // Fog: every member of a nebula adds the same soft glow whether or not it is expanded, so opening
    // levels does not thin the nebula out. Total brightness is held steady as the map grows.
    const f = Math.min(1, 12 / Math.sqrt(nodes.length / 10 + 1));
    for (const n of nodes) {
      if (!n.primaryParent) continue;
      const parent = byId.get(n.primaryParent);
      const world = Math.max(0.45, n.radius * Math.min(parent.capHalfAngle, 0.6) * 0.85);
      put(fog, n.coordinate, palette().fog.get(n.id), state.fog * 0.16 * f * (focus ? 0.4 : proof && proof.active() && state.proofDim ? 0.2 : 1), world, 0);
    }

    // Lines: each kind is scaled by how many are drawn, so turning one on does not wash out the map.
    const seen = new Set();
    const edges = { H: [], D: [], R: [] };
    const collect = (key, from, to, rgb, weight) => {
      const a = anchor.get(from), b = anchor.get(to);
      if (a === b || seen.has(key + a.id + ">" + b.id)) return;
      seen.add(key + a.id + ">" + b.id);
      edges[key].push([a, b, rgb, weight]);
    };
    if (state.showH) for (const h of H) collect("H", h.broader, h.narrower, palette().star.get(h.narrower), h.primary ? 1 : 0.5);
    if (state.showD) for (let k = 0; k < D.length; k++) if (D.flags[k] & 2) collect("D", nodes[D.from[k]].id, nodes[D.to[k]].id, [1, 0.8, 0.55], 1);
    if (state.showR) for (let k = 0; k < R.length; k++) if (R.flags[k] & 2) collect("R", nodes[R.from[k]].id, nodes[R.to[k]].id, [0.55, 0.85, 1], 0.4 + R.value[k] / 1000);
    const base = { H: 0.22, D: 0.22, R: 0.2 };
    for (const key of ["H", "D", "R"]) {
      const scale = base[key] * Math.min(1, Math.sqrt(150 / Math.max(1, edges[key].length))) * (selected ? 0.35 : 1);
      for (const [a, b, rgb, weight] of edges[key]) {
        put(lines, a.coordinate, rgb, scale * weight, 0, 3);
        put(lines, b.coordinate, rgb, scale * weight, 0, 3);
      }
    }
    // The selected star's own connections are always drawn, by kind, on top of everything else.
    if (selected) {
      const from = anchor.get(selected.id);
      const drawn = new Set();
      for (const c of shown) {
        const to = anchor.get(c.id);
        if (!to || to === from || drawn.has(c.type + to.id)) continue;
        drawn.add(c.type + to.id);
        const alpha = c.type === "parent" || c.type === "child" ? 0.7 : 0.25 + 0.6 * Math.min(1, c.value);
        put(focusLines, from.coordinate, LINK[c.type], alpha, 0, 3);
        put(focusLines, to.coordinate, LINK[c.type], alpha, 0, 3);
      }
    }

    stars = nodes.filter((n) => anchor.get(n.id) === n);
    const mags = stars.map((n) => magnitude.get(n.id)).sort((a, b) => a - b);
    limitBase = mags[Math.floor(mags.length * 0.8)] || 0;
    for (const n of stars) {
      const rgb = n.depthSource === "unknown" ? [0.6, 0.6, 0.65] : palette().star.get(n.id);
      const dim = proof && proof.active() ? (!state.proofDim ? 1 : proof.has(n.id) ? 0.6 : 0.12) : focus && n.id !== selected.id && !neighbours.has(n.id) ? 0.18 : 1;
      put(points, n.coordinate, rgb, dim, Math.min(rank.get(n.id), 0.999) + 2 * Math.round(50 * haloOf(n)), 1);
    }
    for (const n of stars) {
      if (selected && n.id === selected.id) put(points, n.coordinate, [1, 1, 1], 1, 22, 2);
      else if (selected && neighbours.has(n.id)) put(points, n.coordinate, LINK[neighbours.get(n.id)], 0.6, 10, 2);
    }
    labelOrder = stars.slice().sort((a, b) =>
      (neighbours.has(b.id) || b.id === state.selected) - (neighbours.has(a.id) || a.id === state.selected) ||
      magnitude.get(b.id) - magnitude.get(a.id) || (a.id < b.id ? -1 : 1));
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(fog.concat(lines, focusLines, points)), gl.STATIC_DRAW);
    ranges = { fog: fog.length / STRIDE, lines: (lines.length + focusLines.length) / STRIDE, points: points.length / STRIDE };
  }

  const limit = () => limitBase - 1.1 * Math.log2(state.zoom);
  function draw() {
    const dpr = window.devicePixelRatio || 1;
    if (!ranges) rebuild();
    const camera = eye(), zoom = Math.min(state.zoom, 60);  // light and size stop growing past the zoom limit
    gl.viewport(0, 0, canvas.width, canvas.height);
    gl.clearColor(3 / 255, 4 / 255, 10 / 255, 1);
    gl.clear(gl.COLOR_BUFFER_BIT);
    gl.uniform4f(uniforms.u_view, Math.cos(state.yaw), Math.sin(state.yaw), Math.cos(state.pitch), Math.sin(state.pitch));
    gl.uniform3f(uniforms.u_target, state.target[0], state.target[1], state.target[2]);
    gl.uniform1f(uniforms.u_camera, camera);
    gl.uniform1f(uniforms.u_scale, span() * state.zoom * camera / maxRadius);
    gl.uniform1f(uniforms.u_star, dpr * Math.pow(Math.min(zoom, 16), 0.3));
    gl.uniform1f(uniforms.u_maxPoint, maxPoint);
    gl.uniform1f(uniforms.u_gain, Math.pow(zoom, 0.5));
    gl.uniform1f(uniforms.u_px, 0.85 * dpr * Math.pow(zoom, 0.35));
    gl.uniform2f(uniforms.u_canvas, canvas.width, canvas.height);
    gl.uniform1f(uniforms.u_white, state.colour === "galaxy" ? 0.15 : 1);
    gl.enable(gl.BLEND);
    gl.blendFunc(gl.SRC_ALPHA, gl.ONE);
    if (tone) {
      // The fog layer is half the size: halve the scale and canvas uniforms so points keep their place and size.
      tone.begin();
      gl.uniform1f(uniforms.u_scale, span() / 2 * state.zoom * camera / maxRadius);
      gl.uniform2f(uniforms.u_canvas, canvas.width / 2, canvas.height / 2);
      gl.drawArrays(gl.POINTS, 0, ranges.fog);
      tone.end(1.0);
      gl.uniform1f(uniforms.u_scale, span() * state.zoom * camera / maxRadius);
      gl.uniform2f(uniforms.u_canvas, canvas.width, canvas.height);
    } else {
      gl.drawArrays(gl.POINTS, 0, ranges.fog);
    }
    gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
    gl.drawArrays(gl.LINES, ranges.fog, ranges.lines);
    gl.blendFunc(gl.SRC_ALPHA, gl.ONE);
    gl.drawArrays(gl.POINTS, ranges.fog + ranges.lines, ranges.points);

    drawOverlay(false);
  }

  function drawOverlay(sameView) {
    octx.clearRect(0, 0, overlay.width, overlay.height);
    if (proof && proof.active()) proof.draw(sameView); else drawLabels();
  }

  // Labels are drawn on the overlay canvas so that "all" stays cheap with thousands of stars.
  // "some": the selected star's connections first, then the brightest, skipping any label that would cover
  // an earlier one; "all": every star on screen.
  function nameBox(p, gap, text, height, dpr) {
    return labelBox(p, gap, octx.measureText(text).width, height, overlay.width, innerWidth <= 700 ? 5 * dpr : 0);
  }
  function drawName(text, box) {
    if (innerWidth <= 700) octx.fillText(text, box.x, box.y, Math.ceil(box.w));
    else octx.fillText(text, box.x, box.y);
  }
  function drawLabels() {
    if (state.labels === "none") return;
    const dpr = window.devicePixelRatio || 1;
    const placed = [], view = viewNow();
    const cap = state.selected ? 60 : 40;
    const faint = limit() - 0.6;
    octx.textBaseline = "middle";
    octx.shadowColor = "#000";
    octx.shadowBlur = 3 * dpr;
    for (const n of labelOrder) {
      if (state.labels === "some" && placed.length >= cap) break;
      const linked = neighbours.get(n.id);
      if (state.labels === "some" && !linked && n.id !== state.selected && magnitude.get(n.id) < faint) continue;
      const p = project(n.coordinate, view);
      if (p.x < 0 || p.y < 0 || p.x > overlay.width || p.y > overlay.height) continue;
      const text = nameOf(n);
      const root = !n.primaryParent;
      octx.font = `${(root || n.id === state.selected ? 13 : 11) * dpr}px "Noto Serif SC", "Source Han Serif SC", "Songti SC", SimSun, serif`;
      const box = nameBox(p, 7 * dpr, text, 14 * dpr, dpr);
      if (state.labels === "some") {
        if (placed.some((b) => box.x < b.x + b.w && b.x < box.x + box.w && Math.abs(b.y - box.y) < (b.h + box.h) / 2)) continue;
        placed.push(box);
      }
      if (linked) { const c = LINK[linked]; octx.fillStyle = `rgba(${c.map((v) => Math.round(v * 255)).join(",")},0.95)`; }
      else octx.fillStyle = root || n.id === state.selected ? "#fff" : state.labels === "all" ? "rgba(230,226,214,0.55)" : "rgba(230,226,214,0.82)";
      drawName(text, box);
    }
    octx.shadowBlur = 0;
  }

  // Information panel: definition and connections.
  function showInfo(n) {
    document.body.classList.toggle("reading", !!n);
    if (!n) { info.style.display = "none"; return; }
    info.innerHTML = "";
    const add = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; info.appendChild(e); return e; };
    const w = words();
    const close = add("button", "close", "×");
    close.setAttribute("aria-label", state.language === "zh" ? "关闭" : "Close");
    close.addEventListener("click", () => select(null));
    // Chinese: Chinese name over the English one; English: English name over the Lean name.
    if (n.primaryParent) {
      const path = add("div", "path");
      const chain = [];
      for (let p = byId.get(n.primaryParent); p; p = p.primaryParent && byId.get(p.primaryParent)) chain.unshift(p);
      chain.forEach((p, i) => {
        if (i) path.append(" › ");
        const a = document.createElement("a");
        a.textContent = nameOf(p);
        a.addEventListener("click", () => select(p.id));
        path.appendChild(a);
      });
    }
    add("h2", null, nameOf(n));
    add("div", "en", `${state.language === "zh" ? n.name : leanName(n)} · ${kindOf(n)}`);
    const link = starLink(location.href, n.id);
    const share = add("div", "share");
    const copy = document.createElement("button");
    copy.textContent = w.copy;
    share.append(copy);
    if (link.local) share.append(w.local);
    const status = document.createElement("span");
    status.setAttribute("role", "status");
    share.append(status);
    let timer;
    copy.addEventListener("click", async () => {
      clearTimeout(timer);
      try {
        await navigator.clipboard.writeText(link.href);
        share.querySelector("input")?.remove();
        status.textContent = w.copied;
        timer = setTimeout(() => { status.textContent = ""; }, 2200);
      } catch {
        if (!share.isConnected || !state.selected) return;
        status.textContent = w.manual;
        const field = share.querySelector("input") || document.createElement("input");
        field.readOnly = true;
        field.value = link.href;
        field.setAttribute("aria-label", w.manual);
        field.onclick = () => field.select();
        share.append(field);
        field.focus();
        field.select();
      }
    });
    const translation = descriptionZh(state.language, n.id, window.KNOWLEDGE_GALAXY_PROOF_ROUTES);
    if (translation) add("div", "desc", translation);
    if (n.description) add("div", translation ? "desc original" : "desc", n.description);

    const list = connections(n);
    const counts = {};
    for (const c of list) counts[c.type] = (counts[c.type] || 0) + 1;
    const summary = add("div", "summary");
    summary.innerHTML = Object.keys(LINK).map((type) => `${LINK_TEXT[type]} <b>${counts[type] || 0}</b>`).join(" · ");

    if (dev) dev.info(n, add);

    const limitPerType = dev && dev.on() ? 200 : 12;
    for (const type of Object.keys(LINK)) {
      const items = list.filter((c) => c.type === type && byId.has(c.id));
      if (!items.length) continue;
      items.sort((a, b) => b.value - a.value || magnitude.get(b.id) - magnitude.get(a.id));
      const head = add("div", "group", `${LINK_TEXT[type]} ${items.length}`);
      head.style.setProperty("--c", `rgb(${LINK[type].map((v) => Math.round(v * 255)).join(",")})`);
      const box = add("div", "links");
      for (const c of items.slice(0, limitPerType)) {
        const other = byId.get(c.id);
        const a = document.createElement("a");
        a.textContent = nameOf(other);
        if (dev) dev.link(a, c);
        a.title = state.language === "zh" ? other.name : leanName(other);
        a.addEventListener("click", () => select(other.id));
        box.appendChild(a);
      }
      if (items.length > limitPerType) add("div", "more", w.more(items.length - limitPerType));
    }
    info.style.display = "block";
    info.scrollTop = 0;
  }

  function select(id) {
    const n = id && byId.get(id);
    state.selected = n ? n.id : null;
    if (n && visibleAnchor(n) !== n) state.expand = Math.max(state.expand, n.level);
    showInfo(n);
    sync();
  }

  const toggles = [["toggleH", "showH"], ["toggleD", "showD"], ["toggleR", "showR"]];
  // Left menu: the Chinese text is the page's own; English replaces it while English is chosen.
  const MENU_EN = { title: "Math Galaxy", view: "View", expand: "Expand", fog: "Nebula", lines: "Links",
    h: "Belongs", d: "Depends", r: "Related", names: "Labels", none: "None", some: "Some", all: "All",
    colour: "Colour", ties: "By ties", galaxy: "Galaxy band", proofDim: "Dim the map", camera: "Camera", overview: "Overview", follow: "Follow",
    stopProof: "Leave the proof", zoomIn: "Zoom in · +", zoomOut: "Zoom out · −", home: "Reset · R", playback: "Playback", map: "Map", controls: "Controls",
    camera: "Camera", still: "Still", spin: "Spin", tour: "Tour", about: "About", repository: "Source code", present: "Present · H",
    tagline: "Mathematics, mapped from the formal dependencies of Lean and mathlib", 
    v9: "Presentation · tour", t1: "Drag", t2: "Two fingers", u2: "Zoom and pan", t3: "Tap / double tap",
    k1: "Drag", v1: "Orbit", k2: "Right-drag", v2: "Pan (or Space / Shift + drag)",
    k3: "Wheel", v3: "Zoom to pointer", k4: "Click / ×2", v4: "Select / fly to star",
    v5: "Pan; Q E turn", v6: "Zoom", v7: "Reset · fly to selected · clear", k10: "Space", v10: "Play / pause the proof, again from the start once it ends (or tour)", v11: "Previous / next step", v12: "Full screen", v8: "Search", proof: "Proof", replay: "Replay", speed: "Speed" };
  const menuZh = new Map([...document.querySelectorAll("[data-t]")].map((e) => [e, e.textContent]));
  const titleZh = document.title;
  function translateMenu() {
    const en = state.language === "en";
    for (const [e, zh] of menuZh) e.textContent = en ? MENU_EN[e.dataset.t] || zh : zh;
    document.title = en ? "Math Galaxy" : titleZh;
    document.documentElement.lang = en ? "en" : "zh-CN";
    el("query").placeholder = en ? "Search names or Lean names" : "搜索名称或 Lean 名";
    if (proof) proof.translate();
    showResults();
  }
  function sync() {
    translateMenu();
    el("expand").value = String(state.expand);
    el("expandValue").textContent = state.expand > maxLevel ? (state.language === "en" ? "all" : "全部") : String(state.expand);
    el("fogValue").textContent = state.fog.toFixed(2);
    for (const [id, key] of toggles) el(id).classList.toggle("on", state[key]);
    for (const button of document.querySelectorAll("[data-labels]")) button.classList.toggle("on", button.dataset.labels === state.labels);
    for (const button of document.querySelectorAll("[data-language]")) button.classList.toggle("on", button.dataset.language === state.language);
    for (const button of document.querySelectorAll("[data-colour]")) button.classList.toggle("on", button.dataset.colour === state.colour);
    for (const button of document.querySelectorAll("[data-motion]")) button.classList.toggle("on", button.dataset.motion === motion());
    if (dev) dev.sync();
    ranges = null;
    draw();
  }
  el("expand").addEventListener("input", (e) => { state.expand = Number(e.target.value); sync(); });
  el("fog").addEventListener("input", (e) => { state.fog = Number(e.target.value); sync(); });
  for (const [id, key] of toggles) {
    el(id).addEventListener("click", () => {
      state[key] = !state[key];
      sync();
    });
  }
  for (const button of document.querySelectorAll("[data-labels]")) {
    button.addEventListener("click", () => { state.labels = button.dataset.labels; sync(); });
  }
  for (const button of document.querySelectorAll("[data-colour]")) {
    button.addEventListener("click", () => { state.colour = button.dataset.colour; sync(); });
  }
  for (const button of document.querySelectorAll("[data-language]")) {
    button.addEventListener("click", () => {
      state.language = button.dataset.language;
      showInfo(state.selected && byId.get(state.selected));
      sync();
    });
  }

  function nearest(cx, cy) {
    const dpr = window.devicePixelRatio || 1;
    const view = viewNow();
    let best = null, bestD = 14 * dpr;
    for (const n of stars) {
      const p = project(n.coordinate, view);
      if (!p.front) continue;
      const d = Math.hypot(p.x - cx * dpr, p.y - cy * dpr);
      if (d < bestD) { best = n; bestD = d; }
    }
    return best;
  }

  // Navigation. The view orbits a target point: left drag rotates, right/middle drag or Space+drag pans the
  // target in the screen plane, the wheel zooms toward the pointer (the point under it stays put), a
  // double-click flies to a star. Keys mirror the mouse; two fingers pinch and pan.
  const ZOOM_MIN = 0.4, ZOOM_MAX = 60;
  const dprOf = () => window.devicePixelRatio || 1;
  const clampZoom = (z) => Math.max(ZOOM_MIN, Math.min(ZOOM_MAX, z));
  // World directions of screen right and screen up for the current rotation.
  function axes() {
    const cy = Math.cos(state.yaw), sy = Math.sin(state.yaw), cp = Math.cos(state.pitch), sp = Math.sin(state.pitch);
    return [[cy, -sy, 0], [sp * sy, sp * cy, cp]];
  }
  // Device pixels per world unit on the plane through the target.
  const pixelsPerUnit = () => span() * state.zoom / maxRadius;
  // Move the target by an offset given in device pixels (right, down).
  function shiftTarget(dx, dy) {
    const [ex, eu] = axes();
    const k = 1 / pixelsPerUnit();
    for (let i = 0; i < 3; i++) state.target[i] += (dx * ex[i] - dy * eu[i]) * k;
  }
  // Zoom by a factor around a screen point (device pixels): that point stays under the pointer.
  function zoomAt(cx, cy, factor) {
    const before = pixelsPerUnit();
    state.zoom = clampZoom(state.zoom * factor);
    const grow = pixelsPerUnit() / before - 1;
    shiftTarget((cx - canvas.width / 2) * grow, (cy - canvas.height / 2) * grow);
  }
  // Smooth flights: target and zoom move together, zoom in log space.
  let flight = null;
  function flyTo(target, zoom, ms = 650) {
    flight = { t0: performance.now(), ms, from: state.target.slice(), to: target, z0: state.zoom, z1: clampZoom(zoom) };
  }
  const focusOn = (n) => flyTo([n.coordinate.x, n.coordinate.y, n.coordinate.z], Math.max(state.zoom, 4));
  const resetView = () => flyTo([0, 0, 0], 1);

  // Search over Chinese, English and Lean names: exact matches first, then prefixes, then any substring;
  // brighter stars first within each. Arrow keys move through the results, Enter flies to one, / focuses.
  const searchIndex = nodes.map((n) => ({ n, keys: [n.nameZh || "", n.name || "", leanName(n)].map((s) => s.toLowerCase()) }));
  const query = el("query"), results = el("results");
  let found = [], active = 0;
  function search() {
    const q = query.value.trim().toLowerCase();
    const scored = [];
    if (q) {
      for (const { n, keys } of searchIndex) {
        const score = Math.max(...keys.map((k) => (k === q ? 3 : k.startsWith(q) ? 2 : k.includes(q) ? 1 : 0)));
        if (score) scored.push([score, n]);
      }
      scored.sort((a, b) => b[0] - a[0] || magnitude.get(b[1].id) - magnitude.get(a[1].id));
    }
    found = scored.slice(0, 8).map((s) => s[1]);
    active = 0;
    showResults();
  }
  function showResults() {
    results.innerHTML = "";
    const zh = state.language === "zh";
    if (query.value.trim() && !found.length) {
      const li = document.createElement("li");
      li.className = "none";
      li.textContent = zh ? "没有找到" : "No match";
      results.appendChild(li);
    }
    const q = query.value.trim().toLowerCase();
    found.forEach((n, i) => {
      const li = document.createElement("li");
      if (i === active) li.className = "on";
      const dot = document.createElement("i");
      dot.style.background = rgbText(palette().star.get(n.id));
      const name = document.createElement("b");
      const text = nameOf(n), at = q ? text.toLowerCase().indexOf(q) : -1;
      if (at >= 0) {
        const mark = document.createElement("mark");
        mark.textContent = text.slice(at, at + q.length);
        name.append(text.slice(0, at), mark, text.slice(at + q.length));
      } else name.textContent = text;
      const kind = document.createElement("span");
      kind.className = "k";
      kind.textContent = words().kind[n.origin] || words().kind[n.kind] || "";
      const where = document.createElement("small");
      where.textContent = [zh ? n.name : leanName(n), n.primaryParent ? nameOf(rootOf(n)) : ""].filter(Boolean).join(" · ");
      li.append(dot, name, kind, where);
      li.addEventListener("mousedown", (e) => e.preventDefault());
      li.addEventListener("click", () => go(n));
      li.addEventListener("pointermove", (e) => {
        if (e.pointerType !== "mouse" || active === i) return;
        results.children[active].classList.remove("on");
        active = i;
        li.classList.add("on");
      });
      results.appendChild(li);
    });
    if (found.length) {
      const foot = document.createElement("li");
      foot.className = "foot";
      foot.textContent = zh ? "↑↓ 选择 · Enter 前往 · Esc 关闭" : "↑↓ choose · Enter go · Esc close";
      results.appendChild(foot);
    }
  }
  const rgbText = (c) => `rgb(${c.map((v) => Math.round(v * 255)).join(",")})`;
  function go(n) {
    query.value = "";
    found = [];
    showResults();
    query.blur();
    select(n.id);
    focusOn(n);
  }
  // The soft keyboard may shrink only the visual viewport. Keep all results reachable above it.
  function fitResults() {
    if (innerWidth > 700 || !window.visualViewport) return;
    const room = visualViewport.height + visualViewport.offsetTop - query.getBoundingClientRect().bottom - 14;
    results.style.setProperty("--room", Math.max(0, room) + "px");
  }
  window.visualViewport?.addEventListener("resize", fitResults);
  window.visualViewport?.addEventListener("scroll", fitResults);
  query.addEventListener("focus", () => {
    if (innerWidth <= 700) { showPanel(null); hideHint(); fitResults(); }
  });
  query.addEventListener("input", search);
  query.addEventListener("keydown", (e) => {
    if (e.isComposing) return;
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      if (found.length) active = (active + (e.key === "ArrowDown" ? 1 : found.length - 1)) % found.length;
      showResults();
    } else if (e.key === "Enter" && found[active]) go(found[active]);
    else if (e.key === "Escape") { query.value = ""; search(); query.blur(); }
  });

  const tip = el("tip");
  const pointers = new Map();
  let drag = null, pinch = null, spaceHeld = false, spaceDragged = false;
  const keys = new Set();
  canvas.addEventListener("contextmenu", (e) => e.preventDefault());
  canvas.addEventListener("pointerdown", (e) => {
    canvas.setPointerCapture(e.pointerId);
    pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
    flight = null;
    tip.style.display = "none";
    if (pointers.size === 2) {
      const [a, b] = [...pointers.values()];
      pinch = { d: Math.hypot(a.x - b.x, a.y - b.y), mx: (a.x + b.x) / 2, my: (a.y + b.y) / 2 };
      drag = null;
      return;
    }
    if (spaceHeld) spaceDragged = true;
    const pan = e.button === 1 || e.button === 2 || spaceHeld || e.shiftKey;
    // A tap outside a phone sheet dismisses it without also selecting the star underneath.
    const dismiss = innerWidth <= 700 && !!(openPanel() || query.value || document.activeElement === query);
    drag = { x: e.clientX, y: e.clientY, moved: false, dismiss, mode: pan ? "pan" : "rotate" };
    canvas.classList.add("dragging");
  });
  const release = (e) => {
    pointers.delete(e.pointerId);
    if (pointers.size < 2) pinch = null;
    canvas.classList.remove("dragging");
    if (e.type === "pointerup" && drag && !drag.moved && !drag.dismiss && !(state.presenting && innerWidth <= 700) && e.button === 0 && e.target === canvas) {
      const n = nearest(e.clientX, e.clientY);
      select(n && n.id);
    }
    drag = null;
  };
  canvas.addEventListener("pointerup", release);
  canvas.addEventListener("pointercancel", release);
  canvas.addEventListener("pointermove", (e) => {
    const dpr = dprOf();
    if (pointers.has(e.pointerId)) pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (pinch && pointers.size === 2) {
      const [a, b] = [...pointers.values()];
      const d = Math.hypot(a.x - b.x, a.y - b.y), mx = (a.x + b.x) / 2, my = (a.y + b.y) / 2;
      shiftTarget(-(mx - pinch.mx) * dpr, -(my - pinch.my) * dpr);
      if (pinch.d > 0) zoomAt(mx * dpr, my * dpr, d / pinch.d);
      pinch = { d, mx, my };
      handled();
      draw();
      return;
    }
    if (!drag) {
      // Hover: name and depth of the star under the pointer.
      const n = nearest(e.clientX, e.clientY);
      tip.style.display = n ? "block" : "none";
      if (n) {
        tip.textContent = nameOf(n);
        const sub = document.createElement("small");
        sub.textContent = (dev && dev.tip(n)) || kindOf(n);
        tip.appendChild(sub);
        tip.style.left = `${e.clientX + 14}px`;
        tip.style.top = `${e.clientY + 10}px`;
      }
      return;
    }
    const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
    // Measure from the press until the threshold is crossed, even when each move is a single pixel.
    if (!drag.moved && Math.abs(dx) + Math.abs(dy) <= (e.pointerType === "touch" ? 7 : 3)) return;
    drag.moved = true;
    handled();
    if (drag.mode === "pan") shiftTarget(-dx * dpr, -dy * dpr);
    else {
      state.yaw += dx * 0.006;
      state.pitch = Math.max(-1.5, Math.min(1.5, state.pitch + dy * 0.006));
    }
    drag.x = e.clientX; drag.y = e.clientY;
    draw();
  });
  canvas.addEventListener("pointerleave", () => { tip.style.display = "none"; });
  canvas.addEventListener("wheel", (e) => {
    e.preventDefault();
    flight = null;
    const dpr = dprOf();
    zoomAt(e.clientX * dpr, e.clientY * dpr, Math.exp(-e.deltaY * 0.0012));
    draw();
  }, { passive: false });
  canvas.addEventListener("dblclick", (e) => {
    const n = nearest(e.clientX, e.clientY);
    handled();
    if (n) { select(n.id); focusOn(n); }
    else { const dpr = dprOf(); zoomAt(e.clientX * dpr, e.clientY * dpr, 2); draw(); }
  });

  // Keys: WASD / arrows pan, Q/E turn, +/- zoom at the centre, Enter flies to the selected star, R or Home resets,
  // F is full screen. While a proof plays the side arrows change the step instead.
  const typing = (e) => e.target instanceof HTMLInputElement && e.target.type !== "range";
  addEventListener("keydown", (e) => {
    if (typing(e) || e.ctrlKey || e.metaKey || e.altKey) return;
    const k = e.key.toLowerCase();
    if (k === "/") { query.focus(); e.preventDefault(); return; }
    if (k === "escape") {
      // Topmost first: presentation, star details, the playing proof (its controls are the open panel), a panel.
      if (state.presenting) present(false);
      else if (state.selected) select(null);
      else if (openPanel() && !(playing() && openPanel() === "proof")) showPanel(null);
      else if (playing()) proof.start("");
      return;
    }
    if (k === "h") { present(!state.presenting); return; }
    if (k === "t") { setMotion(state.tour ? "still" : "tour"); return; }
    // As in a video player: Space plays and pauses (held while dragging it pans), the side arrows change the step.
    if (k === " ") {
      e.preventDefault();
      if (!e.repeat) { spaceHeld = true; spaceDragged = false; canvas.classList.add("panning"); }
      return;
    }
    if (playing() && (k === "arrowleft" || k === "arrowright")) { proof.jump(k === "arrowright" ? 1 : -1); e.preventDefault(); return; }
    if (k === "f") { if (!e.repeat) fullscreen(); return; }
    if (k === "enter" && state.selected && !e.target.closest?.("button, a")) { handled(); focusOn(byId.get(state.selected)); return; }
    if (k === "r" || k === "home") { goHome(); return; }
    if (k === "+" || k === "=" || k === "-" || k === "_") {
      zoomCentre(k === "-" || k === "_" ? 1 / 1.25 : 1.25);
      return;
    }
    if (["w", "a", "s", "d", "q", "e", "arrowup", "arrowdown", "arrowleft", "arrowright"].includes(k)) {
      keys.add(k);
      handled();
      flight = null;
      e.preventDefault();
    }
  });
  addEventListener("keyup", (e) => {
    const k = e.key.toLowerCase();
    if (k === " ") {
      if (spaceHeld && !spaceDragged) {
        if (playing()) proof.toggle();
        else setMotion(state.tour ? "still" : "tour");
      }
      if (spaceHeld) e.preventDefault();  // or a button clicked earlier would be pressed again
      spaceHeld = false;
      canvas.classList.remove("panning");
    }
    keys.delete(k);
  });
  addEventListener("blur", () => { keys.clear(); spaceHeld = false; canvas.classList.remove("panning"); });

  function fullscreen() {
    const change = document.fullscreenElement ? document.exitFullscreen() : document.documentElement.requestFullscreen?.();
    change?.catch(() => {});  // the browser may refuse it
  }
  // A slider keeps the focus after it is dragged and would take the arrow keys.
  for (const slider of document.querySelectorAll('input[type="range"]')) slider.addEventListener("pointerup", () => slider.blur());

  // Proof routes are drawn by route.js (a conduction chain and the proof panel); this page hands it the view.
  proof = window.KnowledgeGalaxyRoute ? window.KnowledgeGalaxyRoute.attach({
    byId, state, octx, el, project, viewNow, nameBox, drawName, flyTo, maxRadius, dprOf, sync, redraw: () => draw(), eye, farEye: maxRadius * 3.2,
    // Zoom that gives a vertical half field of view with this tangent at this eye distance.
    zoomFor: (distance, tan) => (canvas.height / 2) * maxRadius / (span() * distance * tan),
    colourOf: (id) => palette().star.get(id),
    deselect: () => { if (state.selected) select(null); },
  }) : null;

  // Interface chrome. The map is the page: a dock of four icons opens one panel at a time, the interface dims
  // when the pointer rests, presentation mode hides all of it for recording, and the camera can tour slowly.
  const controls = el("controls");
  // Open panel: class "open" plus data-panel on #controls (startRoute closes it by removing "open").
  const openPanel = () => (controls.classList.contains("open") ? controls.dataset.panel : null);
  function showPanel(name) {
    controls.classList.toggle("open", !!name);
    if (name) { controls.dataset.panel = name; hideHint(); }
    wake();
  }
  for (const button of document.querySelectorAll("#dock [data-panel]")) {
    button.addEventListener("click", () => showPanel(openPanel() === button.dataset.panel ? null : button.dataset.panel));
  }
  el("dockProof").style.display = proof && ((window.KNOWLEDGE_GALAXY_PROOF_ROUTES || {}).routes || []).length ? "" : "none";
  const playing = () => !!proof && proof.active();
  // Touching the map closes an open panel, except the controls of a playing proof on a screen with room for both.
  canvas.addEventListener("pointerdown", () => {
    if (!(playing() && openPanel() === "proof" && innerWidth > 700)) showPanel(null);
  });
  addEventListener("pointerdown", (e) => {
    if (innerWidth <= 700 && !el("search").contains(e.target) && (query.value || document.activeElement === query)) {
      query.value = "";
      search();
      query.blur();
    }
  });
  // Map buttons in the dock, as on common map viewers: zoom out, zoom in at the centre, and reset the view.
  const zoomCentre = (f) => { handled(); flight = null; zoomAt(canvas.width / 2, canvas.height / 2, f); draw(); };
  el("dockIn").addEventListener("click", () => zoomCentre(1.5));
  el("dockOut").addEventListener("click", () => zoomCentre(1 / 1.5));
  const goHome = () => { if (playing()) proof.reframe(); else resetView(); };
  el("dockHome").addEventListener("click", goHome);

  // Camera motion: still, spin (the old turntable) or tour, a slow orbit that also drifts in height and distance.
  // The tour pauses while the map is handled, a flight runs or a proof's camera follows it, and eases back in after a quiet spell.
  const motion = () => (state.tour ? "tour" : state.spin ? "spin" : "still");
  const tour = { base: null, t: 0, quietSince: 0 };
  function setMotion(m) {
    state.spin = m === "spin";
    state.tour = m === "tour";
    tour.base = null;
    if (m !== "still" && playing()) proof.overview();  // a camera that follows the proof would hold the view still
    sync();
  }
  for (const button of document.querySelectorAll("[data-motion]")) button.addEventListener("click", () => setMotion(button.dataset.motion));
  function tourStep(dt, now) {
    if ((drag && drag.moved) || pinch || flight || (proof && proof.following()) || keys.size || now - tour.quietSince < 2500) { tour.base = null; return false; }
    if (!tour.base) tour.base = { zoom: state.zoom, pitch: state.pitch, t: 0 };
    const b = tour.base;
    b.t += dt;
    const phase = 2 * Math.PI * b.t;
    state.yaw += dt * 0.05 * Math.min(1, b.t / 5);
    state.pitch = Math.max(-1.2, Math.min(1.2, b.pitch + 0.22 * Math.sin(phase / 47)));
    state.zoom = b.zoom * Math.exp(0.28 * Math.sin(phase / 61));
    return true;
  }
  // Handling the view (a drag, a pinch, the wheel, a double click, a zoom or a key that moves it) pauses the tour
  // and takes the camera from a followed proof until that is replayed or stepped. A click to pick a star does
  // neither, nor do keys that do not move the view.
  function handled() { tour.quietSince = performance.now(); if (proof) proof.release(); }
  canvas.addEventListener("wheel", handled, { passive: true });

  // Dimming: with a mouse, the chrome fades to a trace after a few seconds without movement; in presentation
  // mode the pointer hides too. Touch screens have no hover to bring it back, so they are left alone.
  const fine = matchMedia("(hover: hover) and (pointer: fine)").matches;
  let idleTimer = 0;
  function wake() {
    document.body.classList.remove("idle");
    clearTimeout(idleTimer);
    if (!fine) return;
    idleTimer = setTimeout(() => {
      if (openPanel() || document.activeElement === query) wake();
      else document.body.classList.add("idle");
    }, state.presenting ? 1800 : 4500);
  }
  for (const type of ["pointermove", "pointerdown", "keydown", "wheel"]) addEventListener(type, () => { if (!drag && !pinch) wake(); }, { passive: true });

  // Presentation mode: everything but the sky disappears (H, the dock's last icon); H or Esc brings it back,
  // and on a touch screen a tap shows a small exit control in the corner for a few seconds.
  const zh = () => state.language === "zh";
  const toastBox = el("toast"), leave = el("leave");
  let toastTimer = 0, leaveTimer = 0;
  function toast(text, ms = 2800) {
    toastBox.textContent = text;
    toastBox.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => toastBox.classList.remove("show"), ms);
  }
  function present(on) {
    state.presenting = on;
    document.body.classList.toggle("presenting", on);
    showPanel(null);
    query.blur();
    tip.style.display = "none";
    hideHint();
    if (on) toast(fine ? (zh() ? "演示模式 · H 或 Esc 退出 · T 巡游" : "Presentation · H or Esc to leave · T to tour")
      : (zh() ? "演示模式 · 轻点右上角退出" : "Presentation · tap the corner to leave"));
    else toastBox.classList.remove("show");
    wake();
  }
  el("dockPresent").addEventListener("click", () => present(true));
  leave.addEventListener("click", () => present(false));
  canvas.addEventListener("pointerdown", (e) => {
    if (!state.presenting || e.pointerType === "mouse") return;
    leave.classList.add("show");
    clearTimeout(leaveTimer);
    leaveTimer = setTimeout(() => leave.classList.remove("show"), 3000);
  });

  // One line of help after the opening, gone at the first touch of the map or after a while.
  const hint = el("hint");
  function hideHint() { hint.classList.remove("show"); }
  function showHint() {
    hint.textContent = fine
      ? (zh() ? "拖动旋转 · 滚轮缩放 · 单击一颗星 · / 搜索" : "Drag to orbit · scroll to zoom · click a star · / to search")
      : (zh() ? "拖动旋转 · 双指缩放 · 轻点一颗星" : "Drag to orbit · pinch to zoom · tap a star");
    hint.classList.add("show");
    setTimeout(hideHint, 9000);
    canvas.addEventListener("pointerdown", hideHint, { once: true });
  }

  // Opening: the title stands in the dark while the data loads, the sky fades in as the camera comes in from
  // far above and settles on the usual view, the title dissolves, and then the names and the interface appear.
  // Any input ends it at once. ?intro=0, ?proof=<id> (the proof frames its own view) or reduced motion skip it.
  let opening = null;
  const timers = [];
  // Slow to leave and slow to arrive, so the push-in reads as one long camera move.
  const settle = (x) => (x < 0.5 ? 8 * x ** 4 : 1 - (-2 * x + 2) ** 4 / 2);
  function openingStep(now) {
    const x = Math.max(0, Math.min(1, (now - opening.t0) / opening.ms)), y = settle(x);
    const { from, to } = opening;
    state.yaw = from.yaw + (to.yaw - from.yaw) * y;
    state.pitch = from.pitch + (to.pitch - from.pitch) * y;
    state.zoom = Math.exp(Math.log(from.zoom) + (Math.log(to.zoom) - Math.log(from.zoom)) * y);
    if (x >= 1) opening = null;
    return true;
  }
  function endOpening() {
    timers.splice(0).forEach(clearTimeout);
    if (opening) { openingStep(Infinity); opening = null; draw(); }
    const body = document.body;
    if (!body.classList.contains("titled")) body.classList.add("titled");
    if (body.classList.contains("intro") || body.classList.contains("loading")) showHint();
    body.classList.remove("loading", "intro", "lifting");
    wake();
  }
  function beginOpening() {
    const body = document.body;
    const params = new URLSearchParams(location.search);
    // A playable proof owns the camera. Otherwise use the same selection and flight as a search result.
    const star = byId.get(params.get("star"));
    if (proof?.initialRoute || star) {
      endOpening();
      hideHint();
      if (proof?.initialRoute) proof.start(proof.initialRoute);
      else go(star);
      return;
    }
    sync();
    const skip = params.get("intro") === "0" || params.has("proof") || matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (skip) { endOpening(); return; }
    const to = { yaw: state.yaw, pitch: state.pitch, zoom: state.zoom };
    const now = performance.now();
    opening = { t0: now + 200, ms: 6800, from: { yaw: to.yaw - 1.3, pitch: 1.1, zoom: 0.14 }, to };
    openingStep(now);
    draw();
    body.classList.add("lifting");
    timers.push(setTimeout(() => { body.classList.remove("loading"); body.classList.add("intro"); }, 400));
    timers.push(setTimeout(() => body.classList.add("titled"), 3200));
    timers.push(setTimeout(() => { body.classList.remove("intro", "lifting"); showHint(); wake(); }, 5600));
    const cut = () => { if (opening || body.classList.contains("intro")) endOpening(); };
    canvas.addEventListener("pointerdown", cut);
    canvas.addEventListener("wheel", cut, { passive: true });
    addEventListener("keydown", cut);
  }

  // Spin, held keys and flights advance once per frame.
  const ease = (x) => (x < 0.5 ? 4 * x * x * x : 1 - Math.pow(-2 * x + 2, 3) / 2);
  let last = performance.now();
  function tick(now) {
    const dt = Math.min(0.05, (now - last) / 1000);
    last = now;
    let moved = false;
    if (opening && openingStep(now)) moved = true;
    else if (state.spin && !drag && !pinch) { state.yaw += dt * 0.06; moved = true; }
    else if (state.tour && tourStep(dt, now)) moved = true;
    if (keys.size) {
      const speed = Math.min(canvas.width, canvas.height) * 0.6 * dt;
      const has = (...names) => names.some((n) => keys.has(n));
      shiftTarget((has("d", "arrowright") - has("a", "arrowleft")) * speed, (has("s", "arrowdown") - has("w", "arrowup")) * speed);
      state.yaw += (has("e") - has("q")) * 1.2 * dt;
      moved = true;
    }
    if (proof && proof.camera(now)) { flight = null; moved = true; }  // a flying proof holds the camera
    if (flight) {
      const x = Math.min(1, (now - flight.t0) / flight.ms), y = ease(x);
      state.target = flight.from.map((v, i) => v + (flight.to[i] - v) * y);
      state.zoom = Math.exp(Math.log(flight.z0) + (Math.log(flight.z1) - Math.log(flight.z0)) * y);
      if (x >= 1) flight = null;
      moved = true;
    }
    // With the camera still, only the proof overlay changes. All map controls redraw both layers.
    if (moved) draw();
    else if (proof && proof.active()) drawOverlay(true);
    requestAnimationFrame(tick);
  }
  addEventListener("resize", () => { resize(); draw(); });
  resize();
  beginOpening();
  requestAnimationFrame(tick);
  window.__nebulaPreview = { state, draw, visibleAnchor, project, select, zoomAt, shiftTarget, flyTo, startRoute: (id) => proof && proof.start(id), proof: () => proof, present, showPanel, setMotion };
})();
