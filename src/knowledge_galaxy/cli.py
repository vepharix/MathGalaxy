from __future__ import annotations

import argparse
import json
import math
import sys
from dataclasses import replace
from pathlib import Path

from .alignment import load_math_dataset, to_graph_input
from .alignment.proof_route import (
    build_proof_routes,
    load_experiment,
    load_galaxy,
    load_proof_cone,
    load_star_notes,
    load_supplement,
    routes_to_viewer_script,
)
from .alignment.adapter import alignment_report
from .alignment.export import alignment_to_dict
from .alignment.audit import audit_math_dataset
from .alignment.assessment import assess_layout_stability, assess_radius_scale_tradeoffs
from .alignment.sources import prepare_source_files
from .alignment.validation import verify_source_files
from .domain.io import load_knowledge_graph
from .export import snapshot_to_dict, write_diagnostic_data
from .graph_engine.build import build_graph
from .graph_engine.models import GraphConfiguration
from .graph_engine.nebula import NebulaConfiguration, build_nebula
from .alignment.catalog_galaxy import anchor_list, archive_modules, build_catalog_galaxy, load_anchor_graph


DEFAULT_FIELDS = Path("data/fields.json")
DEFAULT_RELATIONS = Path("data/relations.json")
DEFAULT_VIEWER_DATA = Path("apps/early/diagnostic/galaxy-data.js")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="knowledge-galaxy",
        description="Knowledge Galaxy ResearchField 图构建与三维诊断",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    build = subparsers.add_parser("build", help="构建当前知识图和三维诊断输出")
    build.add_argument("--fields", type=Path, default=DEFAULT_FIELDS)
    build.add_argument("--relations", type=Path, default=DEFAULT_RELATIONS)
    build.add_argument("--viewer-data", type=Path, default=DEFAULT_VIEWER_DATA)
    validate_math = subparsers.add_parser("validate-math", help="校验数学概念与 Lean 映射，不运行布局")
    validate_math.add_argument("--dataset", type=Path, default=Path("data/mathematics"))
    validate_math.add_argument("--source-root", type=Path, help="可选：与固定提交一致的 mathlib 本地源码，用于逐字节核对")
    validate_math.add_argument("--report", type=Path, help="可选：保存 JSON 校验报告")
    build_math = subparsers.add_parser("build-math", help="把策展数学关系适配至图引擎和诊断页面")
    build_math.add_argument("--dataset", type=Path, default=Path("data/mathematics"))
    build_math.add_argument("--viewer-data", type=Path, default=DEFAULT_VIEWER_DATA)
    build_math.add_argument("--snapshot", type=Path, default=Path("outputs/math-galaxy.json"))
    build_math.add_argument("--steps", type=int, default=3500, help="优化步数；小预算只用于诊断")
    build_math.add_argument("--radius-scale", type=float, default=1.0, help="相对于原径向跨度的比例；默认 1，受控对照可用 0.5")
    audit_math = subparsers.add_parser("audit-math", help="检查证据覆盖、关系分量、依赖冲突与可选布局结果")
    audit_math.add_argument("--dataset", type=Path, default=Path("data/mathematics"))
    audit_math.add_argument("--snapshot", type=Path, help="可选：当前图输入对应的数学布局 JSON")
    audit_math.add_argument("--report", type=Path, default=Path("outputs/math-audit.json"))
    assess_math = subparsers.add_parser("assess-math", help="用固定预算比较不同随机种子的布局敏感性")
    assess_math.add_argument("--dataset", type=Path, default=Path("data/mathematics"))
    assess_math.add_argument("--seeds", type=int, nargs="+", default=[20260816, 42, 7])
    assess_math.add_argument("--steps", type=int, default=600)
    assessment_mode = assess_math.add_mutually_exclusive_group()
    assessment_mode.add_argument("--radius-scales", type=float, nargs="+", help="可选：用一个种子比较径向跨度，替代多种子检查")
    assessment_mode.add_argument("--radius-scale", type=float, default=1.0, help="多种子检查使用的径向跨度比例")
    assess_math.add_argument("--report", type=Path)
    prepare_math = subparsers.add_parser("prepare-math-sources", help="并行准备映射所引用的固定版本源码并核对哈希")
    prepare_math.add_argument("--dataset", type=Path, default=Path("data/mathematics"))
    prepare_math.add_argument("--destination", type=Path, default=Path("work/formal-sources"))
    proof_route = subparsers.add_parser("build-proof-route", help="把 Lean 证明依赖锥聚合为 G4 星图上的证明路径注记")
    proof_route.add_argument("--dataset", type=Path, default=Path("data/mathematics"), help="用于核对固定版本的数学清单")
    proof_route.add_argument("--experiment", type=Path, required=True, help="证明路径实验配置：各条证明与额外基准定理")
    proof_route.add_argument("--cone", type=Path, required=True, help="run-proof-cone.ps1 生成的依赖锥 JSON")
    proof_route.add_argument("--source-root", type=Path, default=Path("formal/lean/.lake/packages/mathlib"),
                             help="固定版本 mathlib 源码根目录，用于核对证明摘录")
    proof_route.add_argument("--galaxy", type=Path, default=Path("outputs/g4-dataset.json"), help="G4 星图数据集")
    proof_route.add_argument("--stars", type=Path, default=Path("data/mathematics/proof-route-stars.json"))
    proof_route.add_argument("--star-notes", type=Path, default=Path("data/mathematics/star-notes-zh.json"))
    proof_route.add_argument("--output", type=Path, default=Path("outputs/proof-routes.json"))
    proof_route.add_argument("--viewer-data", type=Path, default=Path("apps/star-map/proof-route-data.js"))
    nebula = subparsers.add_parser("build-math-nebula", help="模型 2.0 预览：H 扇区、D 绝对半径、R 方向；不替代默认构建")
    nebula.add_argument("--dataset", type=Path, default=Path("data/mathematics"))
    nebula.add_argument("--snapshot", type=Path, default=Path("outputs/math-nebula.json"))
    nebula.add_argument("--viewer-data", type=Path, default=Path("apps/star-map/nebula-data.js"))
    nebula.add_argument("--steps", type=int, default=600, help="每个上级的局部优化步数")
    g4_anchors = subparsers.add_parser("g4-anchors", help="G4：列出 mathlib 目录与 1000.yaml 中的锚点声明")
    g4_anchors.add_argument("--mathlib-docs", type=Path, default=Path("formal/lean/.lake/packages/mathlib/docs"))
    g4_anchors.add_argument("--output", type=Path, default=Path("work/g4-anchors.txt"))
    g4 = subparsers.add_parser("build-g4", help="G4：由 mathlib 目录与 Lean 锚点图生成候选星图，并跑 2.0 布局")
    g4.add_argument("--mathlib-docs", type=Path, default=Path("formal/lean/.lake/packages/mathlib/docs"))
    g4.add_argument("--anchor-graph", type=Path, default=Path("work/g4-anchor-graph.json"))
    g4.add_argument("--dataset", type=Path, default=Path("outputs/g4-dataset.json"))
    g4.add_argument("--snapshot", type=Path, default=Path("outputs/g4-nebula.json"))
    g4.add_argument("--viewer-data", type=Path, default=Path("apps/star-map/g4-data.js"))
    g4.add_argument("--steps", type=int, default=600)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "validate-math":
            dataset = load_math_dataset(args.dataset)
            report = alignment_report(dataset)
            report["knowledgeAudit"] = audit_math_dataset(dataset)
            report["sourceDeclarationsVerified"] = verify_source_files(dataset, args.source_root) if args.source_root else None
            if args.report:
                _write_json(args.report, report)
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return 0
        if args.command == "prepare-math-sources":
            report = prepare_source_files(load_math_dataset(args.dataset), args.destination)
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return 0
        if args.command == "build-proof-route":
            dataset = load_math_dataset(args.dataset)
            experiment = load_experiment(args.experiment)
            cone = load_proof_cone(args.cone, dataset)
            galaxy = load_galaxy(args.galaxy)
            notes = load_star_notes(args.star_notes, galaxy)
            routes = build_proof_routes(cone, experiment, galaxy, load_supplement(args.stars), source_root=args.source_root)
            routes["descriptionsZh"] = notes
            _write_json(args.output, routes)
            args.viewer_data.parent.mkdir(parents=True, exist_ok=True)
            args.viewer_data.write_text(routes_to_viewer_script(routes), encoding="utf-8")
            summary = "；".join(
                f"{route.get('titleZh') or route['title']} {len(route['proofSteps'])} 步/一级 {sum(n['level'] == 1 for n in route['nodes'])}/二级 {sum(n['level'] == 2 for n in route['nodes'])}"
                for route in routes["routes"]
            )
            print(f"证明路径已保存：{args.output}；共 {len(routes['routes'])} 条（{summary}）；不进入布局")
            return 0
        if args.command == "g4-anchors":
            names = anchor_list(args.mathlib_docs)
            modules = archive_modules(args.mathlib_docs, names)
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text("".join(f"import {m}\n" for m in modules) + "\n".join(names) + "\n", encoding="utf-8")
            print(f"G4 锚点已保存：{args.output}；{len(names)} 个声明，另需导入 {len(modules)} 个 Archive 模块；"
                  "下一步运行 formal/lean/run-anchor-graph.ps1")
            return 0
        if args.command in {"build-math-nebula", "build-g4"}:
            if args.steps < 0:
                raise ValueError("optimization steps must be non-negative")
            if args.command == "build-g4":
                graph, dataset = build_catalog_galaxy(args.mathlib_docs, load_anchor_graph(args.anchor_graph))
                _write_json(args.dataset, dataset)
            else:
                graph = to_graph_input(load_math_dataset(args.dataset))
            result = build_nebula(graph, NebulaConfiguration(optimization_steps=args.steps))
            _write_json(args.snapshot, result)
            args.viewer_data.parent.mkdir(parents=True, exist_ok=True)
            args.viewer_data.write_text(
                "window.KNOWLEDGE_GALAXY_NEBULA = " + json.dumps(_viewer_payload(result), ensure_ascii=False, allow_nan=False, separators=(",", ":")) + ";\n",
                encoding="utf-8",
            )
            diagnostics = result["diagnostics"]
            print(
                f"星云预览已保存：{args.snapshot}；{len(result['nodes'])} 个知识点，最大深度 {diagnostics['maxDepth']}，"
                f"深度未知 {diagnostics['depthSources']['unknown']} 个，最近邻比值 {diagnostics['nearestNeighbourRatio']:.2f}；"
                f"请打开 apps/star-map/index.html" + ("" if args.command == "build-g4" else "?data=nebula")
            )
            return 0
        if args.command in {"audit-math", "assess-math"}:
            dataset = load_math_dataset(args.dataset)
            if args.command == "audit-math":
                snapshot_payload = json.loads(args.snapshot.read_text(encoding="utf-8")) if args.snapshot else None
                report = audit_math_dataset(dataset, snapshot_payload)
            else:
                if args.radius_scales:
                    report = assess_radius_scale_tradeoffs(dataset, tuple(args.radius_scales), args.steps, args.seeds[0])
                else:
                    report = assess_layout_stability(dataset, tuple(args.seeds), args.steps, args.radius_scale)
            report_path = args.report or Path("outputs/math-radius-tradeoffs.json" if args.radius_scales else "outputs/math-stability.json")
            _write_json(report_path, report)
            print(f"数学检查报告已保存：{report_path}")
            return 0
        if args.command == "build-math":
            if args.steps <= 0 or not math.isfinite(args.radius_scale) or args.radius_scale <= 0:
                raise ValueError("optimization steps and radius scale must be positive and finite")
            dataset = load_math_dataset(args.dataset)
            graph = to_graph_input(dataset)
        else:
            graph = load_knowledge_graph(args.fields, args.relations)
        if args.command == "build-math":
            config = GraphConfiguration(optimization_steps=args.steps)
            config = replace(config, radius_max=config.radius_min + (config.radius_max - config.radius_min) * args.radius_scale)
            snapshot = build_graph(graph, config)
        else:
            snapshot = build_graph(graph)
        result = snapshot_to_dict(snapshot)
        if args.command == "build-math":
            result["formalAlignment"] = alignment_to_dict(dataset)
            result["knowledgeAudit"] = audit_math_dataset(dataset, result)
        write_diagnostic_data(args.viewer_data, result)
        if args.command == "build-math":
            _write_json(args.snapshot, result)
        print(
            f"Knowledge Galaxy 图构建完成：{len(result['nodes'])} 个节点；"
            f"诊断数据：{args.viewer_data}；请打开 apps/early/diagnostic/index.html"
        )
        return 0
    except (ValueError, OSError, json.JSONDecodeError) as error:
        print(f"错误：{error}", file=sys.stderr)
        return 2


def _viewer_payload(result: dict) -> dict:
    """What the star map page reads, without what it can work out or finds twice; the snapshot keeps everything.

    H follows from the parents of the nodes, and kinds, origins and shares are on the nodes themselves.
    Coordinates are rounded to 4 decimals, far below a pixel; mass ranks the stars and stays exact.
    """
    nodes = result["nodes"]
    order = sorted(range(len(nodes)), key=lambda i: nodes[i]["id"])
    rank = {nodes[i]["id"]: k for k, i in enumerate(order)}

    def pack(relations) -> dict:
        # Sorted by both ends in id order: relations per first end, steps between the second ends, value * 4 + flags.
        counts, gaps, codes, last = [0] * len(nodes), [], [], (None, 0)
        for a, b, value, flags in sorted((rank[a], rank[b], value, flags) for a, b, value, flags in relations):
            counts[a] += 1
            gaps.append(b - (last[1] if last[0] == a else 0))
            codes.append(value * 4 + flags)
            last = (a, b)
        return {"counts": counts, "gaps": gaps, "codes": codes}

    links = {
        "order": order,
        "D": pack((d["foundation"], d["dependent"], round(d["value"] * 100), int(d["strong"]) | 2 * int(d["displayed"])) for d in result["D"]),
        "R": pack((r["left"], r["right"], round(r["value"] * 1000), int(bool(r["excluded"])) | 2 * int(bool(r["layout"]))) for r in result["R"]),
    }
    metadata = {k: v for k, v in result["metadata"].items() if k not in ("nodeKinds", "nodeOrigins", "hierarchyShares")}
    return {**{k: v for k, v in result.items() if k not in ("D", "R", "H")}, "metadata": metadata, "links": links,
            "nodes": [{k: v if k == "mass" else _rounded(v, 4 if k in ("coordinate", "direction") else 6) for k, v in n.items()} for n in nodes]}


def _rounded(value, digits: int):
    if isinstance(value, float):
        return round(value, digits)
    if isinstance(value, dict):
        return {k: _rounded(v, digits) for k, v in value.items()}
    return [_rounded(v, digits) for v in value] if isinstance(value, (list, tuple)) else value


def _write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
