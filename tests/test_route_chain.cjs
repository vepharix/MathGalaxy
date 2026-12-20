const assert = require("node:assert/strict");
const test = require("node:test");
const { timing, clockOf, schedule, travelled, lightOf, stepAt, partsOf, course, along, leg } = require("../apps/star-map/route.js");

// Two proof steps: level-2 S feeds level-1 A in step 0; A feeds the conclusion T in step 1, and a second
// level-2 star U also feeds T.
const route = {
  proofSteps: [{ order: 0 }, { order: 1 }],
  nodes: [
    { id: "S", level: 2, role: "secondary", stage: 0 },
    { id: "A", level: 1, role: "primary", stage: 0 },
    { id: "U", level: 2, role: "secondary", stage: 1 },
    { id: "T", level: 1, role: "target", stage: 1 },
  ],
  edges: [
    { from: "S", to: "A", level: 2 },
    { from: "A", to: "T", level: 1 },
    { from: "U", to: "T", level: 2 },
  ],
};
// The same chain with level-3 stars in both steps, the far ones hanging on nearer ones.
const busy = { ...route, coneStars: [["a1", "S", 0, 1], ["a2", "a1", 0, 2],
  ...Array.from({ length: 30 }, (_, i) => [`t${i}`, i % 3 ? "U" : "T", 1, 1]), ...Array.from({ length: 30 }, (_, i) => [`v${i}`, `t${i}`, 1, 2])] };

const between = (from, to, n = 50) => Array.from({ length: n - 1 }, (_, i) => from + (to - from) * (i + 1) / n);

test("within a step levels 1, 2 and 3 move at the same time, the whole step through", () => {
  const { lines } = schedule(busy);
  for (const h of between(1, 2)) {
    for (const level of [1, 2, 3]) {
      const before = lines.filter((l) => l.level === level && l.to !== "A").reduce((a, l) => a + travelled(l, h - 0.01), 0);
      const after = lines.filter((l) => l.level === level && l.to !== "A").reduce((a, l) => a + travelled(l, h), 0);
      assert.ok(after > before, `level ${level} at ${h}`);
    }
  }
});

test("a step's level-1 star is faintly lit from its start, grows steadily and is full exactly at its end", () => {
  const { stars } = schedule(busy);
  for (const [id, step] of [["A", 0], ["T", 1]]) {
    const star = stars.get(id), start = lightOf(star, step);
    assert.ok(start > 0.1 && start < 0.4, `${id} starts at ${start}`);
    let last = start;
    for (const h of between(step, step + 1)) {
      const light = lightOf(star, h);
      assert.ok(light >= last && light < 1, `${id} at ${h}`);
      last = light;
    }
    assert.equal(lightOf(star, step + 1), 1);
    assert.ok(last > 0.95);
  }
  assert.equal(lightOf(stars.get("T"), 0.5), 0);
});

test("a line grows out of a lit star within the step it belongs to; only level 3 may set out a little early", () => {
  const { lines, stars } = schedule(busy);
  assert.equal(lines.length, busy.edges.length + busy.coneStars.length);
  for (const l of lines) {
    const step = stars.get(l.to).stage;
    assert.ok(l.start >= step - (l.level === 3 ? 0.1 : 0) && l.end <= step + 1 + 1e-9 && l.start < l.end && l.end < l.done);
    assert.ok(l.start >= stars.get(l.from).on);
    assert.equal(travelled(l, l.start), 0);
    assert.equal(travelled(l, l.end), 1);
  }
});

test("a crowded step never lights more than a small part of its lines at once", () => {
  const crowd = { ...busy, coneStars: Array.from({ length: 1000 }, (_, i) => [`x${i}`, "T", 1, 1 + i % 4]) };
  const cone = schedule(crowd, [40, 40]).lines.filter((l) => l.level === 3);
  for (const h of between(1, 2)) assert.ok(cone.filter((l) => l.start < h && h < l.done).length < 220);
});

test("a step lasts as long as its text takes to read, within bounds, and its lines share it in order", () => {
  const lean = { code: "x".repeat(40), zh: "说明".repeat(10) };
  const line = { zh: "推理".repeat(20), lean };
  const { seconds, marks } = timing([
    { textZh: "短" }, { textZh: "旧数据".repeat(20) },
    { textZh: "标题", lines: [line, { zh: "推理".repeat(20), lean: null }], noteZh: "走法" }, { textZh: "标题", lines: Array(40).fill(line) },
  ]);
  assert.ok(seconds[0] >= 5 && seconds[0] < seconds[1] && seconds[1] < seconds[2] && seconds[2] < seconds[3] && seconds[3] === 150);
  assert.deepEqual(marks.slice(0, 2), [[], []]);
  assert.equal(marks[2].length, 3);
  assert.equal(marks[2][0], 0);
  assert.ok(marks[2][0] < marks[2][1] && marks[2][1] < marks[2][2] && marks[2][2] < 1);
  assert.ok(marks[2][1] > marks[2][2] - marks[2][1]);  // the line with Lean beside it takes longer
});

test("the clock turns playing time into the playhead and back, also before and after the proof", () => {
  const clock = clockOf([8, 40, 12]);
  for (const h of [-1, -0.25, 0, 0.5, 1, 1.999, 2.5, 3, 4.2]) assert.ok(Math.abs(clock.steps(clock.seconds(h)) - h) < 1e-9, String(h));
  assert.equal(clock.seconds(1), 8);
  assert.equal(clock.seconds(1.5), 28);
  assert.equal(clock.seconds(3), 60);
});

test("the schedule is deterministic and the step index is clamped", () => {
  const plain = ({ time, stars, lines }) => ({ time: [...time], stars: [...stars], lines });
  assert.deepEqual(plain(schedule(busy)), plain(schedule(busy)));
  assert.equal(stepAt(-1, 2), 0);
  assert.equal(stepAt(1.4, 2), 1);
  assert.equal(stepAt(9, 2), 1);
  assert.equal(stepAt(6.999999999, 9), 7);  // put on step 7, read back a rounding error short
  assert.equal(stepAt(6.99, 9), 6);
});

test("steps are grouped under their part's name, once per run of equal names", () => {
  const named = (...names) => partsOf(names.map((partZh, order) => ({ order, partZh })))
    .map((part) => [part.name, part.steps.map((step) => step.order)]);
  assert.deepEqual(named("甲", "甲", "乙"), [["甲", [0, 1]], ["乙", [2]]]);
  assert.deepEqual(named("甲", "乙", "甲"), [["甲", [0]], ["乙", [1]], ["甲", [2]]]);
  assert.deepEqual(named("甲", null, "甲"), [["甲", [0]], [null, [1]], ["甲", [2]]]);
  assert.deepEqual(named(null, undefined, ""), [[null, [0, 1, 2]]]);
  assert.deepEqual(named(), []);
});

test("the configured proofs: two have parts, the others stay one plain list", () => {
  const { routes } = require("../data/mathematics/proof-routes/basic-proofs.json");
  const parts = new Map(routes.map((r) => [r.id, partsOf(r.steps.map((step) => ({ partZh: step.part_zh })))]));
  const shown = (id) => parts.get(id).map((part) => [part.name, part.steps.length]);
  assert.deepEqual(shown("dirichlet-primes"), [["筛出一列数", 2], ["追踪发散的来源", 4], ["只留下素数", 3]]);
  assert.deepEqual(shown("fermat-three"), [["从整数解出发", 2], ["拆开立方和", 3], ["比最小还小", 6]]);
  for (const [id, list] of parts) {
    if (id === "dirichlet-primes" || id === "fermat-three") continue;
    assert.deepEqual(list.map((part) => part.name), [null], id);
  }
});

// The chain with places, for the camera.
const placed = route;
const pos = new Map([["S", [0, 0, 0]], ["A", [4, 0, 0]], ["U", [4, 3, 0]], ["T", [4, 8, 0]]]);

test("the camera's course runs through the level-1 stars in lighting order, entered from behind the first", () => {
  const { time } = schedule(placed);
  const way = course(placed, pos, time);
  assert.deepEqual(way.slice(1).map((w) => w.p), [[4, 0, 0], [4, 8, 0]]);
  assert.ok(way[0].t < 0 && way[0].p[1] < 0);
  assert.deepEqual(along(way, time.get("T") + 5), [4, 8, 0]);
  assert.deepEqual(leg(way, time.get("T")), [0, 1, 0]);
});
