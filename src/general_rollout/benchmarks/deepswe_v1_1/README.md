# DeepSWE v1.1

[标准横评 v2](../../../../recipes/general_eval_v2/README.md) · 工具 · 113 题 · 隐藏测试通过率

## 来源与范围

上游为 datacurve-ai/deep-swe。全量评测。仅在有权使用该版本数据的环境准备，使用条件以发布方为准。

从固定 GitHub 归档提取说明、测试与配置，校验各文件和每题镜像。作答与验证都断网，工具为文件操作和 shell。

## 判分

只收集基线到 HEAD 的已提交补丁，未提交的工作区改动不计入。在同版本干净容器应用补丁并运行隐藏测试，测试上限 1,800 秒。

## 入口

从仓库根目录运行 `uv run rollout data verify --recipe general_eval_v2 --dataset deepswe_v1_1`，仅准备本项并核验逐题材料。需要离线导入时参见[单独校验数据](../../../../docs/development.md#单独校验数据)。

[版本清单](source.lock.json) · [准备脚本](prepare.py) · [输入与判分](adapter.py)
