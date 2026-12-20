"""Proof-route overlays built from fixed-version Lean proof cones over the G4 star map.

A proof route is an annotation over existing knowledge: it lists which stars a formal proof
reaches, in proof order, and how they connect. It is not a fourth relation variable, it never
creates H, D or R, and it never enters layout. See docs/model-paper.md section 37.

Each route has two levels of stars. Level 1 (primary) are the stars named by the route's proof
steps: an agent-written outline of the mathlib proof whose every declaration must lie in the
extracted proof cone, and whose order must agree with the cone's references. Level 2 (secondary)
are found automatically: for each primary star, the stars its declaration uses directly (the first
star met on each reference chain, as G4 extracts D), ranked against the other routes so that
infrastructure used by every proof drops out.

Stars come from the G4 dataset (`outputs/g4-dataset.json`): every G4 node with a Lean declaration
anchor. A few concepts that G4 does not list come from a small curated supplement; a route target
or a step declaration that G4 does not list gets a provisional route star built from the
experiment file, which viewers mark as not yet in the map.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .models import MathDataset


PROOF_CONE_SCHEMA = "knowledge-galaxy.lean-proof-cone.1"
EXPERIMENT_SCHEMA = "knowledge-galaxy.proof-route-experiment.3"
STARS_SCHEMA = "knowledge-galaxy.proof-route-stars.2"
GALAXY_SCHEMA = "knowledge-galaxy.g4-dataset.1"
ROUTES_SCHEMA = "knowledge-galaxy.proof-routes.3"
ORIGIN_PRECEDENCE = {"g4": 0, "curated-supplement": 1, "route-target": 2, "route-step": 3}
CATALOG_FILES = ("overview.yaml", "undergrad.yaml")
# As in G4 D extraction: only mathlib declarations are expanded; core declarations can be stars.
EXPANDED_MODULES = ("Mathlib.", "Archive.")
SOURCE_URLS = {
    "mathlib": "https://github.com/leanprover-community/mathlib4/blob/{revision}/{path}",
    "lean-core": "https://github.com/leanprover/lean4/blob/{revision}/src/{path}",
}


@dataclass(frozen=True)
class ProofCone:
    scope: str
    toolchain: str
    source_revisions: dict[str, str]
    imported_modules: tuple[str, ...]
    targets: tuple[str, ...]
    names: tuple[str, ...]
    modules: tuple[str, ...]
    kinds: tuple[str, ...]
    edges: tuple[int, ...]


@dataclass(frozen=True)
class CatalogEntry:
    name: str
    declaration: str
    topic_path: tuple[str, ...]
    source_file: str
    line: int


@dataclass(frozen=True)
class Star:
    id: str
    name: str
    name_zh: str | None
    kind: str
    origin: str
    anchors: tuple[str, ...]
    area: str | None
    note: str = ""


@dataclass(frozen=True)
class Galaxy:
    """The parts of the G4 dataset a proof route needs."""

    source_revisions: dict[str, str]
    stars: tuple[Star, ...]
    areas: dict[str, tuple[str, str | None]]
    dependencies: frozenset[tuple[str, str]]


@dataclass(frozen=True)
class RouteConfiguration:
    """Fixed budget for level-2 stars. Changing it changes which stars are shown, not layout."""

    direct_layers: int = 2
    direct_budget: int = 4000
    secondary_per_primary: int = 3
    secondary_stars: int = 30
    secondary_links: int = 2
    minimum_concept_specificity: float = 3.0
    maximum_result_baseline_presence: float = 0.5
    specificity_cap: float = 50.0


def load_proof_cone(path: Path, dataset: MathDataset) -> ProofCone:
    payload = json.loads(path.read_text(encoding="utf-8"))
    return proof_cone_from_payload(payload, dataset)


def proof_cone_from_payload(payload: dict[str, Any], dataset: MathDataset) -> ProofCone:
    required = {
        "schema_version", "extractor", "toolchain", "source_revisions", "extraction_scope",
        "imported_modules", "targets", "declarations", "edges",
    }
    if not isinstance(payload, dict) or not required <= set(payload):
        raise ValueError("proof cone is missing required fields")
    if payload["schema_version"] != PROOF_CONE_SCHEMA:
        raise ValueError("unsupported proof cone schema")
    expected_toolchains = {source.toolchain for source in dataset.sources}
    if expected_toolchains != {payload["toolchain"]}:
        raise ValueError("proof cone toolchain does not match mathematics manifest")
    expected_revisions = {source.id: source.revision for source in dataset.sources}
    if dict(payload["source_revisions"]) != expected_revisions:
        raise ValueError("proof cone revisions do not match mathematics manifest")
    declarations = payload["declarations"]
    if not all(isinstance(item, list) and len(item) == 3 and all(isinstance(v, str) for v in item)
               for item in declarations):
        raise ValueError("proof cone declarations must be [name, module, kind] triples")
    names = tuple(item[0] for item in declarations)
    if len(set(names)) != len(names):
        raise ValueError("proof cone declarations must be unique")
    edges = payload["edges"]
    if not isinstance(edges, list) or len(edges) % 3:
        raise ValueError("proof cone edges must be flat triples")
    count = len(names)
    for offset in range(0, len(edges), 3):
        source, user, flags = edges[offset], edges[offset + 1], edges[offset + 2]
        if not (type(source) is int and type(user) is int and 0 <= source < count and 0 <= user < count):
            raise ValueError("proof cone edge index out of range")
        if source == user or flags not in (1, 2, 3):
            raise ValueError("proof cone edge has a self reference or invalid flags")
    targets = tuple(payload["targets"])
    if not targets or not set(targets) <= set(names):
        raise ValueError("proof cone targets must be extracted declarations")
    return ProofCone(
        scope=payload["extraction_scope"],
        toolchain=payload["toolchain"],
        source_revisions=dict(payload["source_revisions"]),
        imported_modules=tuple(payload["imported_modules"]),
        targets=targets,
        names=names,
        modules=tuple(item[1] for item in declarations),
        kinds=tuple(item[2] for item in declarations),
        edges=tuple(edges),
    )


def load_experiment(path: Path) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if payload.get("schema_version") != EXPERIMENT_SCHEMA:
        raise ValueError("unsupported proof-route experiment schema")
    routes = payload.get("routes", [])
    if not routes:
        raise ValueError("proof-route experiment needs at least one route")
    review = payload.get("review")
    if not isinstance(review, dict) or review.get("status") != "candidate" or not review.get("reviewer"):
        raise ValueError("proof-route experiment needs a candidate review record naming its reviewer")
    for route in routes:
        if not all(isinstance(route.get(key), str) and route[key] for key in ("id", "declaration", "module", "title", "reason")):
            raise ValueError("every route needs an id, declaration, module, title and reason")
        steps = route.get("steps")
        if not isinstance(steps, list) or not steps:
            raise ValueError(f"route {route['id']} needs proof steps")
        for step in steps:
            if not isinstance(step.get("text_zh"), str) or not step["text_zh"] or not step.get("uses"):
                raise ValueError(f"every proof step of route {route['id']} needs text_zh and uses")
            if step.get("part_zh") is not None and not (isinstance(step["part_zh"], str) and step["part_zh"]):
                raise ValueError(f"route {route['id']}: a step's part_zh, the name of its part of the proof, must be a nonempty string")
            for use in step["uses"]:
                if not isinstance(_use_declaration(use), str):
                    raise ValueError(f"route {route['id']} has a step use without a declaration")
    baseline = payload.get("baseline", [])
    if not all(isinstance(item.get("declaration"), str) for item in baseline):
        raise ValueError("baseline entries need a declaration")
    if len(routes) + len(baseline) < 2:
        raise ValueError("a route needs at least one other theorem as baseline")
    ids = [route["id"] for route in routes]
    declarations = [route["declaration"] for route in routes] + [item["declaration"] for item in baseline]
    if len(set(ids)) != len(ids) or len(set(declarations)) != len(declarations):
        raise ValueError("route ids and declarations must be distinct")
    return payload


def load_supplement(path: Path) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if payload.get("schema_version") != STARS_SCHEMA:
        raise ValueError("unsupported proof-route star supplement schema")
    ids = [star.get("id") for star in payload.get("stars", [])]
    if len(set(ids)) != len(ids) or not all(isinstance(value, str) and value for value in ids):
        raise ValueError("supplement star ids must be unique and nonempty")
    for star in payload["stars"]:
        if not star.get("anchors") or not star.get("reason") or not star.get("name"):
            raise ValueError(f"supplement star {star['id']} needs a name, anchors and a reason")
    return payload


def load_star_notes(path: Path, galaxy: Galaxy) -> dict[str, str]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    notes = payload.get("descriptionsZh")
    if not isinstance(notes, dict):
        raise ValueError("star notes need a descriptionsZh object")
    star_ids = {star.id for star in galaxy.stars}
    for star_id, text in notes.items():
        if star_id not in star_ids:
            raise ValueError(f"unknown G4 star in Chinese descriptions: {star_id}")
        if not isinstance(text, str) or not text.strip():
            raise ValueError(f"empty or invalid Chinese description for {star_id}")
    return notes


def load_galaxy(path: Path) -> Galaxy:
    return galaxy_from_payload(json.loads(path.read_text(encoding="utf-8")))


def galaxy_from_payload(payload: dict[str, Any]) -> Galaxy:
    if payload.get("schemaVersion") != GALAXY_SCHEMA:
        raise ValueError("unsupported G4 dataset schema")
    nodes = {node["id"]: node for node in payload["nodes"]}
    parent: dict[str, tuple[float, str]] = {}
    dependencies = set()
    for relation in payload["relations"]:
        if relation["kind"] == "H":
            share = relation.get("share", 0.0)
            if relation["target"] not in parent or share > parent[relation["target"]][0]:
                parent[relation["target"]] = (share, relation["source"])
        elif relation["kind"] == "D":
            dependencies.add((relation["source"], relation["target"]))

    def top(node_id: str) -> str | None:
        seen = set()
        while node_id in parent and node_id not in seen:
            seen.add(node_id)
            node_id = parent[node_id][1]
        return node_id if nodes.get(node_id, {}).get("origin") == "module-directory" else None

    anchors: dict[str, list[str]] = {}
    for anchor in payload["anchors"]:
        if anchor["type"] == "lean_decl":
            anchors.setdefault(anchor["node"], []).append(anchor["ref"])
    stars = []
    used_areas = set()
    for node_id, refs in sorted(anchors.items()):
        node = nodes[node_id]
        if node.get("origin") == "module-directory":
            continue
        area = top(node_id)
        used_areas.add(area)
        stars.append(Star(
            id=node_id, name=node["names"]["en"], name_zh=node["names"].get("zh"),
            kind=node["kind"], origin="g4", anchors=tuple(refs), area=area,
            note=f"G4 star ({node.get('origin')}, {node.get('status')})",
        ))
    areas = {
        node_id: (node["names"]["en"], node["names"].get("zh"))
        for node_id, node in nodes.items()
        if node.get("origin") == "module-directory" and node_id not in parent
    }
    return Galaxy(
        source_revisions=dict(payload["sourceRevisions"]),
        stars=tuple(stars),
        areas=areas,
        dependencies=frozenset(dependencies),
    )


def build_proof_routes(
    cone: ProofCone,
    experiment: dict[str, Any],
    galaxy: Galaxy,
    supplement: dict[str, Any] | None = None,
    *,
    config: RouteConfiguration | None = None,
    source_root: Path = Path("formal/lean/.lake/packages/mathlib"),
) -> dict[str, Any]:
    config = config or RouteConfiguration()
    if experiment["extraction_scope"] != cone.scope:
        raise ValueError("proof cone and proof-route experiment scopes do not match")
    if galaxy.source_revisions != cone.source_revisions:
        raise ValueError("G4 dataset and proof cone come from different source revisions")
    routes = experiment["routes"]
    extra = [item["declaration"] for item in experiment.get("baseline", [])]
    theorems = [route["declaration"] for route in routes] + extra
    if set(cone.targets) != set(theorems):
        raise ValueError("proof cone targets do not match the experiment routes and baseline")

    index = {name: position for position, name in enumerate(cone.names)}
    count = len(cone.names)
    users: list[list[int]] = [[] for _ in range(count)]
    sources: list[list[int]] = [[] for _ in range(count)]
    for offset in range(0, len(cone.edges), 3):
        source, user = cone.edges[offset], cone.edges[offset + 1]
        users[source].append(user)
        sources[user].append(source)
    # Every extracted cone is closed under references, so the longest path below a declaration is
    # the same in any cone that contains it: depth is computed once over the union.
    depth = _longest_path_depth(set(range(count)), sources, users)

    stars = _route_stars(galaxy, supplement, routes, cone, index)
    anchor_star: dict[str, Star] = {}
    for star in sorted(stars, key=lambda item: (ORIGIN_PRECEDENCE[item.origin], item.id)):
        for anchor in star.anchors:
            anchor_star.setdefault(anchor, star)
    anchored = {index[anchor]: star for anchor, star in anchor_star.items() if anchor in index}

    cones: dict[str, tuple[set[int], dict[int, int]]] = {}
    in_cone_users: dict[str, dict[int, int]] = {}
    for theorem in theorems:
        members, distance = _cone_with_distance(index[theorem], sources)
        cones[theorem] = (members, distance)
        in_cone_users[theorem] = {
            position: sum(1 for user in users[position] if user in members)
            for position in anchored if position in members
        }

    context = _RouteContext(cone, index, users, sources, depth, anchored, cones, in_cone_users, galaxy, config,
                            _LeanSources(source_root))
    built = [_build_route(route, theorems, context) for route in routes]
    used_areas = {node["area"] for route in built for node in route["nodes"] if node["area"]}
    return {
        "schemaVersion": ROUTES_SCHEMA,
        "routeType": "formal_proof",
        "experiment": experiment["id"],
        "review": experiment["review"],
        "source": {
            "proofConeSchema": PROOF_CONE_SCHEMA,
            "extractionScope": cone.scope,
            "toolchain": cone.toolchain,
            "sourceRevisions": cone.source_revisions,
            "importedModules": list(cone.imported_modules),
            "galaxySchema": GALAXY_SCHEMA,
            "unionDeclarations": count,
            "unionReferences": len(cone.edges) // 3,
        },
        "configuration": config.__dict__,
        "baseline": [
            {"declaration": name, "coneDeclarations": len(cones[name][0])} for name in extra
        ],
        "areas": [
            {"id": area, "name": galaxy.areas[area][0], "nameZh": galaxy.areas[area][1]}
            for area in sorted(used_areas) if area in galaxy.areas
        ],
        "coneStarFields": ["id", "above", "stage", "hops"],
        "routes": built,
        "leanSources": context.lean.used,
        "interpretationBoundary": [
            "A proof route is an annotation over existing knowledge. It creates no node, H, D or R and never enters layout.",
            "Proof steps and their Chinese text are an agent-written outline of the mathlib proof (status candidate), not expert review; every declaration they name was checked to lie in the extracted Lean proof cone, which is not a Lean check of the text.",
            "Level-1 stars are the stars of the declarations the proof steps name; level-2 stars are stars those declarations use directly, ranked against the other routes. Neither level is a measure of mathematical importance.",
            "Level-3 (cone) stars are all other G4 stars in the extracted Lean proof cone, each hung on the nearest shown star above it along a shortest reference path; they show how far the formal proof reaches, not what a textbook proof names.",
            "Logical depth is the longest reference path in the fixed mathlib implementation, not historical time; implementation detours can differ from a textbook proof.",
            "Stars and areas come from the G4 dataset, whose relations are all candidates; areas are top-level mathlib directories, not reviewed H.",
            "Route-target, route-step and supplement stars are added only where G4 lists no star; viewers mark them as not yet in the map.",
        ],
    }


def routes_to_viewer_script(routes: dict[str, Any]) -> str:
    return "window.KNOWLEDGE_GALAXY_PROOF_ROUTES = " + json.dumps(routes, ensure_ascii=False) + ";\n"


@dataclass(frozen=True)
class _RouteContext:
    cone: ProofCone
    index: dict[str, int]
    users: list[list[int]]
    sources: list[list[int]]
    depth: dict[int, int]
    anchored: dict[int, Star]
    cones: dict[str, tuple[set[int], dict[int, int]]]
    in_cone_users: dict[str, dict[int, int]]
    galaxy: Galaxy
    config: RouteConfiguration
    lean: _LeanSources


def _use_declaration(use: Any) -> str | None:
    return use if isinstance(use, str) else use.get("declaration") if isinstance(use, dict) else None


def _route_stars(
    galaxy: Galaxy,
    supplement: dict[str, Any] | None,
    routes: list[dict[str, Any]],
    cone: ProofCone,
    index: dict[str, int],
) -> list[Star]:
    def area_of(anchor: str, explicit: str | None) -> str | None:
        if explicit:
            return explicit
        if anchor not in index:
            return None
        parts = cone.modules[index[anchor]].split(".")
        candidate = f"math:dir/{parts[1]}" if parts[0] == "Mathlib" and len(parts) > 1 else None
        return candidate if candidate in galaxy.areas else None

    stars = list(galaxy.stars)
    known = {anchor for star in stars for anchor in star.anchors}
    for item in (supplement or {}).get("stars", []):
        if set(item["anchors"]) & known:
            continue
        stars.append(Star(
            id=item["id"], name=item["name"], name_zh=item.get("name_zh"), kind=item.get("kind", "definition"),
            origin="curated-supplement", anchors=tuple(item["anchors"]),
            area=area_of(item["anchors"][0], item.get("area")), note=item["reason"],
        ))
        known.update(item["anchors"])
    for route in routes:
        if route["declaration"] in known:
            continue
        stars.append(Star(
            id=f"route:{route['id']}", name=route["title"], name_zh=route.get("title_zh"), kind="theorem",
            origin="route-target", anchors=(route["declaration"],),
            area=area_of(route["declaration"], route.get("area")),
            note=f"Route target not listed in G4; {route.get('catalog_source', 'named in the experiment file')}.",
        ))
        known.add(route["declaration"])
    # A declaration a proof step names but G4 does not list becomes a provisional star, named in the
    # experiment file. Without a name it is an error: the outline would point at an unnamed point.
    for route in routes:
        for step in route["steps"]:
            for use in step["uses"]:
                declaration = _use_declaration(use)
                if declaration in known:
                    continue
                if not isinstance(use, dict) or not use.get("name"):
                    raise ValueError(
                        f"route {route['id']}: step declaration {declaration} is not a G4 star and needs a name"
                    )
                kind = cone.kinds[index[declaration]] if declaration in index else "theorem"
                stars.append(Star(
                    id=f"route:decl/{declaration}", name=use["name"], name_zh=use.get("name_zh"), kind=kind,
                    origin="route-step", anchors=(declaration,), area=area_of(declaration, use.get("area")),
                    note="Proof-step declaration not listed in G4; named in the proof-route experiment.",
                ))
                known.add(declaration)
    return stars


def _candidate_metrics(target: str, baseline: list[str], context: _RouteContext) -> dict[int, dict[str, Any]]:
    """How specific each star anchor in the target cone is to this proof, compared with the baseline."""

    cone, cones = context.cone, context.cones
    members, distance = cones[target]
    size = len(members)
    epsilon = 0.5 / size
    metrics = {}
    for position in context.anchored:
        if position not in members:
            continue
        uses = context.in_cone_users[target].get(position, 0)
        baseline_share = sum(
            context.in_cone_users[other].get(position, 0) / len(cones[other][0]) for other in baseline
        ) / len(baseline)
        presence = sum(position in cones[other][0] for other in baseline)
        metrics[position] = {
            "usersInCone": uses,
            "baselinePresence": presence,
            "specificity": (uses / size) / (baseline_share + epsilon),
            "exclusivity": 1.0 - presence / len(baseline),
            "pool": "result" if cone.kinds[position] == "theorem" else "concept",
            "bfsDistance": distance[position],
        }
    return metrics


def _direct_stars(start: int, own: str, context: _RouteContext) -> dict[int, int]:
    """Stars the declaration uses directly: the first star anchor met on each reference chain.

    Declarations that are not star anchors are transparent, as in G4 D extraction; only mathlib
    declarations are expanded. Returns the anchor position of each star with its layer count.
    """

    config, cone, anchored = context.config, context.cone, context.anchored
    found: dict[str, tuple[int, int]] = {}
    seen = {start}
    frontier = [start]
    visited = 0
    for layer in range(1, config.direct_layers + 1):
        following = []
        for current in frontier:
            for source in context.sources[current]:
                if source in seen or visited >= config.direct_budget:
                    continue
                seen.add(source)
                visited += 1
                star = anchored.get(source)
                if star is not None and star.id != own:
                    found.setdefault(star.id, (source, layer))
                elif cone.modules[source].startswith(EXPANDED_MODULES):
                    following.append(source)
        frontier = following
    return dict(found.values())


def _build_route(route: dict[str, Any], theorems: list[str], context: _RouteContext) -> dict[str, Any]:
    cone, index, anchored, depth, config = context.cone, context.index, context.anchored, context.depth, context.config
    target = route["declaration"]
    target_index = index[target]
    members = context.cones[target][0]
    # Compare only with theorems that do not build on this one: a theorem whose cone contains the
    # target contains this whole proof, so it would discount every step of it.
    baseline = [theorem for theorem in theorems if theorem != target and target_index not in context.cones[theorem][0]]
    if not baseline:
        raise ValueError(f"route {route['id']} has no baseline theorem that does not build on it")
    metrics = _candidate_metrics(target, baseline, context)
    target_star = anchored[target_index]

    # Level 1: the declarations the proof steps name, in step order; the conclusion closes the last step.
    primary: list[tuple[Star, int, int]] = []
    placed: set[str] = set()
    for stage, step in enumerate(route["steps"]):
        for use in step["uses"]:
            declaration = _use_declaration(use)
            position = index.get(declaration)
            if position is None or position not in members:
                raise ValueError(f"route {route['id']}: step declaration {declaration} is not in the proof cone")
            star = anchored[position]
            if star.id not in placed:
                placed.add(star.id)
                primary.append((star, position, stage))
    if target_star.id not in placed:
        placed.add(target_star.id)
        primary.append((target_star, target_index, len(route["steps"]) - 1))
    else:
        stage = next(item[2] for item in primary if item[0].id == target_star.id)
        if stage != len(route["steps"]) - 1:
            raise ValueError(f"route {route['id']}: the conclusion must close the last proof step")

    reach = _selected_reachability(members, depth, context.users, [position for _, position, _ in primary])
    for left, (star, _, stage) in enumerate(primary):
        for right in reach[left]:
            if primary[right][2] < stage:
                raise ValueError(
                    f"route {route['id']}: step order contradicts the proof cone: "
                    f"{cone.names[primary[left][1]]} is used by {cone.names[primary[right][1]]} in an earlier step"
                )
    primary_edges = _transitive_reduction(len(primary), reach)

    # Level 2: stars each primary declaration uses directly, specific to this proof.
    def quality(position: int) -> float | None:
        item = metrics[position]
        if item["pool"] == "result":
            return item["exclusivity"] if 1.0 - item["exclusivity"] <= config.maximum_result_baseline_presence else None
        if item["specificity"] < config.minimum_concept_specificity:
            return None
        return math.log1p(min(item["specificity"], config.specificity_cap)) / math.log1p(config.specificity_cap)

    secondary: dict[str, dict[str, Any]] = {}
    for star, position, stage in sorted(primary, key=lambda item: (item[2], depth[item[1]])):
        ranked = []
        for found, layers in _direct_stars(position, star.id, context).items():
            other = anchored[found]
            score = quality(found) if found in metrics else None
            # Level 2 shows only stars already in the map, never another route's provisional star.
            if other.id in placed or other.origin == "route-step" or other.origin == "route-target" or score is None:
                continue
            ranked.append((-score / layers, other.id, found, layers))
        for _, other_id, found, layers in sorted(ranked)[:config.secondary_per_primary]:
            record = secondary.get(other_id)
            if record is None:
                if len(secondary) >= config.secondary_stars:
                    continue
                record = secondary[other_id] = {"star": anchored[found], "position": found, "stage": stage,
                                                "layers": layers, "supports": []}
            if len(record["supports"]) < config.secondary_links:
                record["supports"].append(star.id)

    def node(star: Star, position: int, stage: int, level: int, role: str) -> dict[str, Any]:
        record = {
            "id": star.id, "name": star.name, "nameZh": star.name_zh, "kind": star.kind,
            "origin": star.origin, "inG4": star.origin == "g4", "level": level, "role": role, "stage": stage,
            "area": star.area, "note": star.note, "declaration": cone.names[position],
            "module": cone.modules[position], "sourcePath": _source_path(cone.modules[position]),
            "depth": depth[position],
        }
        if position in metrics:
            item = metrics[position]
            record.update({key: item[key] for key in ("specificity", "exclusivity", "baselinePresence", "usersInCone")})
        return record

    nodes = [node(star, position, stage, 1, "target" if star.id == target_star.id else "primary")
             for star, position, stage in primary]
    for record in secondary.values():
        item = node(record["star"], record["position"], record["stage"], 2, "secondary")
        item.update({"supports": record["supports"], "layers": record["layers"]})
        nodes.append(item)
    # Proof order: by step; inside a step the level-2 stars feed in first, then level 1 by depth.
    nodes.sort(key=lambda item: (item["stage"], item["level"] == 1, item["role"] == "target", item["depth"], item["id"]))
    for order, item in enumerate(nodes):
        item["order"] = order
    by_id = {item["id"]: item for item in nodes}

    cone_stars = _cone_stars(nodes, members, context)

    edges = []
    signals = []
    for left, right in primary_edges:
        source, user = by_id[primary[left][0].id], by_id[primary[right][0].id]
        edges.append({"from": source["id"], "to": user["id"], "level": 1,
                      "crossArea": source["area"] is not None and user["area"] is not None and source["area"] != user["area"]})
        # The proof uses this step, but G4 records no candidate D between the two stars.
        if source["inG4"] and user["inG4"] and (source["id"], user["id"]) not in context.galaxy.dependencies:
            signals.append({"source": source["id"], "target": user["id"]})
    for record in secondary.values():
        for supported in record["supports"]:
            source, user = by_id[record["star"].id], by_id[supported]
            edges.append({"from": source["id"], "to": user["id"], "level": 2,
                          "crossArea": source["area"] is not None and user["area"] is not None and source["area"] != user["area"]})

    proof_steps = []
    for stage, step in enumerate(route["steps"]):
        declarations = [_use_declaration(use) for use in step["uses"]]
        proof_steps.append({
            "order": stage,
            "partZh": step.get("part_zh"),
            "text": step.get("text"),
            "textZh": step["text_zh"],
            "lines": context.lean.lines(step, context, members, f"{route['id']} step {stage + 1}"),
            "noteZh": step.get("note_zh"),
            "nodes": [item["id"] for item in nodes if item["stage"] == stage and item["level"] == 1],
            "sources": [_source_reference(name, index, cone) for name in declarations],
            "status": "candidate",
        })
    return {
        "id": route["id"],
        "title": route["title"],
        "titleZh": route.get("title_zh"),
        "reason": route["reason"],
        "catalogSource": route.get("catalog_source"),
        "target": {"declaration": target, "module": route["module"], "star": target_star.id,
                   "inG4": target_star.origin == "g4"},
        "baseline": baseline,
        "cone": {
            "declarations": len(members),
            "references": sum(1 for position in members for user in context.users[position] if user in members),
            "maximumDepth": depth[target_index],
            "candidateStars": len(metrics),
        },
        "proofSteps": proof_steps,
        "nodes": nodes,
        "edges": edges,
        "dependencyCandidateSignals": signals,
        "coneStars": cone_stars,
    }


def _cone_stars(nodes: list[dict[str, Any]], members: set[int], context: _RouteContext) -> list[list[Any]]:
    """Level 3: every other G4 star in the proof cone, as [id, star above, stage, hops].

    A breadth-first search runs down the references from all level-1 and level-2 stars at once, earlier
    steps first. Each star met hangs on the nearest star above it on that shortest path and takes that
    branch's step; declarations that are not G4 stars are passed through.
    """

    shown = {item["id"] for item in nodes}
    above: dict[int, tuple[str, int]] = {}
    hops = {item["id"]: 0 for item in nodes}
    found: dict[str, list[Any]] = {}
    queue: deque[int] = deque()
    for item in nodes:
        position = context.index[item["declaration"]]
        if position not in above:
            above[position] = (item["id"], item["stage"])
            queue.append(position)
    while queue:
        current = queue.popleft()
        for source in context.sources[current]:
            if source in above or source not in members:
                continue
            parent, stage = above[current]
            star = context.anchored.get(source)
            if star is not None and star.origin == "g4" and star.id not in shown:
                if star.id not in found:
                    hops[star.id] = hops[parent] + 1
                    found[star.id] = [star.id, parent, stage, hops[star.id]]
                parent, stage = star.id, found[star.id][2]
            above[source] = (parent, stage)
            queue.append(source)
    return sorted(found.values(), key=lambda item: (item[2], item[3], item[0]))


# Keep original offsets while hiding comments (including nested ones) and quoted examples.
def _lean_mask(text: str) -> str:
    hidden = list(text)
    tokens = re.compile(r'/-|--[^\n]*|"(?:\\.|[^"\\])*"')
    comments = re.compile(r'/-|-/')
    level = pos = 0
    while token := (comments if level else tokens).search(text, pos):
        if not level:
            start = token.start()
        pos = token.end()
        if token[0] == "/-":
            level += 1
        elif token[0] == "-/":
            level -= 1
        if not level:
            hidden[start:pos] = re.sub(r"[^\n]", " ", text[start:pos])
    return "".join(hidden)


_DECL = re.compile(
    r"(?P<mods>(?:(?:private|protected|noncomputable|public|unsafe|partial|nonrec|local|scoped)\s+)*)"
    r"(?P<kind>theorem|lemma|def|abbrev|structure|class|inductive|instance|opaque|axiom)\s+"
    r"(?P<name>[\w'.!?₀-₉]+)"
)


def _lean_blocks(text: str) -> dict[tuple[str, bool], list[tuple[int, str]]]:
    """Index explicit declarations, not names synthesized by attributes or elaboration."""
    raw = text.splitlines()
    lines = _lean_mask(text).split("\n")
    blocks = {}
    scopes = []
    module = any(line.strip() == "module" for line in lines)
    attr_depth = 0
    pending = None
    for i, line in enumerate(lines):
        cmd = line.strip()
        if not cmd:
            continue
        # Include preceding attributes, but never interpret a to_additive target as a definition.
        while attr_depth or cmd.startswith("@["):
            pending = i if pending is None else pending
            for offset, char in enumerate(cmd):
                if char == "[":
                    attr_depth += 1
                elif char == "]":
                    attr_depth -= 1
                    if not attr_depth:
                        cmd = cmd[offset + 1:].strip()
                        break
            else:
                cmd = ""
                break
        if not cmd:
            continue
        scope = re.fullmatch(r"(?:(?:public|noncomputable|meta)\s+)*(namespace|section|end)(?:\s+(\S+))?", cmd)
        if scope:
            kind, label = scope.groups()
            if kind == "end":
                if scopes:
                    scopes.pop()
            else:
                scopes.append((label if kind == "namespace" else None, "public" in cmd.split()))
            pending = None
            continue
        start = i if pending is None else pending
        pending = None
        match = _DECL.match(cmd)
        if not match:
            continue
        name = match["name"]
        if name.startswith("_root_."):
            name = name.removeprefix("_root_.")
        else:
            name = ".".join([s for s, _ in scopes if s] + [name])
        private = "private" in match["mods"] or (
            module and "public" not in match["mods"] and not any(public for _, public in scopes)
        )
        indent = len(line) - len(line.lstrip())
        end = i + 1
        for j in range(i + 1, len(lines)):
            rest = lines[j].strip()
            if not rest:
                continue
            if len(lines[j]) - len(lines[j].lstrip()) <= indent and not rest.startswith(
                ("|", "where", "termination_by", "decreasing_by", "deriving")
            ):
                break
            end = j + 1
        blocks.setdefault((name, private), []).append((start + 1, "\n".join(raw[start:end])))
        if match["kind"] in ("structure", "class"):
            field_indent = None
            for j in range(i + 1, end):
                field = re.match(
                    r"^(\s+)(?:@\[.*?\]\s*)?(?:(?:private|protected)\s+)?([\w'!?]+)\s*(?=[:({\[])",
                    lines[j],
                )
                if not field or (field_indent is not None and len(field[1]) != field_indent):
                    continue
                field_indent = len(field[1])
                stop = j + 1
                for k in range(j + 1, end):
                    if not lines[k].strip():
                        continue
                    if len(lines[k]) - len(lines[k].lstrip()) <= field_indent:
                        break
                    stop = k + 1
                blocks.setdefault((name + "." + field[2], private), []).append(
                    (j + 1, "\n".join(raw[j:stop]))
                )
    return blocks


class _LeanSources:
    """Build-local cache. Validate every excerpt against its own full block before clipping."""
    MAX_CHARS = 12000

    def __init__(self, root: Path):
        self.root = root
        self.modules = {}
        self.used = {}

    def excerpt(self, lean, context, members, where):
        name = lean.get("declaration")
        if not isinstance(name, str) or context.index.get(name) not in members:
            raise ValueError(f"{where}: {name} outside proof cone")
        ref = _source_reference(name, context.index, context.cone)
        path = ref["path"]
        where = f"{where}: {name} ({path})"
        if not path or not ref["url"] or not re.fullmatch(r"[\w'.]+", ref["module"]):
            raise ValueError(f"{where}: unsupported source")
        if path not in self.modules:
            try:
                self.modules[path] = _lean_blocks((self.root / path).read_text(encoding="utf-8"))
            except OSError as exc:
                raise ValueError(f"{where}: cannot read source") from exc
        matches = self.modules[path].get((ref["name"], ref["private"]), [])
        if len(matches) != 1:
            raise ValueError(f"{where}: expected one source declaration, found {len(matches)}")
        line, block = matches[0]
        code = lean.get("code")
        if not isinstance(code, str) or not code.strip() or " ".join(code.split()) not in " ".join(block.split()):
            raise ValueError(f"{where}:{line}: excerpt not found in declaration")
        if not isinstance(lean.get("zh"), str) or not lean["zh"].strip():
            raise ValueError(f"{where}: missing Lean explanation")
        if name not in self.used:
            self.used[name] = {"code": block[:self.MAX_CHARS], "path": path, "line": line, "url": f"{ref['url']}#L{line}"}
            if len(block) > self.MAX_CHARS:
                self.used[name]["truncated"] = True
        star = context.anchored.get(context.index[name])
        return {"declaration": name, "name": ref["name"], "code": code, "zh": lean["zh"],
                "star": star.id if star else None}

    def lines(self, step, context, members, where):
        rows = step.get("lines", [])
        note = step.get("note_zh")
        if note is not None and not (isinstance(note, str) and note.strip()):
            raise ValueError(f"{where}: invalid note_zh")
        if not isinstance(rows, list):
            raise ValueError(f"{where}: expected a list of lines")
        result = []
        for row in rows:
            if not isinstance(row, dict) or not isinstance(row.get("zh"), str) or not row["zh"].strip():
                raise ValueError(f"{where}: missing reasoning")
            lean = row.get("lean")
            if lean is not None:
                if not isinstance(lean, dict):
                    raise ValueError(f"{where}: invalid Lean excerpt")
                lean = self.excerpt(lean, context, members, where)
            result.append({"zh": row["zh"], "lean": lean})
        return result


def _source_reference(declaration: str, index: dict[str, int], cone: ProofCone) -> dict[str, Any]:
    module = cone.modules[index[declaration]]
    path = _source_path(module)
    repository = "mathlib" if module.startswith(("Mathlib.", "Archive.")) else "lean-core"
    if path is None and module.split(".")[0] in {"Init", "Std", "Lean"}:
        path = module.replace(".", "/") + ".lean"
    revision = cone.source_revisions.get(repository)
    url = SOURCE_URLS[repository].format(revision=revision, path=path) if path and revision else None
    # Private declarations carry a mangled prefix; the source shows the name written in the file.
    shown = re.sub(r"^_private\.(?:[^.]+\.)*?\d+\.", "", declaration)
    return {"declaration": declaration, "name": shown, "module": module, "path": path,
            "repository": repository, "url": url, "private": shown != declaration}


def _cone_with_distance(root: int, sources: list[list[int]]) -> tuple[set[int], dict[int, int]]:
    distance = {root: 0}
    queue = deque([root])
    while queue:
        current = queue.popleft()
        for source in sources[current]:
            if source not in distance:
                distance[source] = distance[current] + 1
                queue.append(source)
    return set(distance), distance


def _longest_path_depth(members: set[int], sources: list[list[int]], users: list[list[int]]) -> dict[int, int]:
    indegree = {position: sum(1 for source in sources[position] if source in members) for position in members}
    queue = deque(sorted(position for position, value in indegree.items() if value == 0))
    depth = {position: 0 for position in members}
    visited = 0
    while queue:
        current = queue.popleft()
        visited += 1
        for user in users[current]:
            if user not in members:
                continue
            depth[user] = max(depth[user], depth[current] + 1)
            indegree[user] -= 1
            if indegree[user] == 0:
                queue.append(user)
    if visited != len(members):
        raise ValueError("proof cone contains a reference cycle")
    return depth


def _selected_reachability(
    members: set[int],
    depth: dict[int, int],
    users: list[list[int]],
    selected: list[int],
) -> list[set[int]]:
    """For each selected anchor, the selected anchors that transitively use it."""

    bit = {position: 1 << order for order, position in enumerate(selected)}
    downstream: dict[int, int] = {}
    for position in sorted(members, key=lambda item: -depth[item]):
        mask = 0
        for user in users[position]:
            if user in members:
                mask |= downstream.get(user, 0) | bit.get(user, 0)
        downstream[position] = mask
    return [
        {other for other in range(len(selected)) if downstream[position] >> other & 1}
        for position in selected
    ]


def _transitive_reduction(count: int, reach: list[set[int]]) -> list[tuple[int, int]]:
    edges = []
    for left in range(count):
        for right in sorted(reach[left]):
            if not any(right in reach[middle] for middle in reach[left] if middle != right):
                edges.append((left, right))
    return edges


def _source_path(module: str) -> str | None:
    if module.startswith(("Mathlib.", "Archive.")):
        return module.replace(".", "/") + ".lean"
    return None


# mathlib docs catalog reader, shared with catalog_galaxy (G4 catalog-entry stars).


def parse_catalog_yaml(text: str, source_file: str) -> list[CatalogEntry]:
    """Parse the nested-heading YAML used by mathlib docs/overview.yaml and docs/undergrad.yaml.

    Only the subset those files use is supported: nested mapping headings, leaf `name: value`
    pairs with plain, single-quoted ('' escapes) or double-quoted values, values continued on the
    next indented line, and trailing comments. URL values are not declarations and are skipped.
    """

    entries: list[CatalogEntry] = []
    stack: list[tuple[int, str]] = []
    pending: tuple[int, str, int] | None = None
    for line_number, raw in enumerate(text.splitlines(), start=1):
        stripped = _strip_comment(raw).rstrip()
        if not stripped.strip():
            continue
        indent = len(stripped) - len(stripped.lstrip(" "))
        content = stripped.strip()
        if pending is not None:
            pending_indent, pending_key, pending_line = pending
            pending = None
            if indent > pending_indent and _is_scalar(content):
                _add_entry(entries, pending_key, _unquote(content), stack, source_file, pending_line)
                continue
            stack = [(i, key) for i, key in stack if i < pending_indent]
            stack.append((pending_indent, pending_key))
        key, separator, value = _split_key(content)
        if not separator:
            raise ValueError(f"{source_file}:{line_number}: unsupported catalog line")
        stack = [(i, heading) for i, heading in stack if i < indent]
        if value == "":
            pending = (indent, key, line_number)
            continue
        _add_entry(entries, key, _unquote(value), stack, source_file, line_number)
    if pending is not None:
        pass
    return entries


def load_mathlib_catalog(docs_dir: Path) -> tuple[list[CatalogEntry], dict[str, str]]:
    entries: list[CatalogEntry] = []
    hashes: dict[str, str] = {}
    for filename in CATALOG_FILES:
        data = (docs_dir / filename).read_bytes()
        hashes[filename] = hashlib.sha256(data).hexdigest()
        entries.extend(parse_catalog_yaml(data.decode("utf-8"), filename))
    return entries, hashes


def _strip_comment(line: str) -> str:
    quote = None
    for position, character in enumerate(line):
        if quote:
            if character == quote:
                quote = None
        elif character in "'\"":
            quote = character
        elif character == "#" and (position == 0 or line[position - 1] in " \t"):
            return line[:position]
    return line


def _split_key(content: str) -> tuple[str, bool, str]:
    quote = None
    for position, character in enumerate(content):
        if quote:
            if character == quote:
                quote = None
        elif character in "'\"" and position == 0:
            quote = character
        elif character == ":" and (position + 1 == len(content) or content[position + 1] in " \t"):
            return content[:position].strip(), True, content[position + 1:].strip()
    return content, False, ""


def _is_scalar(content: str) -> bool:
    return content[:1] in "'\"" or not _split_key(content)[1]


def _unquote(value: str) -> str:
    if len(value) >= 2 and value[0] == value[-1] == "'":
        return value[1:-1].replace("''", "'")
    if len(value) >= 2 and value[0] == value[-1] == '"':
        return value[1:-1]
    return value


def _add_entry(
    entries: list[CatalogEntry],
    name: str,
    value: str,
    stack: list[tuple[int, str]],
    source_file: str,
    line: int,
) -> None:
    value = value.strip()
    if not value or value == "~" or re.match(r"https?://", value):
        return
    entries.append(CatalogEntry(
        name=name, declaration=value, topic_path=tuple(heading for _, heading in stack),
        source_file=source_file, line=line,
    ))
