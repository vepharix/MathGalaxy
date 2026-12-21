# 参与

发现名称、证明步骤或页面有误，欢迎提 Issue。请写明星名或证明名、哪里不对，最好附上 mathlib 源码或教材出处。

## 提交改动

1. 较大的改动请先开 Issue 说明想法。
2. 修改后在仓库根目录运行测试，环境设置见 [README](README.md)：

   ```powershell
   python -m unittest discover -s tests
   node --test "tests/*.cjs"
   ```

3. 在 PR 里写明改了什么、依据是什么、哪些没有验证。

PR 通过审阅后，由维护者并入下一次更新，不一定在页面上直接合并；提交会保留你的署名。

## 数据约定

- 知识关系只有层级 H、依赖 D、相关 R 三种，星的位置由它们推出。
- 人工给出的关系值要附出处和理由。
- 没有经过审核的名称、关系和证明步骤标为 `candidate`。
- 改动模型规则时，同时更新[模型论文](docs/model-paper.md)开头的“现行规则总表”和对应章节。

除非另行说明，你提交的内容按本仓库的 [Apache License 2.0](LICENSE) 授权。
