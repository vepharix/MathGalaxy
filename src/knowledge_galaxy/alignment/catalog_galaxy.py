"""G4: catalog-driven candidate star map from mathlib (model paper section 39).

Stars come from the mathlib docs catalog entries, famous theorems in docs/1000.yaml (including those
proved in mathlib's Archive), the curated proof-route supplement (named concepts and results that a
proof route names and no catalog lists, each with a reason), documented concepts found by the Lean
anchor-graph extractor, and named theorems (a bold result name in the docstring, variants of one
result merged into one star). H is the mathlib module directory
tree (small and pass-through directories merged upward); D comes from anchor-to-anchor Lean references;
R from shared strong-D neighbours with the section-27 specificity correction. Everything is a candidate.
"""

from __future__ import annotations

import json
import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from itertools import combinations
from pathlib import Path
from typing import Any

from ..domain.models import DependencyEdge, HierarchyEdge, KnowledgeGraphInput, Relatedness, ResearchField
from .proof_route import load_mathlib_catalog, load_supplement

ANCHOR_GRAPH_SCHEMAS = {"knowledge-galaxy.lean-anchor-graph.1", "knowledge-galaxy.lean-anchor-graph.2"}
DATASET_SCHEMA = "knowledge-galaxy.g4-dataset.1"
GENERATOR = "g4-catalog"
STRONG, WEAK = 0.9, 0.4
NAMES_ZH = Path(__file__).resolve().parents[3] / "data" / "mathematics" / "g4-names-zh.tsv"
# Curated stars that proof routes name and no catalog lists; each entry states its reason.
SUPPLEMENT = Path(__file__).resolve().parents[3] / "data" / "mathematics" / "proof-route-stars.json"
MIN_NEBULA = 6  # a directory with fewer stars below it merges into its parent directory
# Lean core logic and basic type formers: the language every Mathlib statement is written in. The
# extractor only proposes Mathlib declarations, so these enter as a fixed list (agent-curated candidates,
# chosen as the connectives, quantifiers, axioms and type formers that Lean 4's own documentation
# introduces before any mathematics). English and Chinese names are given here.
CORE_LOGIC = {
    "True": ("True", "真"), "False": ("False", "假"), "Not": ("Not", "非"), "And": ("And", "且"),
    "Or": ("Or", "或"), "Iff": ("If and only if", "当且仅当"), "Exists": ("Exists", "存在"),
    "Eq": ("Equality", "等式"), "Ne": ("Not equal", "不等"), "propext": ("Propositional extensionality", "命题外延性"),
    "funext": ("Function extensionality", "函数外延性"), "Classical.choice": ("Axiom of choice", "选择公理"),
    "Classical.em": ("Law of excluded middle", "排中律"), "Decidable": ("Decidable proposition", "可判定命题"),
    "Nonempty": ("Nonempty type", "非空类型"), "Prod": ("Product type", "积类型"), "Sum": ("Sum type", "和类型"),
    "Sigma": ("Dependent pair type", "依赖对类型"), "Subtype": ("Subtype", "子类型"), "Option": ("Option", "可选值"),
    "Bool": ("Boolean", "布尔值"), "Unit": ("Unit type", "单元类型"), "Quot": ("Quotient type", "商类型"),
    "id": ("Identity function", "恒等函数"), "Function.comp": ("Function composition", "函数复合"),
    "Function.Injective": ("Injective", "单射"), "Function.Surjective": ("Surjective", "满射"),
    "Function.Bijective": ("Bijective", "双射"),
}


@dataclass
class Star:
    id: str
    name: str
    kind: str
    origin: str
    anchors: list[str] = field(default_factory=list)
    parents: list[str] = field(default_factory=list)
    description: str = ""
    refs: list[str] = field(default_factory=list)


def parse_thousand(text: str) -> list[tuple[str, str, list[str]]]:
    """(Wikidata id, title, declarations) for docs/1000.yaml entries that name declarations."""
    result = []
    for block in re.split(r"\n(?=Q\d+:)", text):
        qid = re.match(r"(Q\d+):", block)
        if not qid:
            continue
        title = re.search(r"^\s+title:\s*(.+)$", block, re.M)
        decls = re.findall(r"^\s+decl:\s*(\S+)", block, re.M)
        listed = re.search(r"^\s+decls:\s*\n((?:\s+-\s*\S+\n?)+)", block, re.M)
        if listed:
            decls += re.findall(r"-\s*(\S+)", listed.group(1))
        if decls:
            result.append((qid.group(1), title.group(1).strip().strip("'\"") if title else qid.group(1), decls))
    return result


def anchor_list(docs_dir: Path, supplement: Path = SUPPLEMENT) -> list[str]:
    catalog, _ = load_mathlib_catalog(docs_dir)
    names = {entry.declaration for entry in catalog} | set(CORE_LOGIC)
    for _, _, decls in parse_thousand((docs_dir / "1000.yaml").read_text(encoding="utf-8")):
        names.update(decls)
    for item in load_supplement(supplement)["stars"]:
        names.update(item["anchors"])
    return sorted(names)


DECLARATION = re.compile(r"^(?:@\[[^\]]*\]\s*)?(?:(?:private|protected|noncomputable|nonrec)\s+)*"
                         r"(?:theorem|lemma|def|abbrev|instance)\s+([^\s:({\[]+)")


def archive_modules(docs_dir: Path, names: list[str]) -> list[str]:
    """Modules of mathlib's Archive (next to docs/) that declare one of the names.

    1000.yaml names a few theorems proved in the Archive (Abel–Ruffini, the friendship theorem), which
    `import Mathlib` does not load; the anchor-graph extractor imports these modules as well. The scan
    reads `namespace`/`end` and declaration keywords only, which is how the Archive files are written.
    """
    wanted = set(names)
    found = set()
    root = docs_dir.parent / "Archive"
    for path in sorted(root.rglob("*.lean")) if root.is_dir() else []:
        scopes: list[list[str]] = []  # one entry per open namespace or section; a section adds no prefix
        for line in path.read_text(encoding="utf-8").splitlines():
            if m := re.match(r"^namespace\s+(\S+)", line):
                scopes.append(m.group(1).split("."))
            elif re.match(r"^section\b", line):
                scopes.append([])
            elif re.match(r"^end\b", line) and scopes:
                scopes.pop()
            elif m := DECLARATION.match(line):
                name = m.group(1)
                prefix = [part for scope in scopes for part in scope]
                full = name.removeprefix("_root_.") if name.startswith("_root_.") else ".".join(prefix + [name])
                if full in wanted:
                    found.add("Archive." + ".".join(path.relative_to(root).with_suffix("").parts))
    return sorted(found)


def _catalog_stars(docs_dir: Path, supplement: Path = SUPPLEMENT) -> dict[str, Star]:
    """Catalog entries, 1000.yaml theorems and the curated supplement; catalog headings are kept only as references."""
    stars: dict[str, Star] = {}
    catalog, _ = load_mathlib_catalog(docs_dir)
    for entry in catalog:
        sid = "math:decl/" + entry.declaration
        star = stars.setdefault(sid, Star(sid, entry.name, "entry", "catalog-entry", anchors=[entry.declaration]))
        star.refs.append(f"{entry.source_file}:{entry.line} {' > '.join(entry.topic_path)}")
    for qid, title, decls in parse_thousand((docs_dir / "1000.yaml").read_text(encoding="utf-8")):
        # Use the first declaration as the primary anchor. Later ones may be supporting concepts that the
        # catalog already lists (`UniqueFactorizationMonoid` for the fundamental theorem of arithmetic).
        existing = stars.get("math:decl/" + decls[0])
        if existing:  # a catalog entry that is also a famous theorem: it keeps its name, and counts as famous
            existing.refs.append("wikidata:" + qid)
            existing.kind, existing.origin = "theorem", "1000-theorems"
            continue
        sid = "math:decl/" + decls[0]
        stars[sid] = Star(sid, title, "theorem", "1000-theorems",
                          anchors=[d for d in decls if "math:decl/" + d not in stars], refs=["wikidata:" + qid])
    taken = {a for s in stars.values() for a in s.anchors}
    for item in load_supplement(supplement)["stars"]:
        if taken.intersection(item["anchors"]):
            continue
        sid = "math:decl/" + item["anchors"][0]
        stars[sid] = Star(sid, item["name"], item.get("kind", "definition"), "proof-route-supplement",
                          anchors=list(item["anchors"]), refs=["supplement:" + item["reason"]])
        taken.update(item["anchors"])
    return stars


REF_TYPES = {"wikidata": "wikidata", "supplement": "curated_reason"}  # other references are catalog lines
CODE_DIRS = {"Defs", "Basic", "Lemmas", "Instances", "Unbundled", "Notation"}  # file organisation, not subjects
LEAN_LIBRARIES = {"Init", "Std", "Batteries"}  # Lean core and its standard libraries form one root
# mathlib's Archive holds a few showcase proofs (Abel–Ruffini); its files are single proofs, so one root.
ARCHIVE = "Archive"


def _directory(module: str) -> tuple[str, ...]:
    """Mathlib.CategoryTheory.Limits.Shapes.Pullbacks -> (CategoryTheory, Limits, Shapes).

    Below the top level, code-organisation folders such as Defs or Basic merge into their parent.
    """
    parts = module.split(".")
    if parts[0] in LEAN_LIBRARIES:
        return ("Init",)
    if parts[0] == ARCHIVE:
        return (ARCHIVE,)
    if parts[0] == "Mathlib" and len(parts) > 1:
        parts = parts[1:]
    path = tuple(parts[:-1]) or tuple(parts[:1])
    return path[:1] + tuple(p for p in path[1:] if p not in CODE_DIRS)


def _directory_hierarchy(home: dict[str, tuple[str, ...]]) -> tuple[dict[str, tuple[str, ...]], dict[tuple[str, ...], tuple[str, ...] | None]]:
    """Star -> kept directory, kept directory -> kept parent directory (None for a root).

    A directory is kept when at least MIN_NEBULA stars lie below it; top-level directories are always
    kept. A kept directory with a single member (one star or one sub-directory) is a pass-through and is
    removed, so nebulae never form chains of one.
    """
    below: Counter = Counter(d[:i] for d in home.values() for i in range(1, len(d) + 1))
    kept = {d for d, count in below.items() if count >= MIN_NEBULA or len(d) == 1}

    def up(d: tuple[str, ...]) -> tuple[str, ...]:
        while d not in kept:
            d = d[:-1]
        return d

    while True:
        parent_of = {d: up(d[:-1]) if len(d) > 1 else None for d in kept}
        members = Counter(up(d) for d in home.values()) + Counter(p for p in parent_of.values() if p)
        single = {d for d in kept if len(d) > 1 and members[d] <= 1}
        if not single:
            break
        kept -= single
    return {s: up(d) for s, d in home.items()}, parent_of


def load_names_zh(path: Path = NAMES_ZH) -> tuple[dict[str, str], dict[str, str]]:
    """Agent-drafted Chinese names: exact phrases, and words for names built from Lean identifiers.

    Before `## words` every entry is a phrase. After it every entry is a word, and a word may span
    several English words (`Nat Trans`), so that a fixed term is not translated word by word.
    """
    phrases: dict[str, str] = {}
    words: dict[str, str] = {}
    table = phrases
    for line in path.read_text(encoding="utf-8").splitlines():
        if line == "## words":
            table = words
        elif line and not line.startswith("#"):
            english, _, chinese = line.partition("\t")
            table[english] = chinese
    return phrases, words


def _cjk(c: str) -> bool:
    return "一" <= c <= "鿿"


def chinese_name(name: str, phrases: dict[str, str], words: dict[str, str]) -> str | None:
    """Exact phrase first; otherwise the name is covered by words, longest match first, or stays English.

    A single word missing from the word table may still be a phrase. Parts are joined directly, with a
    space where Chinese meets a Latin letter or digit (`左 Kan 扩张`).
    """
    if name in phrases:
        return phrases[name]
    tokens = name.split()
    longest = max((len(w.split()) for w in words), default=1)
    parts: list[str] = []
    i = 0
    while i < len(tokens):
        for j in range(min(len(tokens), i + longest), i, -1):
            key = " ".join(tokens[i:j])
            part = words.get(key, phrases.get(key) if j == i + 1 else None)
            if part is not None:
                parts.append(part)
                i = j
                break
        else:
            return None
    text = ""
    for part in filter(None, parts):
        if text and _cjk(text[-1]) != _cjk(part[0]) and (text[-1].isalnum() and part[0].isalnum()):
            text += " "
        text += part
    return text or None


def load_anchor_graph(path: Path) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if payload.get("schema_version") not in ANCHOR_GRAPH_SCHEMAS:
        raise ValueError("unsupported anchor-graph schema")
    return payload


TECHNICAL_PARTS = {"Hom", "Iso", "Core", "Aux", "Data", "Elab", "Simps", "Mk", "Struct", "Equiv", "Triplet"}
# Lean implementation details: notation classes and single-operation mixins that split the algebraic
# hierarchy for the type checker. They are basic for Lean, but not knowledge points for a reader.
NOTATION = {"Zero", "One", "Neg", "Inv", "Add", "Mul", "Sub", "Div", "SMul", "VAdd", "NSMul", "ZSMul", "NPow", "ZPow",
            "Pow", "HSMul", "Sup", "Max", "Min", "Inf", "Top", "Bot", "Star", "Norm", "NNNorm", "ENorm", "Dist", "EDist",
            "Nontrivial", "Fact", "Membership", "SetLike", "Unique", "IsEmpty", "Inhabited", "MulOne", "AddZero",
            "MulZero", "MulZeroOne", "OneHom", "ZeroHom", "OfStdArgs"}
MIXIN = re.compile(
    r"(Class$|Like$|^Lawful|Covariant|Contravariant|(Left|Right)\w*(Reflect(LE|LT)|Mono)$"
    r"|^(Pos|Mul|Add|SMul|Neg)\w*(Mono|StrictMono|Reflect(LE|LT))$|^Is(Left|Right)?Cancel|Cancel(Add|Mul|VAdd|SMul)(Zero)?$"
    r"|AtLeastTwo|Apply(EqSelf)?$|Aux$|^Canonically|ZeroClass|OneClass|^(Has)?Distrib(Neg)?$|HolderTriple|^Is(Concrete)?(LE|LT)$)")


def _technical(name: str, origin: str = "structure") -> bool:
    """Bookkeeping structures and Lean implementation mixins are evidence, not stars.

    A lower-case type name is an instance or a helper; lower-case functions (`Real.exp`, `deriv`) are normal.
    """
    last = name.split(".")[-1]
    return (any(part in TECHNICAL_PARTS or part.endswith("Data") for part in name.split(".")[1:])
            or last in NOTATION or bool(MIXIN.search(last))
            or (last[:1].islower() and origin in {"structure", "inductive", "definition"})
            or (origin in DISCOVERED and origin != "structure" and bool(HELPER.search(last))))


HELPER = re.compile(r"('|Rel$|Rec$|Aux$|^to[A-Z]|^of[A-Z]|Mk$|^mk)")  # primed variants, recursors, coercions, constructors
DISCOVERED = {"structure", "inductive", "definition", "function"}  # candidate origins written by the Lean extractor


def _result_key(phrase: str) -> str:
    """One key for the variants of a named result: `The Rolle's Theorem:`, `Rolle's theorem` and
    `Rolle's theorem (calculus)` agree, and so do `Rank–nullity` and `Rank-nullity`."""
    key = re.sub(r"\(.*?\)", "", phrase.lower()).replace("–", "-").replace("—", "-")
    key = " ".join(key.split()).strip(" :.*")
    return key.removeprefix("the ")


def _result_title(phrase: str) -> str:
    title = " ".join(phrase.split()).strip(" :.*")
    title = title[4:] if title.lower().startswith("the ") else title
    return title[:1].upper() + title[1:]


def _humanize(name: str) -> str:
    last = name.split(".")[-1]
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", last)


def build_catalog_galaxy(docs_dir: Path, anchor_graph: dict[str, Any], top_k: int = 8,
                         supplement: Path = SUPPLEMENT) -> tuple[KnowledgeGraphInput, dict]:
    stars = _catalog_stars(docs_dir, supplement)
    rows = {row[0]: dict(zip(anchor_graph["anchor_fields"], row)) for row in anchor_graph["anchors"]}
    for name, row in rows.items():
        origin = row["origin"]
        if origin in DISCOVERED and "math:decl/" + name not in stars and not _technical(name, origin):
            stars["math:decl/" + name] = Star("math:decl/" + name, _humanize(name), origin, origin, anchors=[name])
    for name, (english, _) in CORE_LOGIC.items():
        if name in rows:
            stars["math:decl/" + name] = Star("math:decl/" + name, english, rows[name]["kind"], "lean-core", anchors=[name])
    # Named theorems: the declarations of one file sharing one bold result name become one star (generic
    # names such as "Triangle inequality" or "Chain rule" name different results in different files),
    # unless the result is already a star: one of them is anchored, or a catalog entry or 1000.yaml
    # theorem has the same name.
    results: dict[tuple[str, str], list[str]] = defaultdict(list)
    for name, row in rows.items():
        if row["origin"] == "theorem" and row.get("result_name"):
            results[(_result_key(row["result_name"]), row["module"])].append(name)
    taken = {a for s in stars.values() for a in s.anchors}
    famous = {_result_key(s.name) for s in stars.values() if s.origin in {"1000-theorems", "catalog-entry"}}
    for (key, _), decls in results.items():
        if key in famous or taken.intersection(decls):
            continue
        decls.sort(key=lambda d: (len(d), d))
        sid = "math:decl/" + decls[0]
        stars[sid] = Star(sid, _result_title(rows[decls[0]]["result_name"]), "theorem", "named-theorem", anchors=decls)
    star_of = {a: s.id for s in stars.values() for a in s.anchors if a in rows}
    for star in stars.values():
        doc = next((rows[a]["doc"] for a in star.anchors if a in rows and rows[a]["doc"]), "")
        star.description = doc.split("\n\n")[0].replace("\n", " ").replace("**", "")[:400]  # bold marks result names
        if star.anchors and not any(a in rows for a in star.anchors):
            star.kind = "missing"
    stars = {sid: s for sid, s in stars.items() if s.kind != "missing"}

    # D: anchor hits lifted to stars; theorems only need what appears in their statement. Anchors that
    # are not stars (removed Lean mixins) are transparent: a chain through them keeps its weakest link and
    # adds up its reference layers. Schema 1 stores (source, target, flag); schema 2 adds the hop (the
    # reference layer at which the target's walk met the source, 1 = named directly) and the support.
    names = [row[0] for row in anchor_graph["anchors"]]
    edges = anchor_graph["edges"]
    incoming: dict[str, list[tuple[str, float, int]]] = defaultdict(list)
    stride = 5 if anchor_graph.get("schema_version", "").endswith(".2") else 3
    for i in range(0, len(edges), stride):
        source, target, flag = names[edges[i]], names[edges[i + 1]], edges[i + 2]
        hop = edges[i + 3] if stride == 5 else 1
        if source != target:
            incoming[target].append((source, STRONG if flag == 1 or rows[target]["kind"] != "theorem" else WEAK, hop))
    reaching: dict[str, dict[str, tuple[float, int]]] = {}
    better = lambda new, old: old is None or (new[0], -new[1]) > (old[0], -old[1])  # stronger, then fewer layers

    def lift(source: str, value: float, hop: int) -> dict[str, tuple[float, int]]:
        if source in star_of:
            return {star_of[source]: (value, hop)}
        return {a: (min(value, w), h + hop) for a, (w, h) in stars_reaching(source).items()}

    def stars_reaching(anchor: str) -> dict[str, tuple[float, int]]:
        """Stars reaching this non-star anchor: the weakest necessity along the way, and the layers."""
        if anchor not in reaching:
            reaching[anchor] = {}  # guards against cycles among non-star anchors
            found: dict[str, tuple[float, int]] = {}
            for source, value, hop in incoming[anchor]:
                for a, item in lift(source, value, hop).items():
                    if better(item, found.get(a)):
                        found[a] = item
            reaching[anchor] = found
        return reaching[anchor]

    best_link: dict[tuple[str, str], tuple[float, int]] = {}
    for target, sources in list(incoming.items()):
        b = star_of.get(target)
        if not b:
            continue
        for source, value, hop in sources:
            for a, item in lift(source, value, hop).items():
                if a != b and better(item, best_link.get((a, b))):
                    best_link[(a, b)] = item
    necessity = {pair: value for pair, (value, _) in best_link.items()}
    layers = {pair: hop for pair, (_, hop) in best_link.items()}

    # H: the module directory tree. Each star sits in the directory of its first anchor's module.
    home = {s.id: _directory(next(rows[x]["module"] for x in s.anchors if x in rows)) for s in stars.values()}
    star_dir, dir_parent = _directory_hierarchy(home)
    for d, parent in dir_parent.items():
        sid = "math:dir/" + "/".join(d)
        stars[sid] = Star(sid, _humanize(d[-1]), "directory", "module-directory",
                          parents=["math:dir/" + "/".join(parent)] if parent else [], refs=[ARCHIVE if d == (ARCHIVE,) else "Mathlib/" + "/".join(d)])
    for sid, d in star_dir.items():
        stars[sid].parents = ["math:dir/" + "/".join(d)]

    # R: shared strong-D neighbours X, each weighted w_X = 1 / log2(1 + deg X) so hubs count little;
    # S(A,B) = sum of shared w_X, S_A = sum of A's w_X, R = S / sqrt(S_A S_B) in [0, 1].
    neighbours: dict[str, set[str]] = defaultdict(set)
    for (a, b), value in necessity.items():
        if value >= STRONG:
            neighbours[a].add(b)
            neighbours[b].add(a)
    weight = {x: 1 / math.log2(1 + len(members)) for x, members in neighbours.items()}
    shared: Counter = Counter()
    for x, members in neighbours.items():
        for a, b in combinations(sorted(members), 2):
            shared[(a, b)] += weight[x]
    total = {n: sum(weight[x] for x in neighbours[n]) for n in neighbours}
    ancestors: dict[str, set[str]] = {}

    def up(sid: str) -> set[str]:
        if sid not in ancestors:
            ancestors[sid] = set()
            for p in stars[sid].parents:
                ancestors[sid] |= {p} | up(p)
        return ancestors[sid]

    scored = []
    for (a, b), s in shared.items():
        if b in up(a) or a in up(b) or necessity.get((a, b), 0) >= STRONG or necessity.get((b, a), 0) >= STRONG:
            continue
        value = s / math.sqrt(total[a] * total[b])
        if value >= 0.3:
            scored.append((value, a, b))
    best: dict[str, list[tuple[float, str, str]]] = defaultdict(list)
    for item in scored:
        best[item[1]].append(item)
        best[item[2]].append(item)
    affinity = {}
    for items in best.values():
        for value, a, b in sorted(items, reverse=True)[:top_k]:
            affinity[(a, b)] = round(value, 6)

    shares = {s.id: {p: 1 / len(s.parents) for p in s.parents} for s in stars.values() if s.parents}
    ordered = sorted(stars.values(), key=lambda s: s.id)
    phrases, words = load_names_zh()
    # A full star ID in the table (`math:decl/Complex`) wins first: it separates a declaration from the
    # directory of the same English name. Then a full Lean name (`Nat.Prime`) overrides the name built
    # from its last component.
    # Result names vary in capitals between files ("Rearrangement Inequality"), so phrases also match ignoring case.
    folded = {k.lower(): v for k, v in phrases.items()}
    core_zh = {"math:decl/" + name: zh for name, (_, zh) in CORE_LOGIC.items()}
    # Supplement stars carry their curated Chinese name; the table can still override it by star ID.
    supplement_zh = {"math:decl/" + item["anchors"][0]: item.get("name_zh") for item in load_supplement(supplement)["stars"]}
    zh = {s.id: core_zh.get(s.id) or phrases.get(s.id)
          or (supplement_zh.get(s.id) if s.origin == "proof-route-supplement" else None)
          or phrases.get(s.id.removeprefix("math:decl/"))
          or chinese_name(s.name, phrases, words)
          or folded.get(s.name.lower()) for s in ordered}
    graph = KnowledgeGraphInput(
        fields=tuple(ResearchField(s.id, s.name, s.description, name_zh=zh.get(s.id)) for s in ordered),
        hierarchy=tuple(HierarchyEdge(p, s.id, share, GENERATOR) for s in ordered for p, share in shares.get(s.id, {}).items()),
        dependencies=tuple(DependencyEdge(a, b, v, GENERATOR, 1 / layers[(a, b)]) for (a, b), v in sorted(necessity.items())),
        relatedness=tuple(Relatedness(a, b, v, GENERATOR) for (a, b), v in sorted(affinity.items())),
        metadata={
            "dataset": "mathematics-g4-catalog",
            "nodeKinds": {s.id: s.kind for s in ordered},
            "nodeOrigins": {s.id: s.origin for s in ordered},
            "hierarchyShares": shares,
            "relationPolicy": "All stars and relations are unreviewed candidates generated from mathlib catalogs and Lean references (paper section 39).",
            "sourceRevisions": anchor_graph["source_revisions"],
        },
    )
    dataset = {
        "schemaVersion": DATASET_SCHEMA,
        "generator": GENERATOR,
        "sourceRevisions": anchor_graph["source_revisions"],
        "nodes": [{"id": s.id, "names": {"en": s.name, "zh": zh[s.id]}, "kind": s.kind, "description": s.description,
                   "status": "candidate", "origin": s.origin} for s in ordered],
        "anchors": [{"node": s.id, "type": "lean_decl", "ref": a} for s in ordered for a in s.anchors]
                   + [{"node": s.id, "type": REF_TYPES.get(r.split(":")[0], "catalog"), "ref": r}
                      for s in ordered for r in s.refs],
        "relations": [{"kind": "H", "source": p, "target": s.id, "share": v, "status": "candidate"}
                      for s in ordered for p, v in shares.get(s.id, {}).items()]
                     + [{"kind": "D", "source": a, "target": b, "necessity": v, "layers": layers[(a, b)], "status": "candidate"}
                        for (a, b), v in sorted(necessity.items())]
                     + [{"kind": "R", "source": a, "target": b, "affinity": v, "status": "candidate"}
                        for (a, b), v in sorted(affinity.items())],
        "coverage": {"missingAnchors": anchor_graph["missing"], "truncatedAnchors": len(anchor_graph["truncated"]),
                     "stars": Counter(s.origin for s in ordered),
                     "chineseNames": sum(1 for v in zh.values() if v)},
    }
    return graph, dataset
