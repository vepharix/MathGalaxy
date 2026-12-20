from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from knowledge_galaxy.alignment import load_math_dataset
from knowledge_galaxy.alignment.proof_route import (
    PROOF_CONE_SCHEMA,
    _lean_blocks,
    RouteConfiguration,
    build_proof_routes,
    galaxy_from_payload,
    load_experiment,
    load_mathlib_catalog,
    load_star_notes,
    load_supplement,
    parse_catalog_yaml,
    proof_cone_from_payload,
    routes_to_viewer_script,
)
from knowledge_galaxy.cli import main


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data/mathematics"

# Route t: Nat -> Polynomial -> Gal -> T, Rolle -> T, Solv -> T; Polynomial -> T is implied via Gal.
# Route u: Nat -> U, Deriv -> U, Deriv -> Lemma -> U (Lemma is not a G4 star).
# Baseline b: Polynomial -> B, Nat -> B, U -> B.
DECLARATIONS = [
    ["T", "Mathlib.Algebra.T", "theorem"],
    ["U", "Mathlib.Analysis.U", "theorem"],
    ["B", "Mathlib.Data.B", "theorem"],
    ["Gal", "Mathlib.Algebra.Gal", "definition"],
    ["Rolle", "Mathlib.Analysis.Rolle", "theorem"],
    ["Polynomial", "Mathlib.Algebra.Poly", "definition"],
    ["Nat", "Init.Prelude", "inductive"],
    ["Solv", "Mathlib.GroupTheory.Solv", "definition"],
    ["Deriv", "Mathlib.Analysis.Deriv", "definition"],
    ["Lemma", "Mathlib.Analysis.Lemma", "theorem"],
]
EDGES = [
    3, 0, 3,   # Gal -> T
    4, 0, 2,   # Rolle -> T
    5, 0, 1,   # Polynomial -> T (implied by Polynomial -> Gal -> T)
    7, 0, 1,   # Solv -> T
    5, 3, 3,   # Polynomial -> Gal
    6, 5, 1,   # Nat -> Polynomial
    6, 4, 1,   # Nat -> Rolle
    6, 1, 1,   # Nat -> U
    8, 1, 2,   # Deriv -> U
    5, 2, 2,   # Polynomial -> B
    6, 2, 1,   # Nat -> B
    1, 2, 2,   # U -> B: B builds on U, so B is not a baseline for route u
    8, 9, 2,   # Deriv -> Lemma
    9, 1, 2,   # Lemma -> U
]


CATALOG = """# comment line
General algebra:
  Polynomials:
    polynomial ring: 'Polynomial'
    Galois group: 'Gal' # trailing comment
  Notation:
    stream: 'Stream'''
Analysis:
  Differentiability:
    Rolle's theorem:
      'Rolle'
    a webpage: 'https://example.org/page#anchor'
    to do: ~
"""


def node(node_id, en, zh, kind="definition", origin="definition"):
    return {"id": node_id, "names": {"en": en, "zh": zh}, "kind": kind, "origin": origin, "status": "candidate"}


class ProofRouteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dataset = load_math_dataset(DATA)
        cls.revisions = {source.id: source.revision for source in cls.dataset.sources}

    def cone_payload(self, **changes):
        payload = {
            "schema_version": PROOF_CONE_SCHEMA,
            "extractor": "test",
            "toolchain": self.dataset.sources[0].toolchain,
            "source_revisions": dict(self.revisions),
            "extraction_scope": "proof-route-test",
            "imported_modules": ["Mathlib.Algebra.T", "Mathlib.Analysis.U", "Mathlib.Data.B"],
            "targets": ["T", "U", "B"],
            "declarations": DECLARATIONS,
            "edges": EDGES,
        }
        payload.update(changes)
        return payload

    def test_source_scopes_and_boundaries(self):
        blocks = _lean_blocks("""module
section outer
namespace A
/- nested /- example -/ theorem bad : True := trivial -/
@[to_additive add_example]
private theorem example' : True := by
  trivial

structure Pair where
  first : Nat
  second : Nat
end A
end outer
public theorem done : True := trivial
""")
        self.assertEqual(set(blocks), {("A.example'", True), ("A.Pair", True),
                                      ("A.Pair.first", True), ("A.Pair.second", True), ("done", False)})
        self.assertEqual(blocks["A.Pair.first", True], [(10, "  first : Nat")])
        line, code = blocks["A.example'", True][0]
        self.assertEqual(line, 5)
        self.assertTrue(code.endswith("  trivial"))

    def test_lean_attributes_and_projection_scope(self):
        blocks = _lean_blocks("""module
@[expose] public section
namespace M
@[to_additive (attr := simp)
  addName]
lemma mulName : True := trivial
structure S where
  protected val : Nat
  /-- unrelated -/
  other : Nat
end M
end
""")
        self.assertNotIn(("M.addName", False), blocks)
        self.assertEqual(blocks["M.mulName", False][0][0], 4)
        self.assertEqual(blocks["M.S.val", False], [(8, "  protected val : Nat")])

    def test_lean_lines(self):
        cone = proof_cone_from_payload(self.cone_payload(), self.dataset)
        galaxy = galaxy_from_payload(self.galaxy_payload())
        experiment = self.experiment()
        step = experiment["routes"][1]["steps"][0]
        step["uses"] = ["Deriv"]
        lean = {"declaration": "Lemma", "code": "True := by trivial", "zh": "命题成立"}
        step.update(lines=[{"zh": "设定"}, {"zh": "理由", "lean": lean},
                           {"zh": "结论", "lean": lean}], note_zh="说明")
        with tempfile.TemporaryDirectory() as tmp:
            def build():
                return build_proof_routes(cone, experiment, galaxy, source_root=Path(tmp))

            with self.assertRaisesRegex(ValueError, "u step 1: Lemma"):
                build()
            path = Path(tmp) / "Mathlib/Analysis/Lemma.lean"
            path.parent.mkdir(parents=True)
            path.write_text("-- header\ntheorem Lemma : True := by\n  trivial\n"
                            "theorem other : True := trivial\n", encoding="utf-8")
            result = build()
            self.assertEqual(list(result["leanSources"]), ["Lemma"])
            source = result["leanSources"]["Lemma"]
            self.assertTrue(source["url"].endswith("/Mathlib/Analysis/Lemma.lean#L2"))
            self.assertNotIn("other", source["code"])
            out = result["routes"][1]["proofSteps"][0]
            self.assertEqual(out["noteZh"], "说明")
            self.assertIsNone(out["lines"][0]["lean"])
            self.assertIsNone(out["lines"][1]["lean"]["star"])
            lean["code"] = "True := trivial"
            with self.assertRaisesRegex(ValueError, "u step 1: Lemma.*excerpt"):
                build()
            path.write_text("theorem Lemma : True := by\n  -- " + "x" * 12500 +
                            "\n  trivial\n", encoding="utf-8")
            lean["code"] = "trivial"
            clipped = build()["leanSources"]["Lemma"]
            self.assertTrue(clipped["truncated"])
            self.assertNotIn("trivial", clipped["code"])
            lean["declaration"] = "Gal"
            with self.assertRaisesRegex(ValueError, "u step 1: Gal outside"):
                build()

    def galaxy_payload(self):
        directories = [
            node("math:dir/Algebra", "Algebra", "代数", "directory", "module-directory"),
            node("math:dir/Algebra/Field", "Field", "域", "directory", "module-directory"),
            node("math:dir/Analysis", "Analysis", "分析", "directory", "module-directory"),
            node("math:dir/Data", "Data", "数据", "directory", "module-directory"),
            node("math:dir/GroupTheory", "Group theory", "群论", "directory", "module-directory"),
            node("math:dir/Init", "Init", "核心", "directory", "module-directory"),
        ]
        stars = [
            node("math:decl/Gal", "Galois group", "伽罗瓦群"),
            node("math:decl/Rolle", "Rolle's theorem", "罗尔定理", "theorem", "named-theorem"),
            node("math:decl/Polynomial", "Polynomial", "多项式", "structure", "structure"),
            node("math:decl/Nat", "Natural numbers", "自然数", "inductive", "lean-core"),
            node("math:decl/U", "Theorem U", "定理 U", "theorem", "named-theorem"),
            node("math:decl/B", "Theorem B", "定理 B", "theorem", "named-theorem"),
            node("math:decl/Deriv", "Derivative", "导数"),
        ]
        homes = {
            "math:dir/Algebra/Field": "math:dir/Algebra", "math:decl/Gal": "math:dir/Algebra/Field",
            "math:decl/Rolle": "math:dir/Analysis", "math:decl/Polynomial": "math:dir/Algebra",
            "math:decl/Nat": "math:dir/Init", "math:decl/U": "math:dir/Analysis",
            "math:decl/B": "math:dir/Data", "math:decl/Deriv": "math:dir/Analysis",
        }
        relations = [{"kind": "H", "source": parent, "target": child, "share": 1.0, "status": "candidate"}
                     for child, parent in homes.items()]
        relations += [
            {"kind": "D", "source": "math:decl/Polynomial", "target": "math:decl/Gal", "necessity": 0.8, "layers": 1, "status": "candidate"},
            {"kind": "D", "source": "math:decl/Nat", "target": "math:decl/Polynomial", "necessity": 0.8, "layers": 1, "status": "candidate"},
        ]
        return {
            "schemaVersion": "knowledge-galaxy.g4-dataset.1",
            "generator": "test",
            "sourceRevisions": dict(self.revisions),
            "nodes": directories + stars,
            "anchors": [{"node": star["id"], "type": "lean_decl", "ref": star["id"].removeprefix("math:decl/")}
                        for star in stars] + [{"node": "math:decl/Gal", "type": "wikidata", "ref": "Q1"}],
            "relations": relations,
            "coverage": {},
        }

    def experiment(self):
        return {
            "schema_version": "knowledge-galaxy.proof-route-experiment.3",
            "id": "test",
            "extraction_scope": "proof-route-test",
            "review": {"status": "candidate", "reviewer": "test"},
            "routes": [
                {"id": "t", "declaration": "T", "module": "Mathlib.Algebra.T", "title": "Theorem T",
                 "title_zh": "定理 T", "reason": "test route with a target missing from G4",
                 "steps": [
                     {"part_zh": "一、准备", "text_zh": "自然数", "uses": ["Nat"]},
                     {"part_zh": "一、准备", "text_zh": "多项式", "uses": ["Polynomial"]},
                     {"text_zh": "伽罗瓦群与罗尔定理", "uses": ["Gal", "Rolle"]},
                     {"text_zh": "结论", "uses": ["T"]},
                 ]},
                {"id": "u", "declaration": "U", "module": "Mathlib.Analysis.U", "title": "Theorem U",
                 "reason": "test route with a target in G4",
                 "steps": [
                     {"text_zh": "关键引理", "uses": [{"declaration": "Lemma", "name": "Key lemma", "name_zh": "关键引理"}]},
                     {"text_zh": "结论", "uses": ["U"]},
                 ]},
            ],
            "baseline": [{"declaration": "B", "module": "Mathlib.Data.B"}],
        }

    def supplement(self):
        return {
            "schema_version": "knowledge-galaxy.proof-route-stars.2",
            "stars": [
                {"id": "route:solv", "name": "Solvable", "name_zh": "可解", "anchors": ["Solv"], "reason": "test"},
                {"id": "route:duplicate-gal", "name": "Gal again", "anchors": ["Gal"], "reason": "already in G4"},
            ],
        }

    def routes(self, experiment=None, **config):
        cone = proof_cone_from_payload(self.cone_payload(), self.dataset)
        config.setdefault("minimum_concept_specificity", 0.0)
        settings = RouteConfiguration(**config)
        built = build_proof_routes(cone, experiment or self.experiment(), galaxy_from_payload(self.galaxy_payload()),
                                   self.supplement(), config=settings)
        return built, {route["id"]: route for route in built["routes"]}

    def test_catalog_parser_handles_nesting_quotes_continuations_and_urls(self):
        by_name = {entry.name: entry for entry in parse_catalog_yaml(CATALOG, "overview.yaml")}
        self.assertEqual(by_name["polynomial ring"].topic_path, ("General algebra", "Polynomials"))
        self.assertEqual(by_name["Galois group"].declaration, "Gal")
        self.assertEqual(by_name["stream"].declaration, "Stream'")
        self.assertEqual(by_name["Rolle's theorem"].declaration, "Rolle")
        self.assertEqual(by_name["Rolle's theorem"].topic_path, ("Analysis", "Differentiability"))
        self.assertNotIn("a webpage", by_name)
        self.assertNotIn("to do", by_name)

    def test_real_mathlib_catalogs_parse_when_available(self):
        docs = ROOT / "formal/lean/.lake/packages/mathlib/docs"
        if not (docs / "overview.yaml").exists():
            self.skipTest("pinned mathlib checkout is not prepared")
        entries, hashes = load_mathlib_catalog(docs)
        self.assertEqual(set(hashes), {"overview.yaml", "undergrad.yaml"})
        self.assertGreater(len(entries), 600)

    def test_galaxy_stars_take_their_area_from_the_top_directory(self):
        galaxy = galaxy_from_payload(self.galaxy_payload())
        stars = {star.id: star for star in galaxy.stars}
        self.assertNotIn("math:dir/Algebra", stars)
        self.assertEqual(stars["math:decl/Gal"].area, "math:dir/Algebra")
        self.assertEqual(stars["math:decl/Gal"].anchors, ("Gal",))
        self.assertEqual(stars["math:decl/Nat"].area, "math:dir/Init")
        self.assertEqual(set(galaxy.areas), {"math:dir/Algebra", "math:dir/Analysis", "math:dir/Data",
                                             "math:dir/GroupTheory", "math:dir/Init"})
        self.assertIn(("math:decl/Polynomial", "math:decl/Gal"), galaxy.dependencies)

    def test_inputs_with_other_versions_or_scopes_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "toolchain"):
            proof_cone_from_payload(self.cone_payload(toolchain="leanprover/lean4:v0"), self.dataset)
        revisions = {key: "0" * 40 for key in self.revisions}
        with self.assertRaisesRegex(ValueError, "revisions"):
            proof_cone_from_payload(self.cone_payload(source_revisions=revisions), self.dataset)
        with self.assertRaisesRegex(ValueError, "flat triples"):
            proof_cone_from_payload(self.cone_payload(edges=EDGES[:-1]), self.dataset)
        cone = proof_cone_from_payload(self.cone_payload(), self.dataset)
        galaxy = self.galaxy_payload()
        galaxy["sourceRevisions"] = revisions
        with self.assertRaisesRegex(ValueError, "different source revisions"):
            build_proof_routes(cone, self.experiment(), galaxy_from_payload(galaxy))
        experiment = self.experiment()
        experiment["extraction_scope"] = "another-run"
        with self.assertRaisesRegex(ValueError, "scopes"):
            build_proof_routes(cone, experiment, galaxy_from_payload(self.galaxy_payload()))
        experiment = self.experiment()
        experiment["baseline"] = []
        with self.assertRaisesRegex(ValueError, "targets"):
            build_proof_routes(cone, experiment, galaxy_from_payload(self.galaxy_payload()))

    def test_experiment_validation(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "experiment.json"
            broken = self.experiment()
            broken["routes"][1]["id"] = "t"
            path.write_text(json.dumps(broken), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "distinct"):
                load_experiment(path)
            broken = self.experiment()
            del broken["routes"][0]["reason"]
            path.write_text(json.dumps(broken), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "reason"):
                load_experiment(path)
            broken = self.experiment()
            broken["routes"][0]["steps"] = []
            path.write_text(json.dumps(broken), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "proof steps"):
                load_experiment(path)
            broken = self.experiment()
            broken["routes"][0]["steps"][0]["part_zh"] = ""
            path.write_text(json.dumps(broken), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "part_zh"):
                load_experiment(path)
            broken = self.experiment()
            broken["review"] = {"status": "human_reviewed", "reviewer": "test"}
            path.write_text(json.dumps(broken), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "candidate review"):
                load_experiment(path)

    def test_level_one_follows_the_proof_steps_and_closes_with_the_conclusion(self):
        _, routes = self.routes()
        route = routes["t"]
        primary = [node for node in route["nodes"] if node["level"] == 1]
        self.assertEqual([node["declaration"] for node in primary], ["Nat", "Polynomial", "Rolle", "Gal", "T"])
        self.assertEqual([node["stage"] for node in primary], [0, 1, 2, 2, 3])
        self.assertEqual(primary[-1]["role"], "target")
        self.assertEqual([step["nodes"] for step in route["proofSteps"]][2], ["math:decl/Rolle", "math:decl/Gal"])
        orders = [node["order"] for node in route["nodes"]]
        self.assertEqual(orders, sorted(orders))
        self.assertTrue(all(step["status"] == "candidate" for step in route["proofSteps"]))
        self.assertEqual([step["partZh"] for step in route["proofSteps"]], ["一、准备", "一、准备", None, None],
                         "a step may name the part of the proof it belongs to")

    def test_depth_is_longest_reference_path(self):
        _, routes = self.routes()
        nodes = {node["declaration"]: node for node in routes["t"]["nodes"]}
        self.assertEqual(nodes["T"]["depth"], 3)
        self.assertEqual(nodes["Gal"]["depth"], 2)
        self.assertEqual(nodes["Polynomial"]["depth"], 1)
        self.assertEqual(routes["t"]["cone"]["maximumDepth"], 3)
        self.assertEqual(routes["u"]["cone"]["declarations"], 4)

    def test_level_two_stars_are_direct_uses_ranked_against_the_baseline(self):
        _, routes = self.routes()
        secondary = {node["declaration"]: node for node in routes["t"]["nodes"] if node["level"] == 2}
        self.assertEqual(set(secondary), {"Solv"})
        self.assertEqual(secondary["Solv"]["supports"], ["route:t"])
        self.assertEqual(secondary["Solv"]["layers"], 1)
        self.assertEqual(secondary["Solv"]["stage"], 3)
        self.assertEqual(routes["t"]["baseline"], ["U", "B"])
        self.assertEqual(routes["u"]["baseline"], ["T"])
        u_secondary = {node["declaration"] for node in routes["u"]["nodes"] if node["level"] == 2}
        self.assertEqual(u_secondary, {"Deriv", "Nat"})
        _, strict = self.routes(minimum_concept_specificity=1e9, maximum_result_baseline_presence=0.0)
        self.assertFalse([node for node in strict["u"]["nodes"] if node["declaration"] == "Nat"])

    def test_level_one_edges_are_transitive_reduction_and_level_two_edges_feed_their_star(self):
        _, routes = self.routes()
        route = routes["t"]
        ids = {node["declaration"]: node["id"] for node in route["nodes"]}
        main = {(edge["from"], edge["to"]) for edge in route["edges"] if edge["level"] == 1}
        self.assertIn((ids["Polynomial"], ids["Gal"]), main)
        self.assertIn((ids["Gal"], ids["T"]), main)
        self.assertIn((ids["Rolle"], ids["T"]), main)
        self.assertNotIn((ids["Polynomial"], ids["T"]), main)
        feed = {(edge["from"], edge["to"]) for edge in route["edges"] if edge["level"] == 2}
        self.assertEqual(feed, {(ids["Solv"], ids["T"])})

    def test_step_order_and_cone_membership_are_checked(self):
        experiment = self.experiment()
        experiment["routes"][0]["steps"][0]["uses"] = ["Gal"]
        experiment["routes"][0]["steps"][2]["uses"] = ["Nat", "Rolle"]
        with self.assertRaisesRegex(ValueError, "contradicts"):
            self.routes(experiment)
        experiment = self.experiment()
        experiment["routes"][1]["steps"][0]["uses"] = ["Gal"]
        with self.assertRaisesRegex(ValueError, "not in the proof cone"):
            self.routes(experiment)
        experiment = self.experiment()
        experiment["routes"][1]["steps"][0]["uses"] = ["Lemma"]
        with self.assertRaisesRegex(ValueError, "needs a name"):
            self.routes(experiment)

    def test_missing_targets_steps_and_supplement_stars_are_added_only_where_g4_has_none(self):
        _, routes = self.routes()
        nodes = {node["declaration"]: node for node in routes["t"]["nodes"]}
        self.assertEqual(nodes["T"]["id"], "route:t")
        self.assertEqual(nodes["T"]["origin"], "route-target")
        self.assertEqual(nodes["T"]["area"], "math:dir/Algebra")
        self.assertFalse(routes["t"]["target"]["inG4"])
        self.assertEqual(nodes["Solv"]["origin"], "curated-supplement")
        self.assertEqual(nodes["Solv"]["area"], "math:dir/GroupTheory")
        self.assertEqual(nodes["Gal"]["id"], "math:decl/Gal")
        self.assertTrue(routes["u"]["target"]["inG4"])
        self.assertEqual(routes["u"]["target"]["star"], "math:decl/U")
        lemma = next(node for node in routes["u"]["nodes"] if node["declaration"] == "Lemma")
        self.assertEqual((lemma["id"], lemma["origin"], lemma["inG4"], lemma["nameZh"]),
                         ("route:decl/Lemma", "route-step", False, "关键引理"))

    def test_step_sources_point_at_the_pinned_revision(self):
        _, routes = self.routes()
        source = routes["u"]["proofSteps"][0]["sources"][0]
        self.assertEqual(source["path"], "Mathlib/Analysis/Lemma.lean")
        self.assertIn(self.revisions["mathlib"], source["url"])
        core = routes["t"]["proofSteps"][0]["sources"][0]
        self.assertEqual((core["repository"], core["path"]), ("lean-core", "Init/Prelude.lean"))
        self.assertIn(self.revisions["lean-core"], core["url"])

    def test_dependency_signals_compare_level_one_edges_with_g4_candidates(self):
        _, routes = self.routes()
        signals = {(item["source"], item["target"]) for item in routes["t"]["dependencyCandidateSignals"]}
        self.assertIn(("math:decl/Nat", "math:decl/Rolle"), signals)
        self.assertNotIn(("math:decl/Polynomial", "math:decl/Gal"), signals)
        self.assertNotIn(("math:decl/Nat", "math:decl/Polynomial"), signals)
        self.assertFalse(any(target.startswith("route:") for _, target in signals))

    def test_reference_cycle_is_reported(self):
        cone = proof_cone_from_payload(self.cone_payload(edges=EDGES + [0, 3, 2]), self.dataset)
        with self.assertRaisesRegex(ValueError, "cycle"):
            build_proof_routes(cone, self.experiment(), galaxy_from_payload(self.galaxy_payload()))

    def test_cone_stars_hang_on_the_nearest_shown_star_in_its_step(self):
        built, routes = self.routes()
        self.assertEqual(built["coneStarFields"], ["id", "above", "stage", "hops"])
        self.assertEqual(routes["t"]["coneStars"], [])
        _, strict = self.routes(minimum_concept_specificity=1e9, maximum_result_baseline_presence=0.0)
        self.assertEqual(strict["u"]["coneStars"], [["math:decl/Deriv", "route:decl/Lemma", 0, 1],
                                                    ["math:decl/Nat", "math:decl/U", 1, 1]])

    def test_routes_are_annotations_with_no_layout_fields(self):
        built, _ = self.routes()
        self.assertFalse({"H", "D", "R", "positions", "coordinates"} & set(built))
        for route in built["routes"]:
            self.assertFalse({"H", "D", "R", "positions", "coordinates"} & set(route))
        self.assertEqual({area["id"] for area in built["areas"]},
                         {"math:dir/Algebra", "math:dir/Analysis", "math:dir/GroupTheory", "math:dir/Init"})
        self.assertTrue(any("not historical time" in caveat for caveat in built["interpretationBoundary"]))
        self.assertEqual(built["review"]["status"], "candidate")
        self.assertTrue(routes_to_viewer_script(built).startswith("window.KNOWLEDGE_GALAXY_PROOF_ROUTES = "))

    def test_repository_experiment_and_supplement_are_valid(self):
        experiment = load_experiment(DATA / "proof-routes/basic-proofs.json")
        self.assertGreaterEqual(len(experiment["routes"]), 10)
        self.assertTrue(all(route["reason"] and route.get("title_zh") for route in experiment["routes"]))
        self.assertTrue(all(step["text_zh"] for route in experiment["routes"] for step in route["steps"]))
        supplement = load_supplement(DATA / "proof-route-stars.json")
        self.assertTrue(all(star["reason"] for star in supplement["stars"]))
        # Steps name declarations only; a star's name lives in one place, the catalog or the supplement.
        self.assertTrue(all(isinstance(use, str) for route in experiment["routes"] for step in route["steps"] for use in step["uses"]))
        anchors = [a for star in supplement["stars"] for a in star["anchors"]]
        self.assertEqual(len(anchors), len(set(anchors)))
        names = [star["name_zh"] for star in supplement["stars"]]
        self.assertEqual(len(names), len(set(names)))

    def test_featured_routes_keep_their_selected_targets_and_scope(self):
        experiment = load_experiment(DATA / "proof-routes/basic-proofs.json")
        routes = {r["id"]: r for r in experiment["routes"]}
        self.assertEqual(len(routes["abel-ruffini"]["steps"]), 6)
        expected = {
            "dirichlet-primes": "Nat.infinite_setOfPred_prime_and_eq_mod",
            "fermat-three": "fermatLastTheoremThree",
        }
        for route_id, declaration in expected.items():
            route = routes[route_id]
            self.assertEqual(route["declaration"], declaration)
            self.assertIn(declaration, route["steps"][-1]["uses"])
            self.assertTrue(all(step["part_zh"] for step in route["steps"]))
        self.assertIn("三次方", routes["fermat-three"]["title_zh"])
        stars = load_supplement(DATA / "proof-route-stars.json")["stars"]
        anchors = [a for star in stars for a in star["anchors"]]
        self.assertEqual(anchors.count(expected["fermat-three"]), 1)
        self.assertNotIn(expected["dirichlet-primes"], anchors)

    def test_star_notes_reject_unknown_galaxy_ids(self):
        galaxy = galaxy_from_payload(self.galaxy_payload())
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "notes.json"
            path.write_text(json.dumps({"descriptionsZh": {"math:decl/Unknown": "说明"}}), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "math:decl/Unknown"):
                load_star_notes(path, galaxy)

    def test_cli_writes_routes_and_viewer_data(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            notes = {"math:decl/Nat": "自然数从 0 开始。"}
            files = {
                "notes.json": {"descriptionsZh": notes},
                "cone.json": self.cone_payload(), "experiment.json": self.experiment(),
                "galaxy.json": self.galaxy_payload(), "stars.json": self.supplement(),
            }
            for name, payload in files.items():
                (root / name).write_text(json.dumps(payload), encoding="utf-8")
            code = main([
                "build-proof-route", "--dataset", str(DATA),
                "--experiment", str(root / "experiment.json"), "--cone", str(root / "cone.json"),
                "--galaxy", str(root / "galaxy.json"), "--stars", str(root / "stars.json"),
                "--star-notes", str(root / "notes.json"),
                "--output", str(root / "routes.json"), "--viewer-data", str(root / "viewer/data.js"),
            ])
            self.assertEqual(code, 0)
            routes = json.loads((root / "routes.json").read_text(encoding="utf-8"))
            self.assertEqual(routes["schemaVersion"], "knowledge-galaxy.proof-routes.3")
            self.assertEqual([route["id"] for route in routes["routes"]], ["t", "u"])
            script = (root / "viewer/data.js").read_text(encoding="utf-8")
            viewer = json.loads(script.split(" = ", 1)[1].strip().removesuffix(";"))
            self.assertEqual(viewer["descriptionsZh"], notes)
            self.assertEqual(viewer, routes)


if __name__ == "__main__":
    unittest.main()
