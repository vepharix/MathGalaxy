import json
import tempfile
import unittest
from pathlib import Path

from knowledge_galaxy.alignment.catalog_galaxy import (
    CORE_LOGIC, _directory, _directory_hierarchy, anchor_list, archive_modules, build_catalog_galaxy, chinese_name,
    load_names_zh, parse_thousand,
)
from knowledge_galaxy.graph_engine.nebula import NebulaConfiguration, build_nebula

OVERVIEW = """General algebra:
  Groups:
    group: 'Group'
    subgroup: 'Subgroup'
Topology:
  General topology:
    topological space: 'TopologicalSpace'
    continuous function: 'Continuous'
"""
UNDERGRAD = """Group Theory:
  Basics:
    group: 'Group'
"""
THOUSAND = """Q1:
  title: Lagrange's theorem
  decl: Subgroup.card_subgroup_dvd_card

Q2:
  title: Unformalised theorem
"""
ARCHIVE = """import Mathlib
namespace Showcase
section Helpers
theorem helper : True := trivial
end Helpers
namespace Inner
theorem deep : True := trivial
end Inner
/-- **Famous theorem** -/
theorem famous : True := trivial
end Showcase
theorem _root_.Other.famous : True := trivial
"""
SUPPLEMENT = {"schema_version": "knowledge-galaxy.proof-route-stars.2", "stars": [
    {"id": "route:card", "name": "Cardinality of a subgroup", "name_zh": "子群的阶", "kind": "theorem",
     "anchors": ["Subgroup.card"], "reason": "test"},
    {"id": "route:group", "name": "Group again", "anchors": ["Group"], "reason": "already a catalog star"},
]}


def _anchor_graph():
    fields = ["name", "module", "kind", "origin", "type_uses", "doc"]
    rows = [
        ["Group", "Mathlib.Algebra.Group.Defs", "structure", "listed", 900, "A group."],
        ["Subgroup", "Mathlib.Algebra.Group.Subgroup", "structure", "listed", 400, "A subgroup."],
        ["TopologicalSpace", "Mathlib.Topology.Defs", "structure", "listed", 800, "A topology."],
        ["Continuous", "Mathlib.Topology.Defs", "definition", "listed", 0, "Continuity."],
        ["Subgroup.card_subgroup_dvd_card", "Mathlib.GroupTheory.Coset", "theorem", "listed", 0, ""],
        ["TopologicalGroup", "Mathlib.Topology.Algebra.Group", "structure", "structure", 120, "A topological group."],
        ["Foo.Hom", "Mathlib.Foo", "structure", "structure", 50, "Bookkeeping."],
        ["Eq", "Init.Prelude", "inductive", "listed", 0, "Equality."],
    ]
    index = {row[0]: i for i, row in enumerate(rows)}
    edges = []
    for source, target, flag in [
        ("Group", "Subgroup", 1), ("Subgroup", "Subgroup.card_subgroup_dvd_card", 1),
        ("Group", "Subgroup.card_subgroup_dvd_card", 2), ("TopologicalSpace", "Continuous", 1),
        ("Group", "TopologicalGroup", 1), ("TopologicalSpace", "TopologicalGroup", 1),
        ("Subgroup", "TopologicalGroup", 2), ("Eq", "Subgroup", 1),
    ]:
        edges += [index[source], index[target], flag]
    return {"schema_version": "knowledge-galaxy.lean-anchor-graph.1", "anchor_fields": fields, "anchors": rows,
            "edges": edges, "missing": [], "truncated": [],
            "source_revisions": {"mathlib": "test", "lean-core": "test"}}


class CatalogGalaxyTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.docs = Path(self.tmp.name)
        (self.docs / "overview.yaml").write_text(OVERVIEW, encoding="utf-8")
        (self.docs / "undergrad.yaml").write_text(UNDERGRAD, encoding="utf-8")
        (self.docs / "1000.yaml").write_text(THOUSAND, encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def supplement(self, stars=SUPPLEMENT):
        path = self.docs / "stars.json"
        path.write_text(json.dumps(stars), encoding="utf-8")
        return path

    def test_thousand_and_anchor_list(self):
        self.assertEqual(parse_thousand(THOUSAND), [("Q1", "Lagrange's theorem", ["Subgroup.card_subgroup_dvd_card"])])
        names = anchor_list(self.docs, self.supplement())
        self.assertEqual([n for n in names if n not in CORE_LOGIC],
                         ["Continuous", "Group", "Subgroup", "Subgroup.card", "Subgroup.card_subgroup_dvd_card", "TopologicalSpace"])
        self.assertTrue(set(CORE_LOGIC) <= set(names))

    def test_archive_modules_declare_listed_theorems(self):
        docs = self.docs / "mathlib" / "docs"  # the Archive sits next to docs/ in a mathlib checkout
        archive = docs.parent / "Archive" / "Showcase"
        archive.mkdir(parents=True)
        (archive / "Famous.lean").write_text(ARCHIVE, encoding="utf-8")
        self.assertEqual(archive_modules(docs, ["Showcase.famous"]), ["Archive.Showcase.Famous"])
        self.assertEqual(archive_modules(docs, ["Showcase.Inner.deep", "Other.famous"]), ["Archive.Showcase.Famous"])
        self.assertEqual(archive_modules(docs, ["Showcase.Helpers.helper", "Group"]), [], "a section adds no namespace")
        self.assertEqual(archive_modules(self.docs, ["Showcase.famous"]), [], "no Archive next to these docs")
        self.assertEqual(_directory("Archive.Wiedijk100Theorems.AbelRuffini"), ("Archive",), "the Archive is one root")

    def test_archive_directory_reference_is_relative_to_repository_root(self):
        graph = _anchor_graph()
        graph["anchors"][4][1] = "Archive.Showcase.Famous"
        _, data = build_catalog_galaxy(self.docs, graph, supplement=self.supplement())
        self.assertIn({"node": "math:dir/Archive", "type": "catalog", "ref": "Archive"}, data["anchors"])

    def test_supplement_stars_enter_g4_only_where_no_catalog_star_exists(self):
        graph = _anchor_graph()
        graph["anchors"].append(["Subgroup.card", "Mathlib.Algebra.Group.Subgroup", "theorem", "listed", 0, ""])
        graph["edges"] += [1, len(graph["anchors"]) - 1, 1]
        _, dataset = build_catalog_galaxy(self.docs, graph, supplement=self.supplement())
        nodes = {n["id"]: n for n in dataset["nodes"]}
        card = nodes["math:decl/Subgroup.card"]
        self.assertEqual((card["names"]["en"], card["names"]["zh"], card["kind"], card["origin"]),
                         ("Cardinality of a subgroup", "子群的阶", "theorem", "proof-route-supplement"))
        self.assertIn({"node": "math:decl/Subgroup.card", "type": "curated_reason", "ref": "supplement:test"}, dataset["anchors"])
        self.assertEqual(nodes["math:decl/Group"]["origin"], "catalog-entry", "a catalog star keeps its anchor")
        self.assertIn({"kind": "D", "source": "math:decl/Subgroup", "target": "math:decl/Subgroup.card", "necessity": 0.9,
                       "layers": 1, "status": "candidate"}, dataset["relations"], "depth comes from D like any star")

    def test_famous_theorem_is_its_first_declaration(self):
        (self.docs / "1000.yaml").write_text(THOUSAND + """
Q3:
  title: Topological group theorem
  decls:
    - TopologicalGroup
    - Group
""", encoding="utf-8")
        _, dataset = build_catalog_galaxy(self.docs, _anchor_graph(), supplement=self.supplement({"schema_version": SUPPLEMENT["schema_version"], "stars": []}))
        nodes = {n["id"]: n for n in dataset["nodes"]}
        self.assertEqual((nodes["math:decl/TopologicalGroup"]["names"]["en"], nodes["math:decl/TopologicalGroup"]["origin"]),
                         ("Topological group theorem", "1000-theorems"), "a later catalog declaration does not absorb it")
        self.assertEqual(nodes["math:decl/Group"]["origin"], "catalog-entry")
        anchors = {a["ref"] for a in dataset["anchors"] if a["node"] == "math:decl/TopologicalGroup" and a["type"] == "lean_decl"}
        self.assertEqual(anchors, {"TopologicalGroup"})

    def test_chinese_names(self):
        phrases = {"Complex": "复分析", "Group": "群", "Lie Algebra": "李代数"}
        words = {"Is": "", "Add": "加法", "Comm": "交换", "Complex": "复形", "Short": "短"}
        self.assertEqual(chinese_name("Complex", phrases, words), "复分析", "whole names first")
        self.assertEqual(chinese_name("Short Complex", phrases, words), "短复形", "words may differ from phrases")
        self.assertEqual(chinese_name("Add Comm Group", phrases, words), "加法交换群")
        self.assertIsNone(chinese_name("Group Of Units", phrases, words), "unknown words keep the English name")
        words |= {"Nat": "自然数", "Trans": "传递", "Nat Trans": "自然变换", "Enriched": "充实", "Left": "左", "Kan": "Kan",
                  "Extension": "扩张"}
        self.assertEqual(chinese_name("Enriched Nat Trans", phrases, words), "充实自然变换", "multi-word entries match first")
        self.assertEqual(chinese_name("Is Left Kan Extension", phrases, words), "左 Kan 扩张", "space where Chinese meets Latin")

    def test_names_table_is_clean(self):
        phrases, words = load_names_zh()
        values = list(phrases.values()) + list(words.values())
        self.assertFalse([v for v in values if "$" in v or "该处" in v], "no TeX or literal 该处 in names")
        self.assertEqual(words["Nat Trans"], "自然变换")
        self.assertIn("非常数", phrases["math:decl/Complex.exists_root"])
        self.assertIn("依赖和", phrases["math:decl/FirstOrder.Language.Structure.Sigma"])
        self.assertEqual(phrases["math:decl/Matrix.IsAdjMatrix"], "邻接矩阵性质")

    def test_directory_tree(self):
        self.assertEqual(_directory("Mathlib.CategoryTheory.Limits.Shapes.Pullbacks"), ("CategoryTheory", "Limits", "Shapes"))
        self.assertEqual(_directory("Init.Prelude"), ("Init",))
        home = {f"a{i}": ("A", "B", "C") for i in range(6)}
        home.update({f"b{i}": ("A", "D") for i in range(2)})
        star_dir, parent = _directory_hierarchy(home)
        # A/D is too small and merges into A; A/B has one member (A/B/C) and is a pass-through.
        self.assertEqual(star_dir["b0"], ("A",))
        self.assertEqual(star_dir["a0"], ("A", "B", "C"))
        self.assertEqual(parent, {("A",): None, ("A", "B", "C"): ("A",)})

    def test_stars_h_d_r(self):
        graph, dataset = build_catalog_galaxy(self.docs, _anchor_graph())
        ids = {f.id for f in graph.fields}
        self.assertIn("math:decl/TopologicalGroup", ids)
        self.assertNotIn("math:decl/Foo.Hom", ids, "bookkeeping structures stay evidence")
        self.assertFalse(any(i.startswith(("math:area/", "math:topic/")) for i in ids), "catalog headings make no H")
        shares = graph.metadata["hierarchyShares"]
        self.assertEqual(shares["math:decl/Group"], {"math:dir/Algebra": 1.0})
        self.assertEqual(shares["math:decl/TopologicalGroup"], {"math:dir/Topology": 1.0})
        self.assertEqual(shares["math:decl/Subgroup.card_subgroup_dvd_card"], {"math:dir/GroupTheory": 1.0})
        d = {(e.foundation, e.dependent): e.value for e in graph.dependencies}
        self.assertEqual(d[("math:decl/Subgroup", "math:decl/Subgroup.card_subgroup_dvd_card")], 0.9)
        self.assertEqual(d[("math:decl/Group", "math:decl/Subgroup.card_subgroup_dvd_card")], 0.4, "proof-only use is background")
        self.assertEqual(d[("math:decl/Subgroup", "math:decl/TopologicalGroup")], 0.9, "definition bodies are necessary")
        self.assertTrue(all(r["status"] == "candidate" for r in dataset["relations"]))
        result = build_nebula(graph, NebulaConfiguration(optimization_steps=50))
        self.assertTrue(result["diagnostics"]["coordinateFinite"])

    def test_lean_core_logic_is_a_star_in_the_core_library(self):
        graph, dataset = build_catalog_galaxy(self.docs, _anchor_graph())
        nodes = {n["id"]: n for n in dataset["nodes"]}
        eq = nodes["math:decl/Eq"]
        self.assertEqual((eq["names"]["zh"], eq["origin"], eq["kind"]), ("等式", "lean-core", "inductive"))
        self.assertEqual(graph.metadata["hierarchyShares"]["math:decl/Eq"], {"math:dir/Init": 1.0})
        d = {(e.foundation, e.dependent): e.value for e in graph.dependencies}
        self.assertEqual(d[("math:decl/Eq", "math:decl/Subgroup")], 0.9)
        self.assertNotIn("math:decl/And", nodes, "a listed core name enters only when Lean found it")

    def test_named_theorems_merge_variants(self):
        graph = _anchor_graph()
        graph["anchor_fields"] = graph["anchor_fields"] + ["result_name"]
        graph["anchors"] = [row + [""] for row in graph["anchors"]] + [
            ["exists_mean_value", "Mathlib.Analysis.Calculus.MeanValue", "theorem", "theorem", 0, "", "**The mean value theorem**"],
            ["exists_mean_value'", "Mathlib.Analysis.Calculus.MeanValue", "theorem", "theorem", 0, "", "Mean value theorem:"],
            ["Subgroup.card_dvd'", "Mathlib.GroupTheory.Coset", "theorem", "theorem", 0, "", "Lagrange's theorem"],
            ["Subgroup.card_subgroup_dvd_card'", "Mathlib.GroupTheory.Coset", "theorem", "theorem", 0, "", "lagrange's theorem"],
        ]
        _, dataset = build_catalog_galaxy(self.docs, graph)
        nodes = {n["id"]: n for n in dataset["nodes"]}
        mvt = nodes["math:decl/exists_mean_value"]
        self.assertEqual((mvt["names"]["en"], mvt["kind"], mvt["origin"]), ("Mean value theorem", "theorem", "named-theorem"))
        anchors = {a["ref"] for a in dataset["anchors"] if a["node"] == "math:decl/exists_mean_value" and a["type"] == "lean_decl"}
        self.assertEqual(anchors, {"exists_mean_value", "exists_mean_value'"}, "variants of one result form one star")
        self.assertFalse(any(i.startswith("math:decl/Subgroup.card_") and n["origin"] == "named-theorem" for i, n in nodes.items()),
                         "a result that is already a famous theorem gets no second star")


if __name__ == "__main__":
    unittest.main()
