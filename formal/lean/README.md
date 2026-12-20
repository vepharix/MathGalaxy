# Lean 提取器

这里是 Knowledge Galaxy 的 Lean 侧程序：在固定版本的 Lean/mathlib 环境中读取声明的类型与定义或证明体，输出形式引用。引用只是证据，选星、H、D、R 和布局都在 Python 侧完成。

依赖由 `lean-toolchain` 和 `lake-manifest.json` 固定：Lean `v4.36.0-rc2`、Lean 核心提交 `b35cb10cf2ced51a2fd1880cfdbf75c71ab7a35a`、mathlib 提交 `9bb5e306206014ecee5f033738bb5a6a8490d5c9`。`.lake/`、编译产物和提取结果都是本地文件，不提交。首次准备依赖：

```powershell
lake update
lake exe cache get
```

各脚本优先使用 `work/lean/elan/` 下的本地工具链，找不到时使用 PATH 中的 `lean`。脚本只用 `lean -o` 编译本项目的提取文件，复用 mathlib 缓存，不运行 `lake build`。

| 脚本 | Lean 文件 | 输出 | 用途 |
| --- | --- | --- | --- |
| `run-anchor-graph.ps1` | `KnowledgeGalaxy/ExtractAnchorGraph.lean`、`AnchorGraphMain.lean` | `work/g4-anchor-graph.json` | G4 锚点图：先编译名单列出的 Archive 模块，再与整个 Mathlib 一次导入，从每颗星出发广度优先遍历引用，遇到另一颗星的锚点就停下；同时按文档字符串和类型引用数发现候选星。约十分钟、数 GB 内存 |
| `run-proof-cone.ps1` | `KnowledgeGalaxy/ExtractProofCone.lean`、`ProofConeMain.lean` | `work/proof-cone-<id>.json` | 证明路径：每条证明结论的传递引用锥 |
| `run-degree-stats.ps1` | `DegreeStats.lean` | `work/mathlib-degrees.tsv` | 全部 Mathlib 声明的入度、出度和角色标记，不加筛选，用于确定选星规则 |

`run-proof-cone.ps1` 为证明路径层提取传递引用锥。它读取 `data/mathematics/proof-routes/` 下的实验配置，其中包含各条证明结论与额外基准定理的声明名和模块。脚本先把需要的 `Archive.*` 模块用 `lean -R <mathlib>` 编译到被忽略的 `.lake/build/lib/lean/Archive/`，因为 mathlib 缓存不含 Archive；再编译 `ExtractProofCone.lean`，并运行 `ProofConeMain.lean`。提取器从所有目标出发，沿类型与定义/证明体中的常量引用做广度优先闭包，输出模式 `knowledge-galaxy.lean-proof-cone.1`：每个声明的名称、模块和类别，以及扁平的 `源, 使用者, 标志` 三元组（1 为类型引用，2 为值引用，3 为两者）。当前 `proof-route-basic-proofs-v3` 为 31 条证明和 5 个基准定理提取 `work/proof-cone-basic-proofs.json`。旧锥的范围与目标不匹配，需要重新提取。锥只是形式证据，路径的恒星选择与排序在 Python 侧完成。

```powershell
./run-anchor-graph.ps1
./run-proof-cone.ps1 -Experiment data/mathematics/proof-routes/basic-proofs.json
./run-degree-stats.ps1
```

提取成功只说明 Lean 找到了这些声明以及它们的形式引用，不说明“声明引用等于人类学习的前置关系”。早期的 `ExtractDependencies.lean`（按 80 节点映射提取声明依赖，供 D/R 候选聚合与 G3 候选发现使用）已随这两条管线在 2026.12.17 移除。
