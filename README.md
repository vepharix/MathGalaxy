# Math Galaxy · 数学星图

把 Lean 数学库 mathlib 里的概念和定理画成一片三维星空。选一条证明，它用到的定理会逐步点亮，最后汇到结论。

**[在线查看](https://vepharix.github.io/MathGalaxy/)** · [下载离线版（1.1）](https://github.com/vepharix/MathGalaxy/releases/latest)

[![数学星图](apps/star-map/preview.jpg)](https://vepharix.github.io/MathGalaxy/)

网页用新版 Chrome 或 Edge 打开即可。离线版下载 `MathGalaxy-1.1.zip`，解压整个文件夹，双击里面的 `index.html`，不需要联网或安装。

可以先看这三条证明：

- **根号 2 是无理数**：四步，适合第一次看。
- **狄利克雷定理**：首项与公差（正整数）互素的等差数列中，有无穷多个素数。
- **阿贝尔–鲁菲尼定理**：一般五次方程没有通用的根式求解公式。这条证明给出一个具体的五次多项式，它的根不能用根式表示。

点左下角第二个按钮选择证明，空格播放或暂停，← → 换步，按 `/` 搜索。右侧逐条列出中文推理，并与 Lean 源码摘录对照；点开步骤里的星名，可以看 mathlib 源码。

1.1 有 7,316 颗星、609,855 条关系和 31 条证明，其中 6,970 颗是概念、定理等声明，346 颗代表 mathlib 的目录。星和依赖取自 mathlib；中文名称、说明和证明文字由大模型整理，是没有经过专家审核的候选，发现错误欢迎提 Issue。

Trace the proof that √2 is irrational through Lean’s mathlib. This WebGL map connects mathematical concepts to declarations and lets you compare 31 proof routes. The outlines are candidate interpretations.

## 许可

Copyright 2026 vepharix。本仓库以 [Apache License 2.0](LICENSE) 发布。摘自 mathlib 与 Lean 4 的内容版权归其各自作者，同样按 Apache License 2.0 使用，详见[第三方内容](THIRD_PARTY.md)。

## 更新

- [各版下载与说明](https://github.com/vepharix/MathGalaxy/releases)
- [更新记录](CHANGELOG.md)

## 深入阅读

- [模型论文](docs/model-paper.md)：开头的“现行规则总表”汇总全部现行规则；后文给出推导、取舍理由和历次版本的结果。第 40 节是路线图。
- [证明目录](data/mathematics/proof-routes/basic-proofs.json)：31 条证明的步骤、选择理由与 mathlib 出处。
- [Lean 提取器](formal/lean/README.md)：固定版本的 Lean/mathlib 环境和提取脚本。
- [参与](CONTRIBUTING.md)：报告错误和提交改动。

数据来源：星的英文说明摘自 [mathlib](https://github.com/leanprover-community/mathlib4) 与 [Lean 4](https://github.com/leanprover/lean4)，按 Apache License 2.0 使用，许可证全文附在发行包里。

Math Galaxy 是 Knowledge Galaxy 系列的数学项目，独立维护。系列中的跨学科项目“人类知识星图”另有自己的任务和数据。

以下是开发说明。

## 数据与模型

星体之间的层级 H、依赖 D 和相关性 R 决定三维布局，证明路径叠加在布局上，不改变坐标。当前主线是 G4：从 mathlib 自带的目录和 Lean 引用自动生成 7,316 颗候选星（6,970 颗声明星，346 颗目录星），用模型 2.0 的星云布局放进三维空间，在 `apps/star-map/` 中用 WebGL 查看，并可叠加证明路径。G4 的星、关系和中文名全部是未审核的候选。

## 环境

需要 Python 3.11+ 和 numpy。在 PowerShell 中：

```powershell
# 在数学星图工作区根目录运行
$env:PYTHONPATH = "$PWD\src"
$env:PYTHONIOENCODING = "utf-8"
python -m knowledge_galaxy <命令>
```

系列两个项目的 Python 导入名和发行名目前相同（`knowledge_galaxy`、`knowledge-galaxy`）。同时使用时各建一个虚拟环境，切换项目前重设 `PYTHONPATH`，以免运行到另一个项目的代码。

终端不能直接识别 Python 时，可用 `py -3` 或指定解释器的完整路径。Linux/macOS 可在命令前加 `PYTHONPATH=src`。

固定版本：Lean 工具链 `v4.36.0-rc2`，Lean 核心 [`b35cb10`](https://github.com/leanprover/lean4/tree/b35cb10cf2ced51a2fd1880cfdbf75c71ab7a35a)，mathlib [`9bb5e30`](https://github.com/leanprover-community/mathlib4/tree/9bb5e306206014ecee5f033738bb5a6a8490d5c9)。`work/`、`outputs/`、`formal/lean/.lake/` 和各查看器的数据文件都是本地生成物，不提交。

## G4 星图

```powershell
python -m knowledge_galaxy g4-anchors
./formal/lean/run-anchor-graph.ps1
python -m knowledge_galaxy build-g4
```

1. `g4-anchors` 从 mathlib 的 `overview.yaml`、`undergrad.yaml`、`1000.yaml` 和证明路径补充星 `data/mathematics/proof-route-stars.json` 列出锚点声明，写入 `work/g4-anchors.txt`；文件开头的 `import` 行是 `1000.yaml` 中证明写在 mathlib `Archive/` 里的定理所在的模块。
2. `run-anchor-graph.ps1` 编译这些 Archive 模块，一次导入整个 Mathlib 和它们，从每颗星出发沿 Lean 引用遍历到其他星，写入 `work/g4-anchor-graph.json`。约需十分钟和数 GB 内存。
3. `build-g4` 生成 `outputs/g4-dataset.json`（星、锚点、关系三张表）、`outputs/g4-nebula.json` 和被忽略的 `apps/star-map/g4-data.js`。本机约需 7–8 分钟。页面数据是紧凑格式（约 9.5 MB）：H 由每颗星的归属推出，D、R 按星排序后压缩，坐标保留 4 位小数；两份 JSON 仍是完整数据。当前页面也能读取旧格式的数据，1.0 及更早的页面读不了新格式。

直接双击 `apps/star-map/index.html` 就能查看（用静态服务器打开也可以，会显示载入进度）。选星、H、D、R、深度、半径和方向的规则见模型论文的现行规则总表。中文名来自 agent 草拟的 `data/mathematics/g4-names-zh.tsv`（候选，未审核）。

`./formal/lean/run-degree-stats.ps1` 不加筛选地统计全部 Mathlib 声明的入度、出度和角色标记，写入 `work/mathlib-degrees.tsv`，用于确定选星规则。

### 证明路径

证明路径是叠加在 G4 星图上的注记层，不进入布局，不是第四种关系，也不写回任何关系数据。流程如下：
1. 在固定版本的 Lean 环境中，取每条证明结论的传递引用锥，包括类型引用和定义/证明体引用。
2. 实验配置为每条证明写了几步中文的近似证明步骤，每一步点名它用到的 Lean 声明。程序检查每个声明都在结论的锥里，且步骤顺序不与引用方向矛盾，否则报错。
3. **一级**：步骤点名的声明所在的星加上结论星，直接位于证明主线上；一级之间的连线取可达关系的传递约简。
4. **二级**：每颗一级星的声明在两层之内直接用到的其他星（遇到星即停，与 G4 提取 D 的方式相同），支撑一级星。概念按“锥内使用份额 ÷ 基准平均份额”排序，定理要求在基准中出现不超过一半；每颗一级星最多 3 颗，每条路径最多 30 颗。
5. **三级**：结论引用锥里其余全部 G4 星，沿最短引用路径挂到最近的已显示星上，归入该分支的步骤；每条证明有 5 到 1,942 颗三级星，只表示形式证明牵动的范围。
6. 星取自 G4 的声明锚点。证明路径点名、目录没有列出的有名概念和结果写在 `data/mathematics/proof-route-stars.json`，各附理由，由 `build-g4` 收进星图。辅助引理也收录，所以步骤点名的声明都是星图里的星。

实验配置 `data/mathematics/proof-routes/basic-proofs.json` 固定了 31 条证明，共 134 步，每条都写明选择理由与 mathlib 出处，另有 5 个额外基准定理。阿贝尔–鲁菲尼定理保留 6 步。新增 `dirichlet-primes`（狄利克雷算术级数定理，9 步）和 `fermat-three`（只讲费马大定理的三次方情形，11 步）。这两条证明还用 `part_zh` 给步骤分段，数据中写作 `partZh`，播放时显示当前段名。每步的 `lines` 逐条写推理，可配 Lean 摘录和中文解释。证明步骤由 agent 依据 mathlib 源码撰写，状态为 `candidate`，不是专家审核；“声明在锥里”是从 Lean 环境提取的形式事实，不等于 Lean 检查了步骤文字。

```powershell
./formal/lean/run-proof-cone.ps1 -Experiment data/mathematics/proof-routes/basic-proofs.json

python -m knowledge_galaxy build-proof-route `
  --experiment data/mathematics/proof-routes/basic-proofs.json `
  --cone work/proof-cone-basic-proofs.json `
  --output outputs/proof-routes.json
```

第二条命令读取 `outputs/g4-dataset.json`，并在固定版本的 mathlib 源码（`--source-root`，默认 `formal/lean/.lake/packages/mathlib`）里核对每段 Lean 摘录，找不到或对不上就报错。如果锥的工具链或源码提交与 `manifest.json` 或 G4 数据集不一致，或者锥的范围、目标与实验配置不一致，命令会直接拒绝。命令写出全部路径，并生成被忽略的 `apps/star-map/proof-route-data.js`。其中也带上 `data/mathematics/star-notes-zh.json` 的中文说明：证明点名的 196 个声明各有一两句，状态同为 `candidate`；说明的星 ID 不在星图里时命令报错。

点开一颗星，中文界面先显示中文说明，英文原文在下面。面板里的“复制链接”给出直接打开这颗星的网址；从本机文件或本机服务器打开时，链接只在这台设备上有效。

星图页面读取这份数据，在三维星图上播放证明（`route.js`）。

**画面。**
- 所有星留在原位。一步开始时，这一步的一级星就微微亮起；三级、二级、一级的连线同时慢慢向它延伸，汇入越多它越亮，这一步结束时全亮。
- 连线取出发星的颜色，到达后柔和地亮一下，再落为同色的淡线。
- 每步的时长按文字量决定，1× 时来得及读完；根号 2 约 1 分 20 秒，费马三次方约 7 分钟，速度可在 0.5× 到 8× 之间调。
- 播放完全由时间决定，没有随机量，同一条证明每次播放相同。

**面板与控制。**
- 在底栏“证明”面板里选证明。选定后，全部控制都在这个面板里：上一步、暂停、下一步、重放、俯瞰/跟随、压暗星图、速度、退出证明。
- 右侧是证明步骤。当前一步展开成“人的推理”与“Lean”逐条对照，播到哪一条，哪一条亮起，点一条就跳到那里。点 Lean 那一格展开完整源码，播放随之暂停，收起后继续。每一步列出用到的星，点星名打开 mathlib 固定版本的源码。
- 标题下的进度线可以拖动。分段的证明在标题下显示当前段名。手机上只显示当前一步，Lean 默认收起，点“对照 Lean”打开。
- 退出证明：面板里的“退出证明”、右侧面板右上角的 ×、Esc（依次关闭演示、选中的星、其他面板，最后退出证明）或 X。
- 底栏有缩小、放大和复位（⌂）按钮，手机上只显示复位。
- 巡游（T）在证明播放中也能用，只有移动视角的操作会让它暂停 2.5 秒。

**镜头与配色。**
- 镜头默认固定俯瞰全链。可切换为“跟随”（C 或 `?cam=follow`），沿一级星的点亮顺序从后上方看；拖动或滚轮把镜头交还给你。
- 配色有“按关联”（默认）和“星系色带”两种。星系色带仿天文照片：星云把每种关联色对应到一种真实星云的颜色，恒星用真实恒星的黑体颜色。

**快捷键与网址参数。**

| 按键或参数 | 作用 |
| --- | --- |
| 空格 | 播放或暂停证明，播完再按从头播；没放证明时开关巡游；按住并拖动是平移（P 也可暂停） |
| ←、→ | 上一步、下一步（`[`、`]` 也可以） |
| W A S D、Q E | 平移、转向 |
| +、− | 放大、缩小 |
| R | 复位 |
| F | 全屏 |
| Enter | 飞到选中的星 |
| C | 切换跟随镜头 |
| V | 隐藏界面 |
| X | 退出证明 |
| T、H | 巡游、演示模式 |
| / | 搜索 |
| `?proof=<id>` | 打开即播放这条证明 |
| `?star=<星 ID>` | 打开即选中并飞到这颗星；与 `?proof=` 同时出现时播放证明 |
| `?dim=0` | 不压暗其余的星 |

逻辑深度反映 mathlib 的实现顺序，不是历史时间。领域取 G4 的顶层目录，G4 的关系仍全部是候选，不是经过审核的 H。

## 回归数据：150 领域与 80 节点数学切片

仓库保留两套人工策展数据，用来回归检查图引擎和查看器，不再是数据扩展方向。其中的 H、D、R 都附有出处，是策展假设，不是客观测量或专家共识。

- `data/fields.json`、`data/relations.json`：150 个跨学科领域。
- `data/mathematics/`：80 个数学节点及其 Lean 映射。`manifest.json` 固定源码版本，`declarations.json` 保存声明、源码路径、Git blob SHA 与行号，`nodes.json` 保存节点的定义范围，`mappings.json` 保存带角色和条件的多对多映射，`assertions.json` 保存 H/D/R 判断。映射的审核状态不等于 Lean 形式验证。

```powershell
python -m knowledge_galaxy build                    # 150 领域，模型 1.0 布局
python -m knowledge_galaxy build-math               # 80 节点，模型 1.0 布局，另存 outputs/math-galaxy.json
python -m knowledge_galaxy audit-math --snapshot outputs/math-galaxy.json
python -m knowledge_galaxy assess-math --steps 600  # 三个种子的布局稳定性
python -m knowledge_galaxy build-math-nebula        # 80 节点，模型 2.0 星云布局
python -m knowledge_galaxy prepare-math-sources --destination work/formal-sources
python -m knowledge_galaxy validate-math --source-root work/formal-sources
```

- `build` 与 `build-math` 写入 `apps/early/diagnostic/galaxy-data.js`。直接打开 `apps/early/diagnostic/index.html` 可以旋转、平移、缩放，分别显示 D、R 和 H 色彩家族，搜索中英文名和稳定 ID，查看选中节点的坐标、深度、半径、连接度和形式证据。`apps/early/webgl/` 是读取同一份数据的 WebGL 渲染原型，`?benchmark=20000` 显示两万颗合成星的性能测试。
- `audit-math` 报告映射覆盖、R 未评估对、关系连通分量、缺少 D 的节点、直接 D 的旁路与深度残差，并检查布局快照是否与当前输入一致；它不自动补边或调参。`assess-math` 对三个种子各跑 600 步，比较旋转/镜像不变的距离和五近邻集合；这是固定预算的探索，不是收敛证明。
- `build-math-nebula` 写入 `apps/star-map/nebula-data.js`，用 `apps/star-map/index.html?data=nebula` 查看。
- `prepare-math-sources` 只下载映射引用到的 58 个固定版本源码文件；`validate-math --source-root` 离线核对完整源文件的 Git blob SHA 和声明摘录。这不安装或运行 Lean，不能写成 Lean 编译或语义已获形式验证。

G2 固定发布、G3 声明邻域候选发现和 Lean 声明依赖聚合 D/R 候选这三条早期管线已被 G4 取代，代码在 2026.12.17 的整理中移除，实验结果保留在模型论文第 13–22 节中。

## 版本与命名

| 名称 | 含义 |
| --- | --- |
| `v1.0` 一类的标签 | 稳定版，对应一个发布页和 `MathGalaxy-<版本号>.zip`，发布后不改动 |
| `g4-vN` | 星图数据的内部快照编号；1.0 使用第十五版，1.1 使用第十六版 |
| `main` | 最近公开的源码，可能比稳定版新 |

Source code 压缩包只有源码，不含星图数据，不能直接打开；要看星图请下载发行包。

## 检查

每次修改后运行前两条，约 7 秒：

```powershell
python -m unittest discover -s tests
node --test "tests/*.cjs"
```

单元测试覆盖关系方向、H 环校验、层级传递、Scope、依赖深度、R 距离、D/R 职责隔离、连接度、固定种子复现、星云布局不变量、G4 选星与名称、证明路径和映射校验，并用小步数在真实数据上跑通 `build`、`build-math`、审计和 80 节点星云布局；Node 测试覆盖各查看器中不依赖浏览器的逻辑。

按改动范围再加：

| 改动 | 再运行 | 耗时 |
| --- | --- | --- |
| G4 选星、名称、星云布局（`catalog_galaxy.py`、`nebula.py`）或要生成新的可查看版本 | `build-g4` | 约 7–8 分钟 |
| `data/mathematics/` 的声明、映射或源码定位 | `validate-math --source-root work/formal-sources` | 约 1 秒 |
| 80 节点数学切片的节点或关系 | `audit-math`，再 `assess-math` | 约 1 秒、15 秒 |

`build`、`build-math` 和 `build-math-nebula` 的完整步数运行只用来更新查看器数据（分别约 100、30、1.5 秒），不再作为每次修改的检查。

## 目录

```text
data/
  fields.json, relations.json    150 领域回归数据
  mathematics/                   80 节点数学切片、G4 中文名、证明路径配置与补充星
docs/
  model-paper.md                 模型论文（开头是现行规则总表）
src/knowledge_galaxy/
  domain/                        ResearchField、H、D、R 输入类型与校验
  graph_engine/                  模型 1.0 布局（build.py 等）与模型 2.0 星云布局（nebula.py）
  alignment/                     数学映射层、审计、G4 目录星图（catalog_galaxy.py）与证明路径
  export.py                      1.0 快照与诊断页面数据
  cli.py                         命令行入口
apps/
  star-map/                      数学星图：G4 与 2.0 星云的 WebGL 页面；route.js 播放证明
  early/                         早期页面：diagnostic/ 是 1.0 布局的三维诊断页，webgl/ 是发光画法的原型
formal/lean/                      固定版本 Lean 提取器：G4 锚点图、证明锥、度数统计
tests/                            Python 与 Node 测试
```
