# 标准横评 v2

[基准目录](../../README.md#基准目录) · [协议](recipe.json) · [题集对照](inventory.json) · [构建凭证](builds/)

11 项共 2,679 题，其中 2,163 题闭卷、516 题在隔离的内层容器中运行。每题一次正式作答。配方顺序固定，单项或部分运行仅报告所选范围。

| 模式 | 上下文 | 最大输出 | 压缩预留 | 工具 |
|---|---:|---:|---:|---|
| 闭卷，两种 Harness | 400,000 | 262,144 | 各自构建值 | 禁用 |
| AbraLite 内层容器 | 360,000 | 65,536 | 32,768 | 按基准限定，断网 |
| AbraNext 内层容器 | 320,000 | 65,536 | 16,384 | 按基准限定，断网 |

默认使用 [AbraLite](builds/abralite.json)。可显式选择 [AbraNext](builds/abranext.json)。两者各自锁定源码提交和外层镜像，内层镜像相同。Lite 沿用默认开启的会话记忆，DeepSWE v1.1 和 OfficeQA Pro v1 的读写工具允许使用记忆。闭卷和仅使用 Guest 工具的任务没有相应读写权限。

思考等级 max，温度与 top_p 均为 1，单题作答超时 10,800 秒。模型档案不得扩大工具题输出预算。需要模型裁判的四项使用 DeepSeek V4.1 Flash 1214，minimal、温度 0、输出上限 32,768。各项与上游的抽样、提示、工具和判分差异见各基准目录。

MMMU-Pro Vision-only、AutomationBench v1.0.6、BrowseComp-Plus 分别按学科、业务领域和全局分层，以种子 20261208 分项无放回抽样。其余取固定版本全量。先校验来源与子集，再按最终题序校验逐题材料。

| 对照 | SHA-256 |
|---|---|
| 题单 | `37f26fc1d947d740b287a4b57312c3ff6deed44bfa7804f2d13a67addabb0a1d` |
| 题序 | `e5e456bdab9cc2033f13b7fc7d7181b696ee516952a32d56358ae28fc327c029` |
| 材料 | `2b5d111d86f5eac1eba89c4cac19aa6e365adb2b4cd714bbcd966feda34ad362` |
