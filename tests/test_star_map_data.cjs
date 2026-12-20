const assert = require("node:assert/strict");
const test = require("node:test");
const { readRelations, grouped, starLink, descriptionZh, labelBox } = require("../apps/star-map/app.js");

// Nodes are not in id order: b, c, a. The expected packed form is the one test_nebula_layout.py pins for cli.py.
const parents = [{ id: "a", share: 1 }];
const nodes = [{ id: "b", parents, primaryParent: "a" }, { id: "c", parents, primaryParent: "a" }, { id: "a", parents: [], primaryParent: null }];
const packed = { nodes, links: { order: [2, 0, 1],
  D: { counts: [2, 1, 0], gaps: [1, 1, 2], codes: [161, 120, 363] },
  R: { counts: [0, 1, 0], gaps: [2], codes: [1638] } } };
const saved = { nodes, Dflat: [2, 0, 40, 1, 2, 1, 30, 0, 0, 1, 90, 3], Rflat: [0, 1, 409, 2],
  H: [{ broader: "a", narrower: "b", share: 1, primary: true }, { broader: "a", narrower: "c", share: 1, primary: true }] };

test("packed relations and those of saved versions read the same", () => {
  assert.deepEqual(readRelations(packed), readRelations(saved));
  const { D, R } = readRelations(packed);
  assert.deepEqual([[...D.from], [...D.to], [...D.value], [...D.flags]], [[2, 2, 0], [0, 1, 1], [40, 30, 90], [1, 0, 3]]);
  assert.deepEqual([R.from[0], R.to[0], R.value[0], R.flags[0]], [0, 1, 409, 2]);
});

test("the relations of a star keep the order of the data, at either end", () => {
  const of = grouped(4, [0, 2, 0, 1], [1, 0, 3, 2]);
  assert.deepEqual([0, 1, 2, 3].map((i) => [...of(i)]), [[0, 1, 2], [0, 3], [1, 3], [2]]);
  assert.deepEqual([...grouped(4, [0, 2, 0, 1])(3)], []);
});

test("a star link preserves the dataset and exact id without replaying the proof", () => {
  const id = "math:decl/α + & ?#%";
  const link = starLink("https://example.org/map/?dev&proof=a&star=b&data=g4-v15#old", id);
  const url = new URL(link.href);
  assert.equal(link.local, false);
  assert.equal(url.pathname, "/map/");
  assert.equal(url.hash, "");
  assert.deepEqual([...url.searchParams], [["data", "g4-v15"], ["star", id]]);
  for (const href of ["file:///D:/My%20Map/index.html", "http://localhost:8765/", "http://127.0.0.1/", "http://[::1]/"]) {
    assert.deepEqual(starLink(href, "a"), { href: href + "?star=a", local: true });
  }
});

test("only the Chinese interface gets a non-empty translation for this star", () => {
  const data = { descriptionsZh: { a: "甲", b: " 乙 ", c: " ", d: 123 } };
  assert.equal(descriptionZh("zh", "a", data), "甲");
  assert.equal(descriptionZh("zh", "b", data), "乙");
  for (const id of ["c", "d", "unknown", "constructor"]) assert.equal(descriptionZh("zh", id, data), "");
  assert.equal(descriptionZh("en", "a", data), "");
  assert.equal(descriptionZh("zh", "a", {}), "");
  assert.equal(descriptionZh("zh", "a"), "");
});

test("phone labels flip at the edge, wide labels fit above, desktop anchors stay put", () => {
  const box = (x, width, inset = 5) => labelBox({ x, y: 150 }, 10, width, 18, 320, inset);
  assert.deepEqual(box(50, 60), { x: 60, y: 150, w: 60, h: 18 });
  assert.deepEqual(box(280, 60), { x: 210, y: 150, w: 60, h: 18 });
  assert.deepEqual(box(160, 340), { x: 5, y: 122, w: 310, h: 18 });
  assert.deepEqual(box(280, 60, 0), { x: 290, y: 150, w: 60, h: 18 });
});
