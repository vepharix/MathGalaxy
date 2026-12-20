/* Proof routes over the nebula preview, drawn as light gathering on the conclusion (data: build-proof-route).
   Every star the proof touches stays where it is. Within a step all three levels move together: the step's
   level-1 stars are faintly lit from its start, and lines grow slowly out of their stars, level 3 toward the
   star above it, level 2 and the level-1 stars of earlier steps toward the level-1 stars of this one. A line
   that arrives brightens softly and settles to a faint line that stays; a level-1 star is as bright as the share
   of its lines that has come in, and full exactly at the end of its step. The outskirts of the next step set out
   just before. Lines take the colour of the star they come from. The picture depends on the playhead alone, so
   stepping, dragging, replaying and pausing always show the same thing.
   A step lasts as long as its text takes to read. The panel on the right lists the steps; the current one opens
   into lines, human reasoning beside the Lean that says it, and the line being played is lit. The controls
   (steps, pause, replay, camera, dimming, speed and leaving the proof) sit in the dock's proof panel, which stays
   open after a proof is picked on a wide screen; the right panel's × and Esc also leave it. By default the camera
   holds an overview of the whole chain; C (or ?cam=follow) makes it follow the level-1 stars in order, from well
   behind and above with a narrow view so depth stays readable, pulling back at the conclusion. Handling the map
   hands the camera back. Colours, timing and sizes belong to this app only. */
(function (root) {
  "use strict";

  const REST = 3;               // seconds per step outside the proof: the flight in before it, the stillness after it
  const SHORTEST = 7, LONGEST = 150;  // seconds one proof step may take at 1× speed
  const WARM = [1, 0.93, 0.8];
  const LEAD = 1;               // steps of flight into the map before the first step
  const TAN = Math.tan(0.3);    // half the vertical field of view of the following camera (about 34°)
  const EARLY = 0.08;           // how far before a step its level-3 lines may set out, in steps
  const FAINT = { 1: 0.22, 2: 0.4 };  // light of a star before anything has reached it, by level

  const smooth = (x) => (x <= 0 ? 0 : x >= 1 ? 1 : x * x * (3 - 2 * x));
  const ramp = (h, from, to) => smooth((h - from) / (to - from));

  const V = {
    add: (a, b) => [a[0] + b[0], a[1] + b[1], a[2] + b[2]],
    sub: (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]],
    mul: (a, k) => [a[0] * k, a[1] * k, a[2] * k],
    mix: (a, b, t) => [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t],
    len: (a) => Math.hypot(a[0], a[1], a[2]),
    cross: (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]],
    unit(a, fallback) { const l = V.len(a); return l > 1e-9 ? V.mul(a, 1 / l) : fallback; },
  };

  // How long a text takes to read: Chinese at 10 characters a second, formulas and Latin text at 20, code at 26.
  function reading(text, code) {
    let wide = 0, narrow = 0;
    for (const ch of text || "") if (ch > "\u2e7f") wide++; else if (ch > " ") narrow++;
    return code ? (wide + narrow) / 26 : wide / 10 + narrow / 20;
  }
  // seconds[i] is the length of step i at 1×; marks[i] holds where in the step each of its lines begins to be
  // read (the heading goes with the first line), and last its note, as fractions of the step.
  function timing(steps) {
    const seconds = [], marks = [];
    for (const step of steps) {
      const parts = (step.lines || []).map(({ zh, lean }) =>
        0.4 + reading(zh) + (lean ? 0.3 + reading(lean.code, true) + reading(lean.zh) : 0));
      if (step.noteZh) parts.push(0.4 + reading(step.noteZh));
      const heading = reading(step.textZh || step.text) + (parts.length ? 0.4 : 2);
      const total = parts.reduce((a, v) => a + v, heading);
      let at = heading;
      marks.push(parts.map((v, i) => { const from = i ? at / total : 0; at += v; return from; }));
      seconds.push(Math.max(SHORTEST, Math.min(LONGEST, total)));
    }
    return { seconds, marks };
  }
  // Playing time (seconds at 1×) to playhead (steps) and back. Before and after the proof a step lasts REST.
  function clockOf(seconds) {
    const starts = [0];
    for (const s of seconds) starts.push(starts[starts.length - 1] + s);
    const count = seconds.length, total = starts[count];
    return {
      seconds(h) {
        if (h <= 0) return h * REST;
        if (h >= count) return total + (h - count) * REST;
        const i = Math.floor(h);
        return starts[i] + (h - i) * seconds[i];
      },
      steps(t) {
        if (t <= 0) return t / REST;
        if (t >= total) return count + (t - total) / REST;
        let i = 0;
        while (starts[i + 1] <= t) i++;
        return i + (t - starts[i]) / seconds[i];
      },
    };
  }

  // Lines that set out one after another and fill the time from a to b, the last arriving exactly at b. The fewer
  // they are the slower each one travels, so something is always on its way.
  function flow(lines, a, b, least) {
    const n = lines.length, travel = Math.max(least, Math.min(b - a, 2 * (b - a) / (n + 1)));
    lines.forEach((l, i) => {
      l.start = n > 1 ? a + (b - a - travel) * i / (n - 1) : a;
      l.end = i === n - 1 ? b : l.start + travel;
    });
  }

  // Times are in steps: step s runs from s to s + 1, and within it all levels move at once.
  // lines: { from, to, level, start, end, done }, a line growing from start to end and settled at done.
  // stars: { on, lit, full, faint, into }, faintly lit from on to lit, then lit by the lines into it until full.
  // time: where the level-1 stars come on the camera's course.
  function schedule(route, seconds = timing(route.proofSteps).seconds) {
    const count = route.proofSteps.length, clock = clockOf(seconds);
    const later = (h, s) => clock.steps(clock.seconds(h) + s);
    const stars = new Map(), time = new Map(), lines = [];
    const star = (id, level, stage) => stars.set(id, { level, stage, into: [], on: stage, lit: stage, full: stage + 1, faint: FAINT[level] ?? 1 });
    const join = (from, to, level) => {
      const l = { from, to, level, start: 0, end: 0, done: 0 };
      stars.get(to).into.push(l);
      lines.push(l);
      return l;
    };
    const coneStars = route.coneStars || [];
    for (const n of route.nodes) star(n.id, n.level, n.stage);
    for (const [id, , stage] of coneStars) star(id, 3, stage);
    const cone = coneStars.filter(([, above]) => stars.has(above))
      .map(([id, above, stage, hops]) => ({ stage, hops, at: hash(id), line: join(id, above, 3) }));
    for (const e of route.edges) if (stars.has(e.from) && stars.has(e.to)) join(e.from, e.to, e.level);
    for (let s = 0; s < count; s++) {
      // Level 3: the far ends of the branches first, spread evenly so that no moment is crowded.
      const outer = cone.filter((c) => c.stage === s).sort((a, b) => b.hops - a.hops || a.at - b.at).map((c) => c.line);
      flow(outer, s ? s - EARLY : 0, s + 1, Math.max(0.08, Math.min(0.3, 3 / seconds[s])));
      const first = route.nodes.filter((n) => n.stage === s && n.level === 1)
        .sort((a, b) => (a.role === "target") - (b.role === "target"));
      first.forEach((n, i) => {
        const here = stars.get(n.id), from = s + 0.08 * i / first.length;
        const own = here.into.filter((l) => l.level !== 3);
        flow(own.filter((l) => l.level === 1), from, s + 1, 0.75);
        flow(own.filter((l) => l.level !== 1), from, s + 1, 0.4);
        // A star that only level 3 reaches still comes to full light at the end of its step.
        if (!own.length && here.into.length) here.into.reduce((a, l) => (l.end >= a.end ? l : a)).end = s + 1;
        here.on = later(s, -0.8);
        time.set(n.id, s + 0.3 + 0.5 * i / first.length);
      });
    }
    for (const l of lines) l.done = later(l.end, 3);
    // Levels 2 and 3 come on as their first line sets out; a level-2 star then fills as level 3 reaches it.
    const leaves = new Map();
    for (const l of lines) leaves.set(l.from, Math.min(l.start, leaves.get(l.from) ?? Infinity));
    for (const [id, here] of stars) {
      if (here.level === 1) continue;
      here.on = leaves.get(id) ?? here.stage;
      here.lit = later(here.on, 1.5);
      here.full = here.level === 3 ? here.lit : Math.max(here.lit, ...here.into.map((l) => l.end));
    }
    return { time, stars, lines, clock };
  }

  // How much of its way a line has gone, setting out and arriving a little slower than it travels.
  function travelled(l, h) {
    const x = Math.max(0, Math.min(1, (h - l.start) / (l.end - l.start)));
    return 0.4 * x + 0.6 * smooth(x);
  }
  // Light of a star from 0 to 1: faint once it is on, then in proportion to what has come in.
  function lightOf(star, h) {
    if (h >= star.full) return 1;
    const on = ramp(h, star.on, star.lit);
    if (star.level !== 1 && !star.into.length) return on;
    let share = 0;
    for (const l of star.into) share += travelled(l, h);
    share = star.into.length ? share / star.into.length : Math.max(0, h - star.stage);
    return star.faint * on + (1 - star.faint) * share;
  }

  // The proof step shown for a playhead (in steps). A playhead put exactly on a step can come back from the clock
  // a rounding error short of it, so a millionth of a step is forgiven.
  const stepAt = (head, count) => Math.max(0, Math.min(count - 1, Math.floor(head + 1e-6)));

  // Consecutive steps with the same part name, as { name, steps }; steps without one form a part with no name.
  function partsOf(steps) {
    const parts = [];
    for (const step of steps) {
      const name = step.partZh || null, last = parts[parts.length - 1];
      if (last && last.name === name) last.steps.push(step);
      else parts.push({ name, steps: [step] });
    }
    return parts;
  }

  // The camera's course: the level-1 stars in the order they light, entered from six units behind the first.
  // pos maps ids to [x, y, z]; the course is a list of { t, p } with t in steps.
  function course(route, pos, time) {
    const way = route.nodes.filter((n) => n.level === 1 && pos.has(n.id) && time.has(n.id))
      .map((n) => ({ t: time.get(n.id), p: pos.get(n.id) })).sort((a, b) => a.t - b.t);
    const first = way[0].p, next = way.find((w) => V.len(V.sub(w.p, first)) > 1e-6);
    way.unshift({ t: -LEAD, p: V.add(first, V.mul(next ? V.unit(V.sub(first, next.p)) : [0, -1, 0], 6)) });
    return way;
  }
  // Point of the course at a time: straight between its stars, easing in and out of each.
  function along(way, t) {
    if (t <= way[0].t) return way[0].p;
    let k = 0;
    while (k < way.length - 1 && way[k + 1].t <= t) k++;
    if (k === way.length - 1) return way[k].p;
    const x = (t - way[k].t) / (way[k + 1].t - way[k].t);
    return V.mix(way[k].p, way[k + 1].p, x * x * (3 - 2 * x));
  }

  // Direction of the leg of the course that ends at the first star lighting at or after t (the last leg after
  // the conclusion). The following camera looks along it.
  function leg(way, t) {
    let k = way.findIndex((w) => w.t >= t);
    if (k < 1) k = k === 0 ? 1 : way.length - 1;
    for (let j = k - 1; j >= 0; j--) {
      const d = V.sub(way[k].p, way[j].p);
      if (V.len(d) > 1e-6) return V.unit(d);
    }
    return [0, 1, 0];
  }

  function attach(api) {
    const { byId, state, octx, el } = api;
    const data = root.KNOWLEDGE_GALAXY_PROOF_ROUTES || {};
    const routes = (data.routes || []).filter((r) => r.nodes && r.nodes.some((n) => n.inG4 && byId.has(n.id)));
    const zh = () => state.language !== "en";
    const routeName = (r) => (zh() ? r.titleZh || r.title : r.title);
    const nodeName = (n) => (zh() && n.nameZh ? n.nameZh : n.name).replace(/\$([^$]*)\$/g, "$1");

    let play = null;  // { r, pos, sched, clock, marks, lines, byNode, t0, pausedAt, way, cam, free }
    const params = new URLSearchParams(location.search);
    let fly = ["follow", "fly"].includes(params.get("cam"));
    const head = (now = performance.now()) =>
      play ? play.clock.steps(((play.pausedAt ?? now) - play.t0) / 1000 * state.speed) : 0;
    function seek(steps) {
      if (!play) return;
      const now = performance.now();
      play.t0 = now - play.clock.seconds(steps) / state.speed * 1000;
      if (play.pausedAt != null) play.pausedAt = now;
      play.free = false;  // stepping or replaying gives the camera back to the proof
      api.redraw();
    }
    function togglePause() {
      if (!play) return;
      const now = performance.now();
      if (play.pausedAt == null) play.pausedAt = now;
      else { play.t0 += now - play.pausedAt; play.pausedAt = null; }
      panelControls();
    }

    // A star that G4 does not have yet sits just outside the stars it is built on, shifted along a direction
    // fixed by its id so that two of them never coincide; it is marked as not yet in the map.
    function place(r) {
      const pos = new Map();
      for (const n of r.nodes) if (n.inG4 && byId.has(n.id)) pos.set(n.id, byId.get(n.id).coordinate);
      for (const n of r.nodes) {
        if (pos.has(n.id)) continue;
        const near = r.edges.filter((e) => e.to === n.id && pos.has(e.from)).map((e) => pos.get(e.from));
        const list = near.length ? near : r.edges.filter((e) => e.from === n.id && pos.has(e.to)).map((e) => pos.get(e.to));
        const use = list.length ? list : [...pos.values()];
        const m = ["x", "y", "z"].map((k) => use.reduce((a, c) => a + c[k], 0) / use.length);
        const reach = Math.max(...use.map((c) => Math.hypot(c.x, c.y, c.z)));
        const scale = (reach + 0.8) / (Math.hypot(...m) || 1);
        const h = hash(n.id), dir = [Math.cos(h * 6.283), Math.sin(h * 6.283), Math.cos(h * 40.1)];
        const offset = 0.35 + 0.25 * ((h * 977) % 1);
        pos.set(n.id, { x: m[0] * scale + dir[0] * offset, y: m[1] * scale + dir[1] * offset, z: m[2] * scale + dir[2] * offset });
      }
      return pos;
    }

    function start(id) {
      if (innerWidth <= 700) el("controls").classList.remove("open");  // on a phone the panel would cover the map
      const r = routes.find((x) => x.id === id);
      api.deselect();  // the steps take the right column; a star picked during the proof covers them until closed
      play = null;
      state.eye = null;
      if (r) {
        const pos = place(r);
        const conePos = new Map((r.coneStars || []).filter((c) => byId.has(c[0])).map((c) => [c[0], byId.get(c[0]).coordinate]));
        const { seconds, marks } = timing(r.proofSteps);
        const sched = schedule(r, seconds), arr = (m) => new Map([...m].map(([k, c]) => [k, [c.x, c.y, c.z]]));
        const way = course(r, arr(pos), sched.time);
        // Many lines into one star are each drawn fainter, so a hub does not burn white.
        for (const l of sched.lines) l.dim = l.level === 3 ? Math.max(0.2, Math.min(1, 7 / Math.sqrt(sched.stars.get(l.to).into.length))) : 1;
        play = { r, pos, conePos, sched, clock: sched.clock, marks, lines: sched.lines.slice().sort((a, b) => a.done - b.done),
          byNode: new Map(r.nodes.map((n) => [n.id, n])), way, t0: performance.now() + (fly ? LEAD * REST / state.speed * 1000 : 0), pausedAt: null,
          cam: null, free: false };
      }
      document.body.classList.toggle("proof-on", !!play);
      api.sync();  // re-dims the map and, through translate(), refills the menu and the panel
      if (play && !fly) frame();
    }

    // Fit the whole chain and the middle 85% of its cone, as seen from the current direction, into the part
    // of the screen the panels leave free: left of the proof panel on a wide screen, between the title and the
    // proof panel on a phone. Room is kept on the right for the names; on a phone they turn to the left instead.
    function freeArea() {
      const narrow = innerWidth <= 700, box = panel.getBoundingClientRect();
      return { top: narrow ? el("brand").getBoundingClientRect().bottom : 0, bottom: narrow ? box.top : innerHeight,
        width: narrow ? innerWidth : innerWidth - Math.min(box.width * 0.92, innerWidth / 2) };
    }
    // The free area for names, read again only when the window has changed size.
    let room = null, roomAt = "";
    function nameRoom() {
      if (roomAt !== `${innerWidth} ${innerHeight}`) { roomAt = `${innerWidth} ${innerHeight}`; room = freeArea(); }
      return room;
    }
    function axesOf(yaw, pitch) {
      const cy = Math.cos(yaw), sy = Math.sin(yaw), cp = Math.cos(pitch), sp = Math.sin(pitch);
      return { right: [cy, -sy, 0], up: [sy * sp, cy * sp, cp], ahead: [sy * cp, cy * cp, -sp] };
    }
    function frame() {
      const o = overview(state.yaw, state.pitch);
      state.spin = false;
      api.flyTo(o.target, o.zoom, 900);
    }
    function overview(yaw, pitch) {
      const { right, up, ahead } = axesOf(yaw, pitch);
      const along = (axis) => (v) => v.x * axis[0] + v.y * axis[1] + v.z * axis[2];
      const chain = [...play.pos.values()], cone = [...play.conePos.values()];
      const bounds = (axis) => {
        const f = along(axis), own = chain.map(f), rest = cone.map(f).sort((a, b) => a - b);
        const pick = (q) => rest[Math.floor(q * (rest.length - 1))];
        return rest.length ? [Math.min(...own, pick(0.075)), Math.max(...own, pick(0.925))] : [Math.min(...own), Math.max(...own)];
      };
      const [x0, x1] = bounds(right), [y0, y1] = bounds(up);
      const depth = chain.map(along(ahead)).reduce((a, v) => a + v, 0) / chain.length;
      const { top, bottom, width } = freeArea();
      const dpr = api.dprOf();
      const base = api.project({ x: state.target[0], y: state.target[1], z: state.target[2] }).s / state.zoom;
      const names = innerWidth <= 700 ? 0.06 : 0.1;
      const zoom = Math.min(width * 0.72 / Math.max(x1 - x0, 1e-3), (bottom - top) * 0.8 / Math.max(y1 - y0, 1e-3)) * dpr / base;
      const unit = base * zoom / dpr;  // CSS pixels per world unit after the flight
      // Screen offset of the free area's centre from the middle of the screen, in world units.
      const shiftX = (innerWidth / 2 - width / 2 + names * width) / unit, shiftY = ((top + bottom) / 2 - innerHeight / 2) / unit;
      const mx = (x0 + x1) / 2 + shiftX, my = (y0 + y1) / 2 + shiftY;
      return { target: [0, 1, 2].map((i) => right[i] * mx + up[i] * my + ahead[i] * depth), zoom };
    }

    // ---- The flying camera: a pose is a look point, a view direction, an eye distance and a field of view;
    // the camera eases toward the pose of the moment, so the dive in, the course and the pull back are one move.
    // On the course: just behind the point the proof has reached, looking along the leg toward the next star,
    // as far back as 1.6 of that leg (14 to 36 units) and a third of that above, looking through a narrow
    // field of view, so the chain ahead and the volleys arriving keep their sizes and depth stays readable.
    function flyPose(h) {
      const way = play.way, look = along(way, h + 0.1), heading = leg(way, h + 0.1);
      let k = way.findIndex((w) => w.t >= h + 0.1);
      if (k < 1) k = k === 0 ? 1 : way.length - 1;
      const back = Math.min(36, Math.max(14, 1.6 * V.len(V.sub(way[k].p, way[k - 1].p))));
      const offset = V.add(V.mul(heading, -back), [0, 0, 0.35 * back]);
      return pose(look, V.mul(offset, -1 / V.len(offset)), V.len(offset), TAN);
    }
    // The look point is moved so that it shows in the middle of the part of the screen the panels leave free.
    function pose(look, dir, dist, tan) {
      const { right, up } = axesOf(Math.atan2(dir[0], dir[1]), Math.asin(-dir[2]));
      const { top, bottom, width } = freeArea(), unit = innerHeight / 2 / (dist * tan);
      const dx = (innerWidth / 2 - width / 2) / unit, dy = ((top + bottom) / 2 - innerHeight / 2) / unit;
      return { at: V.add(look, V.add(V.mul(right, dx), V.mul(up, dy))), dir, dist, tan };
    }
    function camera(now) {
      if (!play || !fly || play.free) return false;
      const dt = play.camAt ? Math.min(0.1, (now - play.camAt) / 1000) : 0;
      play.camAt = now;
      const h = head(now), done = h >= play.r.proofSteps.length - 0.02;
      if (!play.cam) {
        const { ahead } = axesOf(state.yaw, state.pitch), dist = api.eye();
        play.cam = { at: state.target.slice(), dir: ahead, ld: Math.log(dist), lt: Math.log(api.zoomFor(dist, 1) / state.zoom) };
      }
      const c = play.cam;
      if (!done) play.over = null;
      else if (!play.over) {
        // The pull back: turned half a radian and looking down, the whole chain and most of its cone in view.
        const yaw = Math.atan2(c.dir[0], c.dir[1]) + 0.5, pitch = 0.55, o = overview(yaw, pitch);
        play.over = { at: o.target, dir: axesOf(yaw, pitch).ahead, dist: api.farEye, tan: api.zoomFor(api.farEye, 1) / o.zoom };
      }
      const goal = done ? play.over : flyPose(h), k = 1 - Math.exp(-dt / (done ? 1 : 0.7));
      c.at = V.mix(c.at, goal.at, k);
      c.dir = V.unit(V.mix(c.dir, goal.dir, k), goal.dir);
      c.ld += (Math.log(goal.dist) - c.ld) * k;
      c.lt += (Math.log(goal.tan) - c.lt) * k;
      const dist = Math.exp(c.ld);
      state.target = c.at.slice();
      state.eye = dist;
      state.yaw = Math.atan2(c.dir[0], c.dir[1]);
      state.pitch = Math.asin(Math.max(-1, Math.min(1, -c.dir[2])));
      state.zoom = api.zoomFor(dist, Math.exp(c.lt));
      state.spin = false;
      return true;
    }
    function setFly(on) {
      fly = on;
      if (play) {
        Object.assign(play, { cam: null, over: null, free: false });
        if (!fly) { state.eye = null; frame(); }
      }
      panelControls();
    }

    // ---- Drawing on the overlay canvas. ----
    const rgba = (c, a) => `rgba(${Math.round(c[0] * 255)},${Math.round(c[1] * 255)},${Math.round(c[2] * 255)},${a})`;
    const mix = (a, b, t) => a.map((v, i) => v + (b[i] - v) * t);
    const lerp = (a, b, t) => ({ x: a.x + (b.x - a.x) * t, y: a.y + (b.y - a.y) * t });
    const colourOf = (id) => (byId.has(id) ? api.colourOf(id) : WARM);
    // Colours worked out once per star colour: hundreds of lines and up to two thousand cone stars ask for them every frame.
    const once = (make) => { const made = new Map(); return (c) => { if (!made.has(c)) made.set(c, make(c)); return made.get(c); }; };
    const tintOf = once((c) => { const t = mix(c, WARM, 0.25); return { c: t, key: rgba(t, 1) }; });
    // Level 3 is batched by colour; near-equal colours share a batch.
    const coneInk = once((c) => rgba(mix(c, WARM, 0.3).map((v) => Math.round(v * 31) / 31), 1));
    function line(a, b, colour, width, alpha) {
      octx.globalAlpha = alpha;
      octx.beginPath();
      octx.moveTo(a.x, a.y);
      octx.lineTo(b.x, b.y);
      octx.strokeStyle = colour;
      octx.lineWidth = width;
      octx.stroke();
      octx.globalAlpha = 1;
    }
    function glow(q, radius, colour, alpha) {
      const g = octx.createRadialGradient(q.x, q.y, 0, q.x, q.y, radius);
      g.addColorStop(0, `rgba(255,253,246,${alpha})`);
      g.addColorStop(0.22, rgba(colour, alpha * 0.65));
      g.addColorStop(1, rgba(colour, 0));
      octx.fillStyle = g;
      octx.beginPath();
      octx.arc(q.x, q.y, radius, 0, Math.PI * 2);
      octx.fill();
    }
    function dot(q, radius, colour, alpha) {
      octx.globalAlpha = alpha;
      octx.beginPath();
      octx.arc(q.x, q.y, radius, 0, Math.PI * 2);
      octx.fillStyle = colour;
      octx.fill();
      octx.globalAlpha = 1;
    }
    function ring(q, radius, colour, alpha, width, dash) {
      octx.beginPath();
      octx.setLineDash(dash || []);
      octx.arc(q.x, q.y, radius, 0, Math.PI * 2);
      octx.strokeStyle = rgba(colour, alpha);
      octx.lineWidth = width;
      octx.stroke();
      octx.setLineDash([]);
    }

    // Opacity and width of a settled line, and how much an arriving one adds at most, by level.
    const LINE = { 1: { rest: 0.5, width: 1.4, most: 0.5 }, 2: { rest: 0.32, width: 1.1, most: 0.5 }, 3: { rest: 0.11, width: 0.7, most: 0.22 } };
    const UNLIT = 0.18, LIT = 0.2;  // a level-3 star before its line sets out, and what it gains then
    const into = (map, key, make) => { if (!map.has(key)) map.set(key, make()); return map.get(key); };

    function paintDots(ctx, dots, radius, alpha) {
      ctx.globalAlpha = alpha;
      for (const [ink, list] of dots) {
        ctx.fillStyle = ink;
        ctx.beginPath();
        for (const q of list) { ctx.moveTo(q.x + radius, q.y); ctx.arc(q.x, q.y, radius, 0, Math.PI * 2); }
        ctx.fill();
      }
      ctx.globalAlpha = 1;
    }
    // Level 3 is drawn fainter where the whole chain is small on the screen (a phone, or zoomed far out), or its
    // thousand lines would run together into white.
    const crowdOf = (unit) => Math.max(0.25, Math.min(1, 110 * unit / (play.conePos.size || 1)));
    const dotSize = () => 0.6 + 0.4 * play.crowd;
    function paintUnlit(ctx, at, dpr) {
      const dots = new Map();
      for (const id of play.conePos.keys()) if (at.has(id)) into(dots, coneInk(colourOf(id)), () => []).push(at.get(id));
      paintDots(ctx, dots, 0.9 * dotSize() * dpr, UNLIT * play.crowd);
    }
    // Settled lines (a run of play.lines) with their level-3 stars, one path per colour and opacity.
    function paintSettled(ctx, at, from, to, dpr) {
      const paths = new Map(), dots = new Map();
      for (let i = from; i < to; i++) {
        const l = play.lines[i], a = at.get(l.from), b = at.get(l.to);
        if (!a) continue;
        const cone = l.level === 3, ink = cone ? coneInk(colourOf(l.from)) : tintOf(colourOf(l.from)).key;
        if (cone) into(dots, ink, () => []).push(a);
        if (!b) continue;
        const alpha = LINE[l.level].rest * l.dim * (cone ? play.crowd : 1);
        into(paths, `${l.level} ${alpha.toFixed(3)} ${ink}`, () => ({ ink, alpha, width: LINE[l.level].width, list: [] })).list.push(a, b);
      }
      for (const { ink, alpha, width, list } of paths.values()) {
        ctx.globalAlpha = alpha;
        ctx.strokeStyle = ink;
        ctx.lineWidth = width * dpr;
        ctx.beginPath();
        for (let i = 0; i < list.length; i += 2) { ctx.moveTo(list[i].x, list[i].y); ctx.lineTo(list[i + 1].x, list[i + 1].y); }
        ctx.stroke();
      }
      paintDots(ctx, dots, 1.2 * dotSize() * dpr, LIT * play.crowd);
    }
    // What has settled never changes again in a fixed view: there it is kept on a canvas of its own and only added
    // to, always in the same whole batches, so the picture does not depend on how the moment was reached.
    const layer = document.createElement("canvas"), lctx = layer.getContext("2d"), BATCH = 256;
    function drawSettled(at, count, still, dpr) {
      const whole = count - count % BATCH;
      const batches = (ctx, from) => { for (let i = from; i < whole; i += BATCH) paintSettled(ctx, at, i, i + BATCH, dpr); };
      if (!still) {
        paintUnlit(octx, at, dpr);
        batches(octx, 0);
        paintSettled(octx, at, whole, count, dpr);
        return;
      }
      if (play.kept == null || whole < play.kept) {
        layer.width = octx.canvas.width;  // this also clears it
        layer.height = octx.canvas.height;
        lctx.globalCompositeOperation = "lighter";
        lctx.lineCap = "round";
        paintUnlit(lctx, at, dpr);
        play.kept = 0;
      }
      batches(lctx, play.kept);
      play.kept = whole;
      octx.drawImage(layer, 0, 0);
      paintSettled(octx, at, whole, count, dpr);
    }

    function draw(sameView) {
      if (!play) return;
      const now = performance.now(), dpr = api.dprOf(), h = head(now);
      const { r, sched, clock, lines } = play;
      const count = r.proofSteps.length, current = stepAt(h, count), seconds = clock.seconds(h);
      const still = sameView && !!play.at;
      if (!still) {
        const view = api.viewNow();
        play.at = new Map();
        for (const list of [play.pos, play.conePos]) for (const [id, c] of list) {
          const q = api.project(c, view);
          if (q.front) play.at.set(id, q);
        }
        const [x, y, z] = state.target;
        play.crowd = crowdOf(api.project({ x, y, z }, view).s / dpr);
        play.kept = null;
      }
      const at = play.at;
      octx.save();
      octx.globalCompositeOperation = "lighter";
      octx.lineCap = "round";

      let settled = 0;
      while (settled < lines.length && lines[settled].done <= h) settled++;
      drawSettled(at, settled, still, dpr);

      // Lines on their way: each grows out of its star, brightens softly once it has arrived and sinks to its
      // settled light. With many under way each adds less, so the sum stays even.
      const moving = [];
      for (let i = settled; i < lines.length; i++) if (lines[i].start < h) moving.push(lines[i]);
      const share = Math.min(1, 8 / Math.sqrt(moving.length || 1));
      for (const l of moving) {
        const a = at.get(l.from), b = at.get(l.to), { rest, width, most } = LINE[l.level], cone = l.level === 3;
        if (!a) continue;
        const begun = ramp(h, l.start, l.start + 0.2 * (l.end - l.start)), past = (h - l.end) / (l.done - l.end);
        const bloom = past <= 0 ? 0.35 * begun : past < 0.3 ? 0.35 + 0.65 * smooth(past / 0.3) : 1 - smooth((past - 0.3) / 0.7);
        const c = colourOf(l.from), ink = cone ? coneInk(c) : tintOf(c).key;
        const thin = cone ? play.crowd : 1;
        if (cone) dot(a, (1.2 + 0.8 * bloom) * dotSize() * dpr, ink, (LIT + 0.15 * bloom) * begun * thin);
        if (!b) continue;
        const gone = travelled(l, h), q = gone < 1 ? lerp(a, b, gone) : b;
        line(a, q, ink, width * dpr, (rest * begun + most * share * bloom) * l.dim * thin);
        const tip = begun * (1 - smooth((gone - 0.85) / 0.15));  // the tip melts into the star it reaches
        if (cone) { if (tip > 0) dot(q, 0.9 * dotSize() * dpr, ink, 0.4 * share * tip * thin); continue; }
        line(a, q, ink, 4.5 * width * dpr, 0.2 * bloom);
        if (tip > 0) glow(q, (l.level === 1 ? 6 : 4.5) * dpr, tintOf(c).c, 0.5 * tip);
      }

      // Stars: their light follows what has come in; level 1 is larger, with a thin ring while its step is current.
      const target = r.target.star;
      const since = (step) => seconds - clock.seconds(step);  // seconds at 1× since a step began
      const fresh = (n) => 1 - smooth(since(n.stage + 1) / 1.5);  // 1 during the star's step, then fading
      const light = new Map();
      for (const n of r.nodes) {
        const q = at.get(n.id), star = sched.stars.get(n.id), l = lightOf(star, h);
        light.set(n.id, l);
        if (!q) continue;
        const c = colourOf(n.id), isTarget = n.id === target;
        if (!n.inG4) ring(q, (4 + (n.level === 1 ? 11 : 4) * l) * dpr, WARM, 0.18 + 0.17 * l, 1 * dpr, [2 * dpr, 3 * dpr]);
        if (l <= 0) continue;
        if (n.level === 1) {
          // Stars of earlier steps step back, so that neighbours do not add up to one white patch.
          const strong = isTarget ? 0.9 : 0.45 + 0.4 * fresh(n);
          glow(q, (5 + (isTarget ? 6 : 2) * l) * dpr, mix(c, WARM, 0.3), strong * l);
          const about = ramp(h, star.on, star.lit) * fresh(n);
          if (!isTarget && about > 0.01) ring(q, 11 * dpr, WARM, 0.4 * about, 1 * dpr);
        } else glow(q, (3.2 + 1.8 * l) * dpr, c, 0.36 * l);
        // The conclusion ends in a wide, slow halo.
        if (isTarget && h > count) glow(q, (30 + 3 * Math.sin(since(count) / 1.6)) * dpr, WARM, 0.3 * smooth(since(count) / 2.5));
      }

      // Names: the conclusion always; the current step's stars bright; earlier main stars dimmer; the current
      // step's level-2 stars small and faint. A name that would overlap an earlier one is skipped.
      octx.globalCompositeOperation = "source-over";
      octx.textBaseline = "middle";
      octx.shadowColor = "#000";
      octx.shadowBlur = 4 * dpr;
      const rankOf = (n) => (n.id === target ? 0 : n.stage === current ? (n.level === 1 ? 1 : 3) : n.level === 1 ? 2 : 9);
      const shown = r.nodes.filter((n) => at.has(n.id) && (n.id === target || light.get(n.id) > 0) && rankOf(n) < 9)
        .sort((a, b) => rankOf(a) - rankOf(b) || (sched.time.get(b.id) ?? 0) - (sched.time.get(a.id) ?? 0));
      const placed = [], free = nameRoom(), right = free.width * dpr, top = free.top * dpr;
      for (const n of shown) {
        const q = at.get(n.id), rank = rankOf(n), star = sched.stars.get(n.id);
        const on = ramp(h, star.on, star.lit), near = fresh(n);
        const size = rank === 0 ? 15 : rank === 3 ? 10.5 : 11 + 2 * near;
        const text = nodeName(n);
        octx.font = `${size * dpr}px "Noto Serif SC", "Source Han Serif SC", "Songti SC", SimSun, serif`;
        const dx = (rank === 0 ? 16 : rank === 3 ? 8 : 8 + 7 * near) * dpr;
        if (innerWidth <= 700 && (q.x < 0 || q.x > octx.canvas.width)) continue;
        const box = api.nameBox(q, dx, text, (size + 4) * dpr, dpr);
        // A name that would run under the panel is set to the left of its star.
        if (innerWidth > 700 && q.x < right && box.x + box.w > right && q.x - dx > box.w) box.x = q.x - dx - box.w;
        // On a phone, one that would run under the search field is set below its star, or left out with a star
        // that is itself under the field.
        if (innerWidth <= 700 && box.y - box.h / 2 < top) {
          if (q.y <= top) continue;
          box.y = q.y + box.h / 2 + 12 * dpr;
        }
        if (placed.some((o) => box.x < o.x + o.w && o.x < box.x + box.w && Math.abs(o.y - box.y) < (o.h + box.h) / 2)) continue;
        placed.push(box);
        // Level-2 names leave just before the step does.
        const alpha = rank === 0 ? 0.5 + 0.48 * light.get(n.id) : rank === 3 ? 0.5 * on * smooth(-since(n.stage + 1) / 1.2) : (0.6 + 0.35 * near) * on;
        octx.fillStyle = rank === 0 ? `rgba(255,238,205,${alpha})` : rank === 3 ? `rgba(214,210,200,${alpha})` : `rgba(244,238,222,${alpha})`;
        api.drawName(text, box);
      }
      octx.restore();
      panelFrame(h);
    }

    // ---- Proof menu in the left column (button, list, replay and speed). ----
    function fillMenu() {
      el("routeLabel").textContent = play ? routeName(play.r) : zh() ? "选择一条证明" : "Choose a proof";
      const menu = el("routeMenu");
      menu.replaceChildren(...routes.map((r) => {
        const li = document.createElement("li");
        li.className = play && play.r.id === r.id ? "on" : "";
        const name = document.createElement("b");
        name.textContent = routeName(r);
        const size = document.createElement("span");
        size.className = "k";
        size.textContent = `${r.proofSteps.length} ${zh() ? "步" : "steps"}`;
        li.append(name, size);
        li.addEventListener("click", () => { menu.classList.remove("open"); start(r.id); });
        return li;
      }));
    }
    el("proofs").style.display = routes.length ? "" : "none";
    el("routeButton").addEventListener("click", () => el("routeMenu").classList.toggle("open"));
    addEventListener("mousedown", (e) => { if (!el("proofs").contains(e.target)) el("routeMenu").classList.remove("open"); });
    function replay() { if (play) { play.pausedAt = null; seek(fly ? -LEAD : 0); panelControls(); } }
    // Play and pause, as in a video player: once the proof has ended it starts again.
    function playPause() {
      if (play && play.pausedAt == null && head() >= play.r.proofSteps.length) replay();
      else togglePause();
    }
    el("replay").addEventListener("click", replay);
    el("speed").addEventListener("input", (e) => {
      const h = head();
      state.speed = Number(e.target.value);
      seek(h);
      speedShown();
      panelControls();
    });
    function speedShown() {
      el("speedValue").textContent = state.speed.toFixed(1) + "×";
    }
    speedShown();
    // Dimming the stars a proof does not touch is an option (on by default, ?dim=0 turns it off).
    el("proofDim").addEventListener("click", () => { state.proofDim = !state.proofDim; api.sync(); });

    // ---- Controls in the proof panel. ----
    for (const b of document.querySelectorAll("#proofControls [data-act]")) {
      b.addEventListener("click", () => (b.dataset.act === "play" ? playPause() : jump(b.dataset.act === "next" ? 1 : -1)));
    }
    for (const b of document.querySelectorAll("#proofControls [data-cam]")) b.addEventListener("click", () => setFly(b.dataset.cam === "follow"));
    el("proofStop").addEventListener("click", () => start(""));

    // ---- The proof panel on the right: steps slide past like a pipeline, the current one lit. ----
    let panel = el("proofPanel");
    if (!panel) {
      panel = document.createElement("aside");
      panel.id = "proofPanel";
      document.body.append(panel);
    }
    let shownStep = -1, shownLine = -1, followed = "", builtFor = null, builtIn = null, handScrolled = -Infinity;
    let steps = [];  // per step of the built panel: { li, progress, parts }, its rows and note
    const make = (tag, className, text) => {
      const e = document.createElement(tag);
      if (className) e.className = className;
      if (text != null) e.textContent = text;
      return e;
    };
    // On a phone the Lean side is folded away until asked for; the choice is remembered.
    const LEAN_KEY = "math-galaxy-lean";
    let leanShown = false;
    try { leanShown = localStorage.getItem(LEAN_KEY) === "1"; } catch { /* storage may be blocked */ }
    function showLean(on) {
      leanShown = on;
      panel.classList.toggle("no-lean", !on);
      const button = panel.querySelector(".pp-toggle");
      if (!button) return;
      button.textContent = on ? T("收起 Lean", "Hide Lean") : T("对照 Lean", "Show Lean");
      button.setAttribute("aria-pressed", String(on));
    }
    const T = (zhText, enText) => (zh() ? zhText : enText);
    // The panel is rebuilt only for another proof, a replay or another language, so clicking the map (which
    // re-syncs the page) leaves it, and where it is scrolled, alone.
    function buildPanel() {
      if (play === builtFor && state.language === builtIn) { panelControls(); return; }
      builtFor = play;
      builtIn = state.language;
      shownStep = shownLine = -1;
      followed = "";
      steps = [];
      handScrolled = -Infinity;
      panel.replaceChildren();
      if (!play) return;
      const { r } = play;
      const headBox = document.createElement("header");
      headBox.innerHTML = `<h2></h2><button class="pp-toggle"></button><button class="pp-close">×</button><div class="pp-bar"><i></i></div><p class="pp-part"></p>`;
      headBox.querySelector("h2").textContent = routeName(r);
      const close = headBox.querySelector(".pp-close"), toggle = headBox.querySelector(".pp-toggle"), bar = headBox.querySelector(".pp-bar");
      close.title = T("退出证明 · Esc", "Leave the proof · Esc");
      close.addEventListener("click", () => start(""));
      if (!r.proofSteps.some((step) => (step.lines || []).some((l) => l.lean))) toggle.remove();
      toggle.addEventListener("click", () => {
        showLean(!leanShown);
        try { localStorage.setItem(LEAN_KEY, leanShown ? "1" : "0"); } catch { /* not remembered */ }
        handScrolled = -Infinity;
        followed = "";
      });
      // The hairline under the title can be dragged; the proof waits while it is held.
      bar.title = T("拖动进度", "Drag to move through the proof");
      const scrub = (e) => {
        const box = bar.getBoundingClientRect(), x = Math.max(0, Math.min(1, (e.clientX - box.left) / box.width));
        handScrolled = -Infinity;
        seek(x * r.proofSteps.length);
      };
      bar.addEventListener("pointerdown", (e) => {
        if (e.button) return;
        const running = play.pausedAt == null;
        if (running) togglePause();
        bar.setPointerCapture(e.pointerId);
        scrub(e);
        bar.addEventListener("pointermove", scrub);
        bar.addEventListener("lostpointercapture", () => {
          bar.removeEventListener("pointermove", scrub);
          if (running && play && play.pausedAt != null) togglePause();
        }, { once: true });
      });
      const track = document.createElement("div");
      track.className = "pp-track";
      // Scrolling the steps by hand holds the automatic scrolling for six seconds.
      for (const type of ["wheel", "touchmove", "pointerdown"]) track.addEventListener(type, () => { handScrolled = performance.now(); }, { passive: true });
      // One section per part of the proof, under its name; a proof without parts is a single plain list.
      const list = document.createElement("div");
      list.className = "pp-list";
      const lists = partsOf(r.proofSteps).flatMap(({ name, steps }) => {
        const section = document.createElement("section"), ol = document.createElement("ol");
        if (name) {
          const heading = document.createElement("h3");
          heading.textContent = name;
          section.append(heading);
        }
        section.append(ol);
        list.append(section);
        return steps.map(() => ol);
      });
      r.proofSteps.forEach((step, i) => {
        const li = document.createElement("li");
        const number = document.createElement("span");
        number.className = "pp-n";
        number.textContent = String(i + 1).padStart(2, "0");
        const body = document.createElement("div");
        const text = make("p", "pp-head", zh() ? step.textZh : step.text || step.textZh);
        const stars = document.createElement("div");
        stars.className = "pp-stars";
        // Each star of the step links to its declaration in the fixed mathlib source.
        for (const id of step.nodes) {
          const n = play.byNode.get(id), source = step.sources.find((s) => s.declaration === n.declaration);
          const chip = document.createElement(source && source.url ? "a" : "span");
          chip.textContent = nodeName(n);
          if (source) {
            if (source.url) { chip.href = source.url; chip.target = "_blank"; chip.rel = "noopener"; }
            chip.title = source.name.replace(/^_private\..*?\.0\./, "") + T("\n打开 mathlib 源码", "\nOpen the mathlib source");
          }
          stars.append(chip);
        }
        body.append(text);
        li.append(number, body);
        const parts = stepParts(step);
        if (parts.length) {
          const box = make("div", "pp-lines"), heads = make("div", "pp-cols");
          heads.append(make("span", "", T("人的推理", "Reasoning")), make("span", "", "Lean"));
          box.append(heads, ...parts, stars);
          li.append(box);
          li.classList.add("pp-full");
        } else body.append(stars);
        const progress = make("i", "pp-prog");
        li.append(progress);
        li.addEventListener("click", (e) => {
          if (e.target.closest("a, .pp-source") || String(getSelection())) return;
          const at = parts.findIndex((part) => part.contains(e.target));
          if (at < 0 && innerWidth <= 700) return;
          handScrolled = -Infinity;
          seek(i + (at < 0 ? 0 : play.marks[i][at]));
        });
        steps.push({ li, progress, parts });
        lists[i].append(li);
      });
      track.append(list);
      panel.append(headBox, track);
      showLean(leanShown);
      panelControls();
    }
    // The lines of a step, each a row of two cells, and its note. The Lean cell opens the declaration's source.
    function stepParts(step) {
      const parts = (step.lines || []).map(({ zh: say, lean }) => {
        const row = make("div", "pp-line");
        row.append(make("p", "pp-say", say));
        if (!lean) return row;
        const cell = make("div", "pp-lean"), source = (data.leanSources || {})[lean.declaration];
        cell.append(make("code", "", lean.code), make("p", "", lean.zh));
        row.append(cell);
        if (!source) return row;
        cell.title = T("展开完整的 Lean 源码", "Open the full Lean source");
        cell.tabIndex = 0;
        cell.setAttribute("role", "button");
        cell.setAttribute("aria-expanded", "false");
        let box = null, held = false;
        const turn = (e) => {
          e.stopPropagation();
          if (String(getSelection())) return;
          handScrolled = performance.now();
          if (box) { box.remove(); box = null; }
          else row.append(box = sourceBox(lean, source));
          cell.setAttribute("aria-expanded", String(!!box));
          // Reading the source takes longer than the line: the proof waits, and goes on when it is closed.
          if (box && play.pausedAt == null) { togglePause(); held = true; }
          else if (!box && held) { held = false; if (play.pausedAt != null) togglePause(); }
        };
        cell.addEventListener("click", turn);
        cell.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); turn(e); } });
        return row;
      });
      if (step.noteZh) {
        const note = make("div", "pp-note");
        note.append(make("span", "", T("Lean 的走法", "How Lean goes")), make("p", "", step.noteZh));
        parts.push(note);
      }
      return parts;
    }
    function sourceBox(lean, source) {
      const box = make("div", "pp-source"), link = make("a", "", `${lean.name || lean.declaration} ↗`);
      link.href = source.url;
      link.target = "_blank";
      link.rel = "noopener";
      link.title = T("打开 mathlib 源码", "Open the mathlib source");
      box.append(link, make("pre", "", source.code));
      if (source.truncated) box.append(make("small", "", T("源码较长，这里只显示开头，全文见上面的链接。", "Only the beginning is shown; the link has all of it.")));
      return box;
    }
    function panelControls() {
      el("proofDim").classList.toggle("on", state.proofDim);
      for (const b of document.querySelectorAll("#proofControls [data-cam]")) b.classList.toggle("on", (b.dataset.cam === "follow") === fly);
      const titles = { prev: T("上一步 · ←", "Previous step · ←"), play: T("暂停 / 继续 · 空格", "Pause / play · Space"), next: T("下一步 · →", "Next step · →") };
      for (const b of document.querySelectorAll("#proofControls [data-act]")) b.title = titles[b.dataset.act];
      el("replay").title = T("重放", "Replay");
      el("proofDim").setAttribute("aria-checked", String(state.proofDim));
      el("proofDim").title = T("压暗证明以外的星", "Dim the stars the proof does not touch");
      el("proofStop").title = T("退出证明 · Esc", "Leave the proof · Esc");
      if (play) document.querySelector('#proofControls [data-act="play"]').classList.toggle("paused", play.pausedAt != null);
    }
    function panelFrame(h) {
      const count = steps.length, current = stepAt(h, count), gone = h - current + 1e-6, now = steps[current];
      if (!now) return;
      panel.querySelector(".pp-bar i").style.width = `${Math.max(0, Math.min(100, 100 * h / count))}%`;
      now.progress.style.width = `${Math.max(0, Math.min(1, gone)) * 100}%`;
      const at = play.marks[current].findLastIndex((from) => gone >= from);
      const track = panel.querySelector(".pp-track"), phone = innerWidth <= 700;
      if (current !== shownStep) {
        shownStep = current;
        shownLine = -1;
        el("proofAt").textContent = `${current + 1} / ${count}`;
        // Opening one step and closing another moves the text; keep the new step where the eye has it.
        const before = now.li.getBoundingClientRect().top;
        steps.forEach(({ li, progress }, i) => {
          li.classList.remove("done", "now", "next");
          li.classList.add(i < current ? "done" : i === current ? "now" : "next");
          if (i !== current) progress.style.width = i < current ? "100%" : "0";
        });
        // A part is lit while one of its steps is the current one.
        for (const section of panel.querySelectorAll(".pp-list section")) {
          section.className = section.querySelector("li.now") ? "now" : section.querySelector("li:last-child.done") ? "done" : "next";
        }
        const part = panel.querySelector(".pp-part");
        part.textContent = now.li.closest("section").querySelector("h3")?.textContent || "";
        part.hidden = !part.textContent;
        panel.querySelector(".pp-list").style.paddingBottom = "";
        track.scrollTop = phone ? 0 : track.scrollTop + now.li.getBoundingClientRect().top - before;
      }
      if (at !== shownLine) {
        shownLine = at;
        now.parts.forEach((part, i) => { part.classList.toggle("on", i === at); });
      }
      // Follow the step and then the line being read, unless the track was just scrolled by hand.
      const key = `${current} ${at}`;
      if (key === followed || performance.now() - handScrolled <= 6000) return;
      const first = !followed.startsWith(`${current} `);
      followed = key;
      follow(track, now, now.parts[at], first, phone);
    }
    // Nothing is laid over the track, and it always comes to rest with the top of a heading or a line at its upper
    // edge, so no text is covered or cut there. A new step that is short keeps a little of what came before it; a
    // line is moved only when it would leave the track.
    function follow(track, { li, parts }, line, first, phone) {
      const box = track.getBoundingClientRect(), tall = track.clientHeight, list = track.firstElementChild;
      const y = (e) => e.getBoundingClientRect().top - box.top + track.scrollTop;
      const edges = [...list.querySelectorAll("h3, li"), ...parts].filter((e) => e.offsetHeight).map(y).sort((a, b) => a - b);
      const rest = (least) => edges.find((edge) => edge >= least - 1) ?? least;
      let top = rest(!first ? track.scrollTop : phone ? 0 : y(li) - Math.max(0, Math.min(tall * 0.22, tall * 0.9 - li.offsetHeight)));
      if (line) {
        const from = y(line), to = from + line.offsetHeight, low = tall * (phone ? 1 : 0.94);
        if (to > top + low) top = rest(to - low);
        if (from < top) top = from;
      }
      // Room below the last lines, so that they too can come to rest at an edge.
      const short = top - (list.offsetHeight - tall);
      if (short > 0) list.style.paddingBottom = `${Math.ceil(parseFloat(getComputedStyle(list).paddingBottom) + short)}px`;
      if (Math.abs(top - track.scrollTop) > 1) track.scrollTo({ top, behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
    }
    function jump(delta) {
      if (!play) return;
      const count = play.r.proofSteps.length;
      handScrolled = -Infinity;  // asking for a step also asks to see it
      seek(Math.max(0, Math.min(count - 1, stepAt(head(), count) + delta)));
    }

    // Keys: Space and the side arrows (app.js) pause and step; P, [ and ] still do the same. C switches the camera,
    // X or Esc leaves, V hides everything but the sky and the proof for recording.
    addEventListener("keydown", (e) => {
      if ((e.target instanceof HTMLInputElement && e.target.type !== "range") || e.ctrlKey || e.metaKey || e.altKey) return;
      const k = e.key.toLowerCase();
      if (k === "v") { document.body.classList.toggle("proof-clean"); return; }
      if (!play) return;
      if (k === "x") { start(""); return; }
      if (k === "p") playPause();
      else if (k === "[") jump(-1);
      else if (k === "]") jump(1);
      else if (k === "c") setFly(!fly);
    });

    fillMenu();
    // ?proof=<id> opens the page with that proof playing, for recording.
    const wanted = params.get("proof");
    return {
      initialRoute: routes.some((r) => r.id === wanted) ? wanted : null,
      active: () => !!play,
      has: (id) => !!play && play.pos.has(id),
      toggle: playPause,
      jump,
      start,
      draw,
      camera,
      seek: (steps) => { seek(steps); if (play && play.pausedAt == null) togglePause(); },
      release: () => { if (play && fly) play.free = true; },
      following: () => !!play && fly && !play.free,
      overview: () => { if (fly) setFly(false); },
      reframe: () => { if (!play) return; if (fly) { play.free = false; play.cam = null; } else frame(); },
      translate: () => { fillMenu(); buildPanel(); },
    };
  }

  function hash(text) {
    let h = 2166136261;
    for (const ch of text) h = Math.imul(h ^ ch.charCodeAt(0), 16777619);
    return (h >>> 0) / 4294967296;
  }

  const api = { attach, timing, clockOf, schedule, travelled, lightOf, stepAt, partsOf, course, along, leg };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.KnowledgeGalaxyRoute = api;
})(typeof window !== "undefined" ? window : globalThis);
