import math
import unittest
from dataclasses import replace

from knowledge_galaxy.domain.models import (
    DependencyEdge,
    HierarchyEdge,
    KnowledgeGraphInput,
    Relatedness,
    ResearchField,
)
from knowledge_galaxy.cli import _viewer_payload
from knowledge_galaxy.graph_engine.nebula import NebulaConfiguration, build_nebula

FAST = NebulaConfiguration(optimization_steps=150)


def _graph(extra_d=(), extra_r=(), extra_fields=(), extra_h=()):
    ids = ["alg", "ana", "group", "ring", "field", "limit", "deriv", "orphan_leaf"] + list(extra_fields)
    fields = tuple(ResearchField(i, i, f"{i} description") for i in ids)
    h = [("alg", "group"), ("alg", "ring"), ("alg", "field"), ("ana", "limit"), ("ana", "deriv"), ("ana", "orphan_leaf")]
    h += list(extra_h)
    d = [("group", "ring", 0.9), ("ring", "field", 0.9), ("group", "field", 0.9), ("limit", "deriv", 0.95),
         ("field", "deriv", 0.4)] + list(extra_d)
    r = [("field", "limit", 0.6), ("group", "deriv", 0.5), ("alg", "group", 0.9), ("ring", "field", 0.8)] + list(extra_r)
    return KnowledgeGraphInput(
        fields=fields,
        hierarchy=tuple(HierarchyEdge(a, b, 0.9, "test") for a, b in h),
        dependencies=tuple(DependencyEdge(a, b, v, "test") for a, b, v in d),
        relatedness=tuple(Relatedness(a, b, v, "test") for a, b, v in r),
    )


def _by_id(result):
    return {n["id"]: n for n in result["nodes"]}


class NebulaLayoutTest(unittest.TestCase):
    def test_depth_sources_and_absolute_radius(self):
        result = build_nebula(_graph(), FAST)
        nodes = _by_id(result)
        # field asks for the mean of group + 1 and ring + 1 = 1.5; the deepest chain is 2, so all scale by 4/3.
        self.assertEqual(nodes["group"]["depth"], 0.0)
        self.assertAlmostEqual(nodes["ring"]["depth"], 4 / 3)
        self.assertAlmostEqual(nodes["field"]["depth"], 2.0)
        self.assertEqual(nodes["alg"]["depthSource"], "members")
        self.assertAlmostEqual(nodes["alg"]["depth"], 4 / 3, msg="median of group, ring and field")
        self.assertEqual(nodes["orphan_leaf"]["depthSource"], "unknown")
        self.assertEqual(nodes["orphan_leaf"]["depth"], nodes["ana"]["depth"] + 0.5)
        for node in result["nodes"]:
            low, high = node["radialBand"]
            self.assertTrue(low - 1e-9 <= node["radius"] <= high + 1e-9, "radius stays in its depth band")
            c = node["coordinate"]
            self.assertAlmostEqual(math.sqrt(c["x"] ** 2 + c["y"] ** 2 + c["z"] ** 2), node["radius"], places=9)

    def test_field_star_sits_at_median_of_its_members(self):
        # Members c1..c7 sit at depths 1..7 along a chain; the field starts where most of them begin.
        chain = [f"c{i}" for i in range(8)]
        graph = KnowledgeGraphInput(
            fields=tuple(ResearchField(i, i, "") for i in ["field", "basic", *chain]),
            hierarchy=tuple(HierarchyEdge("field", c, 0.9, "test") for c in ["basic", *chain[1:]]),
            dependencies=tuple(DependencyEdge(a, b, 0.9, "test") for a, b in zip(chain, chain[1:])),
            relatedness=(),
        )
        nodes = _by_id(build_nebula(graph, FAST))
        self.assertEqual(nodes["field"]["depthSource"], "members")
        # "basic" has no strong D, so it is not measured; depths 1..7 have median 4.
        self.assertEqual(nodes["field"]["depth"], 4.0)

    def test_late_placement_moves_dead_ends_out_and_keeps_foundations_in(self):
        chain = [f"c{i}" for i in range(7)]
        graph = KnowledgeGraphInput(
            fields=tuple(ResearchField(i, i, "") for i in ["field", "dead", *chain]),
            hierarchy=tuple(HierarchyEdge("field", c, 0.9, "test") for c in ["dead", *chain]),
            dependencies=tuple(DependencyEdge(a, b, 0.9, "test") for a, b in [*zip(chain, chain[1:]), ("c0", "dead")]),
            relatedness=(),
        )
        result = build_nebula(graph, FAST)
        nodes = _by_id(result)
        # Earliest depths: c0..c6 = 0..6 and dead = 1; the field median is 2.
        self.assertEqual(nodes["field"]["depth"], 2.0)
        self.assertEqual(nodes["dead"]["depth"], 2.0, "nothing builds on it, so it drifts out to its field")
        self.assertEqual(nodes["c0"]["depth"], 0.0, "much is built on it, so it stays central")
        self.assertEqual(result["diagnostics"]["strongDependencyRadiusViolations"], 0)

    def test_weak_dependency_does_not_layer(self):
        nodes = _by_id(build_nebula(_graph(), FAST))
        # field -> deriv is 0.4 (background), so deriv only follows limit: one step, scaled by 4/3.
        self.assertAlmostEqual(nodes["deriv"]["depth"], 4 / 3)

    def test_mean_of_prerequisites_and_layer_steps(self):
        def depths(d):
            graph = KnowledgeGraphInput(
                fields=tuple(ResearchField(i, i, "") for i in "abcde"), hierarchy=(),
                dependencies=tuple(DependencyEdge(x, y, 0.9, "test", step) for x, y, step in d), relatedness=())
            return {k: v["depth"] for k, v in _by_id(build_nebula(graph, FAST)).items()}
        # e needs a (depth 0) and d (depth 3): their mean asks for 2.5, but e must stay half a step outside d,
        # so 3.5 instead of the longest chain 4; everything is then scaled so the deepest star sits at 4.
        q = depths([("a", "b", 1), ("b", "c", 1), ("c", "d", 1), ("a", "e", 1), ("d", "e", 1)])
        self.assertAlmostEqual(q["e"], 4.0)
        self.assertAlmostEqual(q["d"], 3 * 4 / 3.5)
        # Prerequisites at 0, 1 and 2: d sits at 2.5, not 3; e, built on c alone, keeps the deepest place 3.
        q = depths([("a", "b", 1), ("b", "c", 1), ("a", "d", 1), ("b", "d", 1), ("c", "d", 1), ("c", "e", 1)])
        self.assertAlmostEqual(q["d"], 2.5)
        self.assertAlmostEqual(q["e"], 3.0)
        # A prerequisite met only through three reference layers adds a third of a step.
        q = depths([("a", "b", 1), ("a", "c", 1 / 3)])
        self.assertAlmostEqual(q["c"] / q["b"], 1 / 3)

    def test_relatedness_excludes_hierarchy_and_strong_dependency(self):
        records = {(r["left"], r["right"]): r for r in build_nebula(_graph(), FAST)["R"]}
        self.assertEqual(records[("alg", "group")]["excluded"], "hierarchy")
        self.assertEqual(records[("field", "ring")]["excluded"], "strong_dependency")
        self.assertTrue(records[("field", "limit")]["layout"])

    def test_changing_r_keeps_depths_and_d_inside_a_nebula_keeps_other_directions(self):
        base = _by_id(build_nebula(_graph(), FAST))
        more_r = _by_id(build_nebula(_graph(extra_r=[("ring", "deriv", 0.95)]), FAST))
        for node_id, node in base.items():
            self.assertEqual((node["depth"], node["radialBand"]), (more_r[node_id]["depth"], more_r[node_id]["radialBand"]))
        # D between two stars of the analysis nebula only touches the affinity of those two siblings.
        more_d = _by_id(build_nebula(_graph(extra_d=[("limit", "orphan_leaf", 0.9)]), FAST))
        for node_id in ["alg", "ana", "group", "ring", "field"]:
            self.assertEqual(base[node_id]["direction"], more_d[node_id]["direction"])

    def test_linked_nebulae_face_each_other(self):
        # Six root nebulae of two stars each; strong D runs only between roots 0-1 and 2-3.
        roots = [f"p{i}" for i in range(6)]
        kids = {p: [f"{p}a", f"{p}b"] for p in roots}
        d = [(f"p{i}a", f"p{j}{s}", 0.9) for i, j in [(0, 1), (2, 3)] for s in "ab"]
        d += [(f"p{i}b", f"p{j}{s}", 0.9) for i, j in [(0, 1), (2, 3)] for s in "ab"]
        d += [("p4a", "p4b", 0.9), ("p5a", "p5b", 0.9), ("p0a", "p4a", 0.9), ("p2a", "p5a", 0.9)]
        graph = KnowledgeGraphInput(
            fields=tuple(ResearchField(i, i, "") for p in roots for i in [p, *kids[p]]),
            hierarchy=tuple(HierarchyEdge(p, k, 0.9, "test") for p in roots for k in kids[p]),
            dependencies=tuple(DependencyEdge(a, b, v, "test") for a, b, v in d),
            relatedness=(),
        )
        nodes = _by_id(build_nebula(graph, FAST))

        def angle(a, b):
            u, v = nodes[a]["direction"], nodes[b]["direction"]
            return math.acos(max(-1.0, min(1.0, sum(u[k] * v[k] for k in "xyz"))))

        self.assertLess(angle("p0", "p1"), angle("p0", "p2"))
        self.assertLess(angle("p2", "p3"), angle("p2", "p1"))

    def test_deterministic_and_finite(self):
        first = build_nebula(_graph(), FAST)
        second = build_nebula(_graph(), FAST)
        self.assertEqual(first, second)
        self.assertTrue(first["diagnostics"]["coordinateFinite"])

    def test_sectors_nest_without_large_overlap(self):
        diagnostics = build_nebula(_graph(), NebulaConfiguration())["diagnostics"]
        self.assertLess(diagnostics["maxContainmentExcess"], 0.1)
        self.assertLess(diagnostics["maxOverlapRatio"], 0.15)

    def test_new_branch_does_not_change_existing_depths(self):
        base = _by_id(build_nebula(_graph(), FAST))
        grown = _by_id(build_nebula(_graph(
            extra_fields=["topo", "space"], extra_h=[("topo", "space")],
            extra_d=[("space", "limit", 0.3)],
        ), FAST))
        for node_id, node in base.items():
            self.assertEqual(node["depth"], grown[node_id]["depth"])
        self.assertIn("space", grown)

    def test_unrelated_stars_keep_minimum_separation(self):
        # Two leaves of one field with no R between them, forced onto one direction and depth.
        graph = KnowledgeGraphInput(
            fields=tuple(ResearchField(i, i, "") for i in ["f", "u", "v", "w"]),
            hierarchy=tuple(HierarchyEdge("f", c, 0.9, "test") for c in "uvw"),
            dependencies=(), relatedness=(Relatedness("u", "w", 0.9, "test"),))
        config = replace(FAST, minimum_separation=0.5)
        nodes = _by_id(build_nebula(graph, config))
        point = lambda n: [nodes[n]["coordinate"][k] for k in "xyz"]
        self.assertGreaterEqual(math.dist(point("u"), point("v")), 0.5 - 1e-6)
        for node in nodes.values():
            low, high = node["radialBand"]
            self.assertTrue(low - 1e-9 <= node["radius"] <= high + 1e-9)

    def test_strong_dependency_stays_outward(self):
        result = build_nebula(_graph(), NebulaConfiguration())
        self.assertEqual(result["diagnostics"]["strongDependencyRadiusViolations"], 0)

    def test_strong_cycle_is_reported_not_removed(self):
        result = build_nebula(_graph(extra_d=[("field", "group", 0.8)]), FAST)
        self.assertEqual(result["diagnostics"]["strongDependencyCycles"], [["field", "group", "ring"]])
        nodes = _by_id(result)
        self.assertEqual(nodes["group"]["depth"], nodes["field"]["depth"])
        self.assertEqual(sum(1 for d in result["D"] if d["strong"]), 5)

    def test_transitive_reduction_hides_shortcut_only_for_display(self):
        d = {(e["foundation"], e["dependent"]): e for e in build_nebula(_graph(), FAST)["D"]}
        self.assertFalse(d[("group", "field")]["displayed"])
        self.assertTrue(d[("group", "field")]["strong"])
        self.assertTrue(d[("ring", "field")]["displayed"])

    def test_shares_above_one_are_projected_and_primary_is_stable(self):
        graph = _graph(extra_h=[("ana", "field")])
        result = build_nebula(graph, FAST)
        field = _by_id(result)["field"]
        self.assertEqual(field["primaryParent"], "alg")
        self.assertEqual({p["id"]: p["share"] for p in field["parents"]}, {"alg": 0.5, "ana": 0.5})
        self.assertIn("field", result["metadata"]["hierarchyShareProjection"]["nodes"])

    def test_invalid_configuration_is_rejected(self):
        with self.assertRaises(ValueError):
            build_nebula(_graph(), replace(FAST, radius_base=0.4))

    def test_viewer_payload_packs_relations_and_drops_only_repeats(self):
        def star(node_id, parent, x):
            return {"id": node_id, "parents": [{"id": parent, "share": 1.0}] if parent else [], "primaryParent": parent,
                    "mass": 1.123456789, "radius": 2.123456789, "coordinate": {"x": x, "y": 0.0, "z": -1.0}}
        d = lambda a, b, value, strong, displayed: {"foundation": a, "dependent": b, "value": value, "strong": strong, "displayed": displayed}
        result = {"metadata": {"dataset": "t", "nodeKinds": {"a": "x"}}, "H": [], "nodes": [star("b", "a", 1.23456789), star("c", "a", 0.5), star("a", None, 0.0)],
                  "D": [d("b", "c", 0.9, True, True), d("a", "c", 0.3, False, False), d("a", "b", 0.4, True, False)],
                  "R": [{"left": "b", "right": "c", "value": 0.409, "excluded": None, "layout": True}]}
        payload = _viewer_payload(result)
        # The same packed form is read back in test_star_map_data.cjs.
        self.assertEqual(payload["links"], {"order": [2, 0, 1],
            "D": {"counts": [2, 1, 0], "gaps": [1, 1, 2], "codes": [161, 120, 363]},
            "R": {"counts": [0, 1, 0], "gaps": [2], "codes": [1638]}})
        self.assertEqual(payload["metadata"], {"dataset": "t"})
        self.assertFalse({"H", "D", "R"} & payload.keys())
        node = payload["nodes"][0]
        self.assertEqual((node["coordinate"]["x"], node["radius"], node["mass"]), (1.2346, 2.123457, 1.123456789))
        self.assertEqual(result["nodes"][0]["coordinate"]["x"], 1.23456789)  # the snapshot is not touched


if __name__ == "__main__":
    unittest.main()


class HierarchyShareTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from pathlib import Path

        from knowledge_galaxy.alignment import load_math_dataset

        cls.dataset = load_math_dataset(Path("data/mathematics"))

    def _with(self, change):
        from knowledge_galaxy.alignment.validation import validate_math_dataset

        assertions = tuple(change(a) for a in self.dataset.assertions)
        validate_math_dataset(replace(self.dataset, assertions=assertions))

    def test_curated_shares_reach_the_layout(self):
        from knowledge_galaxy.alignment import to_graph_input

        graph = to_graph_input(self.dataset)
        shares = graph.metadata["hierarchyShares"]
        self.assertEqual(len(shares), 12)
        self.assertEqual(shares["continuity"], {"topology": 0.6, "analysis": 0.4})
        nodes = _by_id(build_nebula(graph, FAST))
        self.assertEqual(nodes["continuity"]["primaryParent"], "topology")
        self.assertEqual(nodes["natural_numbers"]["primaryParent"], "mathematical_foundations")
        self.assertEqual(nodes["variance"]["primaryParent"], "probability")
        # 1.0 values are untouched.
        self.assertTrue(all(edge.value == 0.9 for edge in graph.hierarchy))

    def test_share_rules_are_validated(self):
        with self.assertRaisesRegex(ValueError, "only H has a share"):
            self._with(lambda a: replace(a, share=0.5) if a.kind == "R" else a)
        with self.assertRaisesRegex(ValueError, "every curated parent or none"):
            self._with(lambda a: replace(a, share=None) if (a.kind, a.source, a.target) == ("H", "analysis", "continuity") else a)
        with self.assertRaisesRegex(ValueError, "sum above 1"):
            self._with(lambda a: replace(a, share=0.7) if (a.kind, a.target) == ("H", "continuity") else a)
        with self.assertRaisesRegex(ValueError, r"\[0.2, 1\]"):
            self._with(lambda a: replace(a, share=0.1) if (a.kind, a.source, a.target) == ("H", "analysis", "continuity") else a)
