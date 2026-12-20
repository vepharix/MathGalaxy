"""Model 2.0 preview layout: every knowledge point is a star plus a potential nebula.

Implements paper sections 24-28 in isolation from the default 1.0 engine:

* H shares split the unit sphere into nested direction sectors (spherical caps);
* D strong edges give an absolute understanding depth q (mean of what the prerequisites ask for, each
  step 1 / reference layers); the radius is a monotone map of q that keeps the core from being a knot;
* R only acts on directions (sibling target angles, cross-sector facing, a pull inside a star's own cap);
* sibling nebulae keep evenly spread places, then exchange them so that related ones (cross-boundary strong D
  and R, each cosine-normalised) sit side by side;
* stars with neither H nor R between them keep a minimum separation.

Nothing here is normalised by a whole-graph extreme. Each parent's local problem only sees
directions that were fixed at shallower levels, so the result does not depend on processing order.
"""

from __future__ import annotations

import hashlib
import math
import random
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from itertools import combinations
from typing import Any

import numpy as np

from ..domain.models import KnowledgeGraphInput
from ..domain.validation import canonical_pair

NEBULA_SCHEMA = "knowledge-galaxy.nebula-preview.1"
Vector = tuple[float, float, float]


@dataclass(frozen=True)
class NebulaConfiguration:
    dependency_threshold: float = 0.5
    radius_base: float = 0.6
    radius_step: float = 1.0
    sector_mass_exponent: float = 0.5
    sector_packing: float = 0.6
    sector_reserve: float = 0.1
    hierarchy_min_share: float = 0.2
    relatedness_top_k: int = 8
    members_quantile: float = 0.5
    containment_lambda: float = 10.0
    overlap_lambda: float = 10.0
    facing_lambda: float = 0.5
    learning_rate: float = 0.02
    optimization_steps: int = 600
    radial_band: float = 0.45
    dependency_floor: float = 0.5
    relatedness_pull: float = 0.5
    minimum_separation: float = 0.05

    def validate(self) -> None:
        if not 0 < self.dependency_threshold <= 1:
            raise ValueError("dependency_threshold must be in (0, 1]")
        if self.radius_step <= 0 or self.radius_base <= self.radius_step * self.radial_band:
            raise ValueError("radius_base must exceed radius_step * radial_band so every radius stays positive")
        if not 0 < self.sector_packing <= 1 or not 0 <= self.sector_reserve < 1:
            raise ValueError("sector_packing must be in (0, 1] and sector_reserve in [0, 1)")
        if not 0 <= self.members_quantile <= 1:
            raise ValueError("members_quantile must be in [0, 1]")
        if not 0 <= self.radial_band < 0.5:
            raise ValueError("radial_band must be in [0, 0.5) so strong D bands stay disjoint")
        if not 0 < self.dependency_floor <= 1 or not 0 <= self.relatedness_pull <= 1:
            raise ValueError("dependency_floor must be in (0, 1] and relatedness_pull in [0, 1]")
        if self.minimum_separation < 0:
            raise ValueError("minimum_separation must be non-negative")
        if self.sector_mass_exponent < 0 or self.relatedness_top_k < 1 or self.optimization_steps < 0:
            raise ValueError("invalid sector exponent, top-k or optimisation budget")


# --------------------------------------------------------------------------- vectors

def _dot(a: Vector, b: Vector) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _norm(a: Vector) -> Vector:
    length = math.sqrt(_dot(a, a))
    if length == 0:
        return (0.0, 0.0, 1.0)
    return (a[0] / length, a[1] / length, a[2] / length)


def _angle(a: Vector, b: Vector) -> float:
    return math.acos(max(-1.0, min(1.0, _dot(a, b))))


def _angle_gradient(a: Vector, b: Vector) -> Vector:
    """Tangent gradient of angle(a, b) with respect to a (both unit vectors)."""
    d = max(-1.0, min(1.0, _dot(a, b)))
    s = max(math.sqrt(max(0.0, 1.0 - d * d)), 1e-9)
    return (-(b[0] - d * a[0]) / s, -(b[1] - d * a[1]) / s, -(b[2] - d * a[2]) / s)


def _tangent(g: Vector, c: Vector) -> Vector:
    k = _dot(g, c)
    return (g[0] - k * c[0], g[1] - k * c[1], g[2] - k * c[2])


def _basis(c: Vector) -> tuple[Vector, Vector]:
    helper = (1.0, 0.0, 0.0) if abs(c[0]) < 0.9 else (0.0, 1.0, 0.0)
    e1 = _norm((helper[1] * c[2] - helper[2] * c[1], helper[2] * c[0] - helper[0] * c[2], helper[0] * c[1] - helper[1] * c[0]))
    e2 = (c[1] * e1[2] - c[2] * e1[1], c[2] * e1[0] - c[0] * e1[2], c[0] * e1[1] - c[1] * e1[0])
    return e1, e2


def _cap_half_angle(solid_angle: float) -> float:
    return math.acos(max(-1.0, 1.0 - solid_angle / (2 * math.pi)))


def _id_rng(node_id: str) -> random.Random:
    return random.Random(int.from_bytes(hashlib.sha256(node_id.encode("utf-8")).digest()[:8], "big"))


def _initial_direction(node_id: str, centre: Vector | None, spread: float) -> Vector:
    rng = _id_rng(node_id)
    if centre is None:
        z = rng.uniform(-1.0, 1.0)
        phi = rng.uniform(0, 2 * math.pi)
        rho = math.sqrt(max(0.0, 1 - z * z))
        return (rho * math.cos(phi), rho * math.sin(phi), z)
    cos_t = rng.uniform(math.cos(spread), math.cos(spread * 0.25))
    phi = rng.uniform(0, 2 * math.pi)
    sin_t = math.sqrt(max(0.0, 1 - cos_t * cos_t))
    e1, e2 = _basis(centre)
    return _norm(tuple(cos_t * centre[k] + sin_t * (math.cos(phi) * e1[k] + math.sin(phi) * e2[k]) for k in range(3)))


# --------------------------------------------------------------------------- structure

def _hierarchy(graph: KnowledgeGraphInput, config: NebulaConfiguration):
    ids = sorted(field.id for field in graph.fields)
    raw: dict[str, list[tuple[str, float]]] = defaultdict(list)
    for edge in graph.hierarchy:
        raw[edge.narrower].append((edge.broader, edge.value))
    shares: dict[str, dict[str, float]] = {}
    projected = []
    reviewed = graph.metadata.get("hierarchyShares", {})
    for node, parents in raw.items():
        if node in reviewed:
            if set(reviewed[node]) != {parent for parent, _ in parents}:
                raise ValueError(f"H shares of {node} do not match its H edges")
            kept = {p: s for p, s in reviewed[node].items() if s >= config.hierarchy_min_share}
            if kept:
                shares[node] = kept
            continue
        total = sum(value for _, value in parents)
        scale = 1.0 / total if total > 1 else 1.0
        if scale != 1.0:
            projected.append(node)
        kept = {parent: value * scale for parent, value in parents if value * scale >= config.hierarchy_min_share}
        if kept:
            shares[node] = kept
    primary = {
        node: sorted(parents.items(), key=lambda item: (-item[1], item[0]))[0][0]
        for node, parents in shares.items()
    }
    children: dict[str | None, list[str]] = defaultdict(list)
    for node in ids:
        children[primary.get(node)].append(node)
    level: dict[str, int] = {}

    def resolve_level(node: str, trail: tuple[str, ...] = ()) -> int:
        if node in level:
            return level[node]
        if node in trail:
            raise ValueError(f"H primary-parent cycle at {node}")
        parent = primary.get(node)
        level[node] = 0 if parent is None else resolve_level(parent, trail + (node,)) + 1
        return level[node]

    for node in ids:
        resolve_level(node)
    # Transitive membership M(A, x): max product over all H paths, M(x, x) = 1.
    membership: dict[str, dict[str, float]] = {}

    def ancestors(node: str, trail: tuple[str, ...] = ()) -> dict[str, float]:
        if node in membership:
            return membership[node]
        if node in trail:
            raise ValueError(f"H cycle at {node}")
        result = {node: 1.0}
        for parent, share in shares.get(node, {}).items():
            for ancestor, value in ancestors(parent, trail + (node,)).items():
                result[ancestor] = max(result.get(ancestor, 0.0), share * value)
        membership[node] = result
        return result

    for node in ids:
        ancestors(node)
    return ids, shares, primary, children, level, membership, sorted(projected)


def _strongly_connected(nodes: list[str], edges: dict[str, list[str]]) -> list[list[str]]:
    index: dict[str, int] = {}
    low: dict[str, int] = {}
    stack: list[str] = []
    on_stack: set[str] = set()
    components: list[list[str]] = []
    counter = 0
    for start in nodes:
        if start in index:
            continue
        work = [(start, iter(edges.get(start, [])))]
        index[start] = low[start] = counter
        counter += 1
        stack.append(start)
        on_stack.add(start)
        while work:
            node, successors = work[-1]
            advanced = False
            for succ in successors:
                if succ not in index:
                    index[succ] = low[succ] = counter
                    counter += 1
                    stack.append(succ)
                    on_stack.add(succ)
                    work.append((succ, iter(edges.get(succ, []))))
                    advanced = True
                    break
                if succ in on_stack:
                    low[node] = min(low[node], index[succ])
            if advanced:
                continue
            work.pop()
            if work:
                low[work[-1][0]] = min(low[work[-1][0]], low[node])
            if low[node] == index[node]:
                component = []
                while True:
                    member = stack.pop()
                    on_stack.discard(member)
                    component.append(member)
                    if member == node:
                        break
                components.append(sorted(component))
    return components


def compute_depths(graph: KnowledgeGraphInput, config: NebulaConfiguration, primary, children, level):
    """Absolute understanding depth q and its source (paper section 26).

    Each strong D a -> b asks b to sit `step` outside a (step = 1 / reference layers between them). A star
    takes the mean of what its prerequisites ask for, but stays at least `dependency_floor * step` outside
    every one of them; the result is scaled so the deepest star matches the longest weighted chain.
    """
    strong_edges = [e for e in graph.dependencies if e.value >= config.dependency_threshold]
    strong = [(e.foundation, e.dependent) for e in strong_edges]
    successors: dict[str, list[str]] = defaultdict(list)
    touched: set[str] = set()
    for foundation, dependent in strong:
        successors[foundation].append(dependent)
        touched.update((foundation, dependent))
    nodes = sorted(touched)
    for node in successors:
        successors[node].sort()
    components = _strongly_connected(nodes, successors)
    component_of = {node: i for i, comp in enumerate(components) for node in comp}
    cycles = [comp for comp in components if len(comp) > 1]
    comp_preds: dict[int, list[tuple[int, float]]] = defaultdict(list)
    for e in strong_edges:
        a, b = component_of[e.foundation], component_of[e.dependent]
        if a != b:
            comp_preds[b].append((a, e.step))
    comp_order: list[int] = []  # prerequisites first
    seen: set[int] = set()
    for comp in range(len(components)):
        stack = [comp]
        while stack:
            current = stack[-1]
            if current in seen:
                stack.pop()
                continue
            pending = [p for p, _ in comp_preds[current] if p not in seen]
            if pending:
                stack.extend(pending)
                continue
            seen.add(current)
            comp_order.append(current)
            stack.pop()
    mean: dict[int, float] = {}
    longest: dict[int, float] = {}
    for comp in comp_order:
        preds = comp_preds[comp]
        if not preds:
            mean[comp] = longest[comp] = 0.0
            continue
        mean[comp] = max(sum(mean[p] + w for p, w in preds) / len(preds),
                         max(mean[p] + config.dependency_floor * w for p, w in preds))
        longest[comp] = max(longest[p] + w for p, w in preds)
    top = max(mean.values(), default=0.0)
    scale = max(longest.values(), default=0.0) / top if top > 0 else 1.0

    depth: dict[str, float] = {}
    source: dict[str, str] = {}
    for node in nodes:
        depth[node] = mean[component_of[node]] * scale
        source[node] = "prerequisite"
    ids = sorted(level)
    # A field (a star without its own strong D) sits at the median of the earliest depths measured below it:
    # the middle of the knowledge it summarises.
    measured: dict[str, list[float]] = {}
    for node in sorted(ids, key=lambda n: (-level[n], n)):  # bottom-up
        own = [depth[node]] if source.get(node) == "prerequisite" else []
        measured[node] = own + [d for c in children.get(node, []) for d in measured[c]]
        if node in depth:
            continue
        known = sorted(measured[node])
        if known:
            depth[node] = known[int((len(known) - 1) * config.members_quantile)]
            source[node] = "members"

    # Late placement: the depth above is only the earliest possible one. A dead end with no dependents
    # drifts out to the depth of its field; every other star moves out only as far as its dependents moved,
    # keeping its earliest distance to each, so a star that much is built on stays central.
    comp_succ: dict[int, list[tuple[int, float]]] = defaultdict(list)
    for b, preds in comp_preds.items():
        for a, w in preds:
            comp_succ[a].append((b, w))

    def field_depth(node: str) -> float:
        parent = primary.get(node)
        while parent is not None and source.get(parent) != "members":
            parent = primary.get(parent)
        return depth[parent] if parent is not None else -math.inf

    late: dict[int, float] = {}
    for comp in reversed(comp_order):  # dependents first
        earliest = mean[comp] * scale
        if comp_succ[comp]:
            late[comp] = max(earliest, min(late[s] - (mean[s] - mean[comp]) * scale for s, _ in comp_succ[comp]))
        else:
            late[comp] = max([earliest] + [field_depth(m) for m in components[comp] if m in level])
    earliest = {node: depth[node] for node in nodes}
    for node in nodes:
        depth[node] = late[component_of[node]]
    # Unknown depth: just outside the parent; a root with no evidence at all sits at the median of the whole map,
    # so missing D never makes a node look basic.
    measured_all = sorted(depth[n] for n in nodes)
    middle = measured_all[(len(measured_all) - 1) // 2] if measured_all else 0.0
    for node in sorted(ids, key=lambda n: (level[n], n)):  # top-down
        if node in depth:
            continue
        parent = primary.get(node)
        depth[node] = depth[parent] + 0.5 if parent is not None else middle
        source[node] = "unknown"
    # Half-width of each star's radial band: never more than 0.45 of the smallest gap on its strong D,
    # so two bands joined by a strong D never meet.
    half = {n: config.radial_band for n in ids}
    for e in strong_edges:
        if component_of[e.foundation] != component_of[e.dependent]:
            g = 0.9 * (depth[e.dependent] - depth[e.foundation]) / 2
            half[e.foundation] = min(half[e.foundation], g)
            half[e.dependent] = min(half[e.dependent], g)
    return depth, source, cycles, strong, earliest, half


def _layout_relatedness(graph: KnowledgeGraphInput, config: NebulaConfiguration, membership, strong):
    strong_pairs = {canonical_pair(a, b) for a, b in strong}
    records = []
    candidates: list[tuple[str, str, float]] = []
    for relation in graph.relatedness:
        left, right = canonical_pair(relation.left, relation.right)
        reason = None
        if left in membership[right] or right in membership[left]:
            reason = "hierarchy"
        elif (left, right) in strong_pairs:
            reason = "strong_dependency"
        records.append({"left": left, "right": right, "value": relation.value, "excluded": reason})
        if reason is None:
            candidates.append((left, right, relation.value))
    per_node: dict[str, list[tuple[float, str, str, str]]] = defaultdict(list)
    for left, right, value in candidates:
        per_node[left].append((-value, right, left, right))
        per_node[right].append((-value, left, left, right))
    kept: set[tuple[str, str]] = set()
    for items in per_node.values():
        for _, _, left, right in sorted(items)[: config.relatedness_top_k]:
            kept.add((left, right))
    layout = {(left, right): value for left, right, value in candidates if (left, right) in kept}
    for record in records:
        pair = (record["left"], record["right"])
        record["layout"] = pair in layout
        if record["excluded"] is None and not record["layout"]:
            record["excluded"] = "outside_top_k"
    return layout, records


# --------------------------------------------------------------------------- sectors

def _representative(node: str, max_level: int, primary, level) -> str:
    while level[node] > max_level:
        node = primary[node]
    return node


def _sibling_affinity(primary, membership, strong, layout_r) -> dict[tuple[str, str], float]:
    """Affinity of sibling nebulae i, j: for strong D (hub-discounted like R) and for layout R, the weight
    of edges between them over sqrt(T_i T_j), T the weight of all edges leaving each; the mean of the two."""
    out = Counter(a for a, _ in strong)
    sources = {
        "D": [(a, b, 1 / math.log2(1 + out[a])) for a, b in strong],
        "R": [(a, b, v) for (a, b), v in layout_r.items()],
    }
    affinity: dict[tuple[str, str], float] = defaultdict(float)
    for edges in sources.values():
        pair: dict[tuple[str, str], float] = defaultdict(float)
        total: dict[str, float] = defaultdict(float)
        for a, b, w in edges:
            ma, mb = membership[a], membership[b]
            left = [(i, mi) for i, mi in ma.items() if i not in mb]
            right = [(j, mj) for j, mj in mb.items() if j not in ma]
            for i, mi in left:
                total[i] += mi * w
            for j, mj in right:
                total[j] += mj * w
            for i, mi in left:
                for j, mj in right:
                    if primary.get(i) == primary.get(j):
                        pair[(i, j) if i < j else (j, i)] += mi * mj * w
        for (i, j), value in pair.items():
            affinity[(i, j)] += 0.5 * value / math.sqrt(total[i] * total[j])
    return dict(affinity)


def _swap_by_affinity(x: np.ndarray, r: np.ndarray) -> np.ndarray:
    """Reorder siblings over the places they already have: repeatedly swap the two whose exchange most lowers
    sum_ij r_ij * angle_ij, so related siblings end up in neighbouring places while the places stay as they were."""
    x = x.copy()
    for _ in range(4 * len(x)):
        t = np.arccos(np.clip(x @ x.T, -1, 1))
        p = r @ t
        gain = p + p.T - np.diag(p)[:, None] - np.diag(p)[None, :] + 2 * r * t
        np.fill_diagonal(gain, 0)
        i, j = np.unravel_index(np.argmin(gain), gain.shape)
        if gain[i, j] > -1e-9:
            break
        x[[i, j]] = x[[j, i]]
    return x


def _settle(x, a, centre, parent_alpha, self_alpha, pull, config, steps):
    """Adam on the cap centres: stay inside the parent, off its own cap and off each other; R outside pulls."""
    scale = parent_alpha
    lr = config.learning_rate * scale
    pair_alpha = a[:, None] + a[None, :]
    c = None if centre is None else np.array(centre)
    first, second = np.zeros_like(x), np.zeros_like(x)
    b1, b2, eps = 0.9, 0.999, 1e-8
    for step in range(1, steps + 1):
        grad = -config.facing_lambda / scale * pull
        if c is not None:
            d = np.clip(x @ c, -1, 1)
            theta = np.arccos(d)
            towards = -(c[None, :] - d[:, None] * x) / np.maximum(np.sqrt(1 - d * d), 1e-9)[:, None]
            coefficient = config.containment_lambda * 2 / scale * np.maximum(0, (theta + a - parent_alpha) / scale)
            if self_alpha > 0:
                coefficient -= config.overlap_lambda * 2 / scale * np.maximum(0, (a + self_alpha - theta) / scale)
            grad += coefficient[:, None] * towards
        d = np.clip(x @ x.T, -1, 1)
        theta = np.arccos(d)
        coefficient = -config.overlap_lambda * 2 / scale * np.maximum(0, (pair_alpha - theta) / scale)
        np.fill_diagonal(coefficient, 0)
        w = coefficient / np.maximum(np.sqrt(1 - d * d), 1e-9)
        # d theta_ij / d x_i = -(x_j - d_ij x_i) / sin theta_ij
        grad -= w @ x - (w * d).sum(axis=1)[:, None] * x
        grad -= (grad * x).sum(axis=1)[:, None] * x
        first = b1 * first + (1 - b1) * grad
        second = b2 * second + (1 - b2) * grad * grad
        x = x - lr * (first / (1 - b1 ** step)) / (np.sqrt(second / (1 - b2 ** step)) + eps)
        x /= np.linalg.norm(x, axis=1)[:, None]
    return x


def _solve_parent(parent, kids, centre, parent_alpha, self_alpha, alpha, sibling_r, pulls, config):
    """Place one parent's direct children (paper section 28): spread their caps from ID-derived starts, then
    exchange places so related siblings sit side by side, then let the caps settle again."""
    spread = max(parent_alpha - min(alpha[k] for k in kids), parent_alpha * 0.5) if centre is not None else math.pi
    index = {k: i for i, k in enumerate(kids)}
    a = np.array([alpha[k] for k in kids])
    r = np.zeros((len(kids), len(kids)))
    for (i, j), value in sibling_r.items():
        r[index[i], index[j]] = r[index[j], index[i]] = value
    pull = np.zeros((len(kids), 3))
    for k, items in pulls.items():
        for weight, target in items:
            pull[index[k]] += weight * np.array(target)
    x = np.array([_initial_direction(k, centre, spread) for k in kids])
    x = _settle(x, a, centre, parent_alpha, self_alpha, pull, config, config.optimization_steps)
    if r.any() and len(kids) > 2:
        x = _swap_by_affinity(x, r)
        x = _settle(x, a, centre, parent_alpha, self_alpha, pull, config, config.optimization_steps // 2)
    return {k: tuple(float(v) for v in x[index[k]]) for k in kids}


def build_nebula(graph: KnowledgeGraphInput, config: NebulaConfiguration | None = None) -> dict[str, Any]:
    config = config or NebulaConfiguration()
    config.validate()
    ids, shares, primary, children, level, membership, projected = _hierarchy(graph, config)
    depth, depth_source, cycles, strong, earliest, half = compute_depths(graph, config, primary, children, level)
    mass: dict[str, float] = {}
    for node in sorted(ids, key=lambda n: (-level[n], n)):
        mass[node] = 1.0 + sum(mass[c] for c in children.get(node, []))
    layout_r, r_records = _layout_relatedness(graph, config, membership, strong)

    # Sector sizes, top-down.
    alpha: dict[str, float] = {}
    self_alpha: dict[str, float] = {}
    solid = {None: 4 * math.pi}
    fill = (1 - config.sector_reserve) * config.sector_packing
    order = sorted(ids, key=lambda n: (level[n], n))
    for parent in [None] + order:
        kids = children.get(parent, [])
        if not kids:
            continue
        weights = {k: mass[k] ** config.sector_mass_exponent for k in kids}
        own = 0.0 if parent is None else 1.0
        total = own + sum(weights.values())
        if parent is not None:
            self_alpha[parent] = _cap_half_angle(fill * solid[parent] * own / total)
            # Children live in the ring outside the parent's own cap: a cap wider than that ring cannot fit.
            ring = 0.95 * (alpha[parent] - self_alpha[parent]) / 2 if parent in alpha else math.pi
        else:
            ring = math.pi
        for k in kids:
            alpha[k] = min(_cap_half_angle(fill * solid[parent] * weights[k] / total), ring)
            solid[k] = 2 * math.pi * (1 - math.cos(alpha[k]))
    for node in ids:
        self_alpha.setdefault(node, alpha[node])  # a leaf's whole cap is its own

    # Directions, level by level.
    direction: dict[str, Vector] = {}
    affinity = _sibling_affinity(primary, membership, strong, layout_r)
    secondary = {n: {p: s for p, s in shares.get(n, {}).items() if p != primary.get(n)} for n in ids}
    for parent in [None] + order:
        kids = children.get(parent, [])
        if not kids:
            continue
        parent_level = -1 if parent is None else level[parent]
        kid_set = set(kids)
        pulls: dict[str, list[tuple[float, Vector]]] = defaultdict(list)
        for (a, b), value in layout_r.items():
            in_a = [(k, membership[a][k]) for k in membership[a] if k in kid_set]
            in_b = [(k, membership[b][k]) for k in membership[b] if k in kid_set]
            for inside, outside, members in ((a, b, in_a), (b, a, in_b)):
                if parent is not None and parent in membership[outside]:
                    continue
                if any(k in membership[outside] for k in kid_set):
                    continue
                target = direction[_representative(outside, parent_level, primary, level)]
                for i, mi in members:
                    pulls[i].append((mi * value, target))
        for k in kids if parent is not None else ():
            for other, share in secondary[k].items():
                # Only secondary parents outside this nebula pull; ancestors already contain k.
                if other in membership[parent] or parent in membership[other]:
                    continue
                pulls[k].append((share, direction[_representative(other, parent_level, primary, level)]))
        for k in list(pulls):
            total = sum(w for w, _ in pulls[k])
            if total > 1:
                pulls[k] = [(w / total, v) for w, v in pulls[k]]
        sibling_r = {(i, j): min(1.0, v) for (i, j), v in affinity.items() if i in kid_set and j in kid_set}
        centre = None if parent is None else direction[parent]
        parent_alpha = math.pi if parent is None else alpha[parent]
        own_alpha = 0.0 if parent is None else self_alpha[parent]
        direction.update(_solve_parent(parent, kids, centre, parent_alpha, own_alpha, alpha, sibling_r, pulls, config))

    coordinate, radius, band, place = _place_stars(ids, depth, half, direction, self_alpha, shares, layout_r, config)
    connectivity = _connectivity(graph, ids, r_records)
    reduced = _transitive_reduction(strong)
    diagnostics = _diagnostics(ids, primary, children, level, depth, depth_source, alpha, self_alpha, direction,
                               coordinate, layout_r, cycles)
    diagnostics["strongDependencyRadiusViolations"] = sum(1 for a, b in strong if radius[a] >= radius[b])
    diagnostics["placement"] = place
    kinds = graph.metadata.get("nodeKinds", {})
    origins = graph.metadata.get("nodeOrigins", {})  # display only: where a star came from
    fields = {f.id: f for f in graph.fields}
    nodes = []
    for n in order:
        f = fields[n]
        nodes.append({
            "id": n, "name": f.name, "nameZh": f.name_zh, "kind": kinds.get(n), "origin": origins.get(n),
            "description": f.description,
            "level": level[n], "primaryParent": primary.get(n),
            "parents": [{"id": p, "share": round(s, 6)} for p, s in sorted(shares.get(n, {}).items())],
            "childCount": len(children.get(n, [])), "mass": mass[n],
            "depth": depth[n], "earliestDepth": earliest.get(n), "depthSource": depth_source[n], "radius": radius[n],
            "radialBand": [band[n][0], band[n][1]],
            "direction": dict(zip("xyz", direction[n])), "capHalfAngle": alpha[n],
            "selfCapHalfAngle": self_alpha[n],
            "coordinate": dict(zip("xyz", coordinate[n])),
            "connectivityLog": connectivity[n],
        })
    strong_set = set(strong)
    return {
        "schemaVersion": NEBULA_SCHEMA,
        "metadata": {**graph.metadata, "model": "2.0 preview (paper sections 24-28)",
                     "hierarchyShareProjection": {
                         "rule": "Nodes with curated H shares use them. Otherwise 1.0 H values are intensities; where a node's values sum above 1 they are scaled to sum 1 for this preview. Projected values are not reviewed shares.",
                         "curatedShareNodes": sorted(graph.metadata.get("hierarchyShares", {})),
                         "nodes": projected}},
        "configuration": asdict(config),
        "interpretationBoundary": {
            "coordinates": "Direction from H sectors and R; radius r0 + step * depth from strong D, at an ID-derived position inside a band that keeps strong D ordered; R pulls a star inside its own cap and stars without H or R between them keep minimum_separation. Coordinates are not knowledge facts.",
            "depth": "Mean over strong prerequisites of (their depth + step), at least dependency_floor * step outside each, step = 1 / reference layers, scaled to the longest weighted chain; members and unknown sources are placement rules, not measured depth.",
            "relatedness": "Curated R after excluding H-ancestor and strong-D pairs; no specificity correction (no shared-evidence counts available).",
            "emergenceTime": "Metadata only; does not affect positions.",
        },
        "nodes": nodes,
        "H": [{"broader": p, "narrower": n, "share": s, "primary": primary.get(n) == p}
              for n in ids for p, s in sorted(shares.get(n, {}).items())],
        "D": [{"foundation": e.foundation, "dependent": e.dependent, "value": e.value,
               "strong": (e.foundation, e.dependent) in strong_set,
               "displayed": (e.foundation, e.dependent) in reduced}
              for e in sorted(graph.dependencies, key=lambda e: (e.foundation, e.dependent))],
        "R": sorted(r_records, key=lambda r: (r["left"], r["right"])),
        "diagnostics": diagnostics,
    }


def _place_stars(ids, depth, half, direction, self_alpha, shares, layout_r, config):
    """Coordinates from depth and sector direction (paper section 26).

    Radius: x = depth + ID offset inside the star's band, then r0 + step * x; the number of stars does not
    change any radius.
    Direction: R pulls a star toward its related stars, at most relatedness_pull of its own cap. Stars
    with neither H nor R between them that end up closer than minimum_separation push apart, staying
    in their band and own cap.
    """
    index = {n: i for i, n in enumerate(ids)}
    q = np.array([depth[n] for n in ids])
    h = np.array([half[n] for n in ids])
    x = q + h * np.array([_id_rng(n + "#radius").uniform(-1.0, 1.0) for n in ids])
    r0, step = config.radius_base, config.radius_step

    def radius_of(v):
        return r0 + step * v

    lo, hi, r = radius_of(q - h), radius_of(q + h), radius_of(x)
    home = np.array([direction[n] for n in ids])
    cap = np.array([self_alpha[n] for n in ids]) * config.relatedness_pull
    neighbours = np.zeros_like(home)
    for (a, b), value in layout_r.items():
        neighbours[index[a]] += value * home[index[b]]
        neighbours[index[b]] += value * home[index[a]]
    dirs = home.copy()
    has = np.linalg.norm(neighbours, axis=1) > 0
    toward = neighbours[has] / np.linalg.norm(neighbours[has], axis=1)[:, None]
    theta = np.arccos(np.clip((toward * home[has]).sum(1), -1, 1))
    moved = cap[has] * theta / (theta + cap[has] + 1e-12)  # small offsets follow R, large ones saturate softly
    dirs[has] = _rotate_towards(home[has], toward, moved)
    points = dirs * r[:, None]

    allowed = {(index[a], index[b]) for a, b in layout_r}
    allowed |= {(index[p], index[n]) for n, ps in shares.items() for p in ps}
    allowed |= {(b, a) for a, b in allowed}
    d_min = config.minimum_separation
    rounds = 0
    for rounds in range(1, 41 if d_min > 0 else 1):
        pushes = 0
        for start in range(0, len(points), 512):
            block = np.linalg.norm(points[start:start + 512, None, :] - points[None, :, :], axis=2)
            for i, j in zip(*np.nonzero(block < d_min)):
                i += start
                if i >= j or (i, j) in allowed:
                    continue
                v = points[i] - points[j]
                length = float(np.linalg.norm(v))
                v = v / length if length > 1e-12 else _norm(tuple(home[i] - home[j]))
                points[i] += (d_min - length) / 2 * np.asarray(v)
                points[j] -= (d_min - length) / 2 * np.asarray(v)
                pushes += 1
        if not pushes:
            break
        length = np.linalg.norm(points, axis=1)
        unit = points / length[:, None]
        angle = np.arccos(np.clip((unit * home).sum(1), -1, 1))
        over = angle > cap
        unit[over] = _rotate_towards(home[over], unit[over], cap[over])
        points = unit * np.clip(length, lo, hi)[:, None]
    radius = {n: float(np.linalg.norm(points[index[n]])) for n in ids}
    coordinate = {n: tuple(float(v) for v in points[index[n]]) for n in ids}
    band = {n: (float(lo[index[n]]), float(hi[index[n]])) for n in ids}
    return coordinate, radius, band, {"separationRounds": rounds, "extent": r0 + step * float(x.max())}


def _rotate_towards(origin, target, angle):
    """Unit vectors `angle` away from origin along the great circle to target (rows)."""
    side = target - (target * origin).sum(1)[:, None] * origin
    length = np.linalg.norm(side, axis=1)
    side = np.where(length[:, None] > 1e-12, side / np.maximum(length, 1e-12)[:, None], 0.0)
    return np.cos(angle)[:, None] * origin + np.sin(angle)[:, None] * side


def _connectivity(graph, ids, r_records) -> dict[str, float]:
    pair: dict[tuple[str, str], float] = {}
    for record in r_records:
        if record["excluded"] in (None, "outside_top_k"):
            key = (record["left"], record["right"])
            pair[key] = max(pair.get(key, 0.0), record["value"])
    for edge in graph.dependencies:
        key = canonical_pair(edge.foundation, edge.dependent)
        pair[key] = max(pair.get(key, 0.0), edge.value)
    total = {n: 0.0 for n in ids}
    for (a, b), value in pair.items():
        total[a] += value
        total[b] += value
    return {n: math.log1p(total[n]) for n in ids}


def _transitive_reduction(strong: list[tuple[str, str]]) -> set[tuple[str, str]]:
    succ: dict[str, set[str]] = defaultdict(set)
    for a, b in strong:
        succ[a].add(b)
    kept = set()
    for a, b in strong:
        stack = [c for c in succ[a] if c != b]
        seen = set(stack)
        redundant = False
        while stack and not redundant:
            current = stack.pop()
            if current == b:
                redundant = True
                break
            for nxt in succ[current]:
                if nxt not in seen and nxt != a:
                    seen.add(nxt)
                    stack.append(nxt)
        if not redundant:
            kept.add((a, b))
    return kept


def _diagnostics(ids, primary, children, level, depth, depth_source, alpha, self_alpha, direction, coordinate,
                 layout_r, cycles) -> dict[str, Any]:
    containment = 0.0
    overlap = 0.0
    for parent in [None] + ids:
        kids = children.get(parent, [])
        for k in kids:
            if parent is not None:
                containment = max(containment, (_angle(direction[k], direction[parent]) + alpha[k] - alpha[parent]) / alpha[parent])
                overlap = max(overlap, (alpha[k] + self_alpha[parent] - _angle(direction[k], direction[parent])) / (alpha[k] + self_alpha[parent]))
        for i, j in combinations(kids, 2):
            overlap = max(overlap, (alpha[i] + alpha[j] - _angle(direction[i], direction[j])) / (alpha[i] + alpha[j]))
    points = np.array([coordinate[n] for n in ids])
    nearest = []
    for start in range(0, len(points), 512):
        block = np.linalg.norm(points[start:start + 512, None, :] - points[None, :, :], axis=2)
        block[np.arange(len(block)), np.arange(start, start + len(block))] = np.inf
        nearest += block.min(axis=1).tolist()
    points = [tuple(p) for p in points.tolist()]
    extent = max(math.sqrt(_dot(p, p)) for p in points)
    volume = 4 / 3 * math.pi * extent ** 3
    expected = 0.55396 * (volume / len(points)) ** (1 / 3) if len(points) > 1 else math.inf
    degree: dict[str, int] = defaultdict(int)
    for a, b in layout_r:
        degree[a] += 1
        degree[b] += 1
    hubs = {n for n, _ in sorted(degree.items(), key=lambda item: (-item[1], item[0]))[:10]}
    hub_share = sum(1 for a, b in layout_r if a in hubs or b in hubs) / len(layout_r) if layout_r else 0.0
    # Below a members-placed nebula star, shallower members are expected (it sits at the lower quartile).
    shallower = sorted(n for n in ids if primary.get(n) is not None and depth_source[primary[n]] == "prerequisite"
                       and depth[n] < depth[primary[n]])
    finite = all(math.isfinite(v) for p in points for v in p)
    return {
        "coordinateFinite": finite,
        "maxContainmentExcess": max(0.0, containment),
        "maxOverlapRatio": max(0.0, overlap),
        "nearestNeighbourRatio": (sum(nearest) / len(nearest)) / expected if len(points) > 1 else None,
        "minimumPairDistance": min(nearest) if len(points) > 1 else None,
        "extentRadius": extent,
        "layoutRelatednessCount": len(layout_r),
        "topTenRelatednessHubShare": hub_share,
        "depthSources": {s: sum(1 for n in ids if depth_source[n] == s) for s in ("prerequisite", "members", "unknown")},
        "unknownDepthNodes": sorted(n for n in ids if depth_source[n] == "unknown"),
        "childShallowerThanParent": shallower,
        "strongDependencyCycles": cycles,
        "maxDepth": max(depth.values()),
        "levels": max(level.values()) + 1,
    }
