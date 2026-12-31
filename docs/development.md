# 新增基准与维护评测协议

[首页](../README.md) · [标准横评 v2](../recipes/general_eval_v2/README.md)

## 代码边界

评测分支只保留独立评测。完整功能在 `main` 维护。沿用 `uv run rollout` 和现有目录，按职责放置功能。

| 位置 | 职责 |
|---|---|
| [cli.py](../src/general_rollout/cli.py)、[config.py](../src/general_rollout/config.py)、[paths.py](../src/general_rollout/paths.py) | 解析显式运行参数、私有配置、权限和工作路径 |
| [abra/](../src/general_rollout/abra/) | 复用原生登录，绑定模型和裁判，处理 Harness 请求、AgenticFS 采集和参数核验。镜像维护按需读取凭据 |
| [data/](../src/general_rollout/data/) | 按配方加载基准，校验下载、隔离环境、题序和材料 |
| [engine/](../src/general_rollout/engine/) | 编排批次、并发与额度，按固定 UUID 派发，通过账本续跑、归档、复判和封存 |
| [grading/](../src/general_rollout/grading/) | 共享数学判分、隔离校验器、裁判请求和轨迹复核 |
| [reporting/](../src/general_rollout/reporting/) | 读取封存裁决，按固定分母汇总得分、用量与缺测，离线生成报告 |

`init` 只在配置缺失时创建文件。`setup` 只读已有配置，缺项或主机指纹未受信时直接报错。服务配置遵循[原生模型格式](models.md)。作答按 `--provider` 和 `--model` 联合定位，ID 在各服务内唯一。配方在 `judge` 中锁定裁判的原始模型 ID 和服务地址摘要。启动时解析对应 provider，与同一服务上的作答模型共享额度。批次只冻结非敏感的任务标识和摘要。凭据只在实际调用时交给对应服务，独立验证使用离线配置。

`run` 从命令行读取作答并发 `--slots`。选中的适配器提供 `judge_payload` 时须传 `--judge-slots`，提供 `verification` 时须传 `--verification-slots`。调度器、裁判线程池和服务预算共用同一份批次参数。`resume` 读取原批次记录。归档复判只解析已有裁判记录。

## 新增基准

在 [benchmarks/](../src/general_rollout/benchmarks/) 下按基准 ID 新建 Python 包并登记配方。沿用现有判分方式时，无需改 CLI、调度器、Harness 或报告模板。

基准 ID 取完整官方名称，保留官方版本号、年份和区分子集的名称。未发布版本号时不补版本。统一用 [benchmark_id](../src/general_rollout/benchmarks/__init__.py) 计算 `re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")`，不缩写、不拆驼峰。比如 `AutomationBench v1.0.6` 对应 `automationbench_v1_0_6`，`MMMU-Pro Vision-only` 对应 `mmmu_pro_vision_only`。包名、配方键和 `--dataset` 必须相同。

各版本独立建包并锁定来源。使用 `fetch.raw` 下载到 `.data/raw/<基准 ID>/`，适配器的 `src` 指向同一目录。保留题号和上游文件名。仅改基准 ID 时，重新计算题单与题序摘要，逐项核对材料摘要不变。历史报告保留封存时的 ID，目录变更后按逐题材料摘要唯一定位报告元数据和计分规则。

| 文件 | 接入约定 |
|---|---|
| `__init__.py` | 声明报告的 `title` 和 `ability`。需要时用 `metric`、`secondary` 标注主指标和补充指标，参考 [OfficeQA Pro v1](../src/general_rollout/benchmarks/officeqa_pro_v1/__init__.py) |
| `README.md`、`source.lock.json` | 说明来源、授权、选题和评分口径，锁定上游版本、文件摘要及工具镜像 |
| `prepare.py` | `prepare(fetch, lock, info)` 使用 [Fetch](../src/general_rollout/data/fetch.py) 获取并校验材料，返回稳定、唯一的题号列表。仅镜像构建需要的额外材料由 `runtime(fetch, lock)` 准备 |
| `adapter.py` | `prepare(src, lock, wanted)` 依次产出 `(题号, (可见文件, 任务描述, 参考材料字节))`，遵守指定子集。闭卷可用 [material.local](../src/general_rollout/benchmarks/material.py)，工具题声明 `backend = "dind"`、工具、网络和镜像 |
| `runtime/` 或 `validator.py` | 仅在需要专用依赖或官方校验器时加入。依赖及上游实现必须锁定版本 |

按需实现下面一种判分方式。主指标为 `score`，二值取 0 或 1。返回可汇总的 `label`。非二值或多指标由 `metrics` 声明，连续值还需实现 `valid_metric`。

- 闭卷判分使用 `score_answer`。共享数学判分参考 [Apex 2025](../src/general_rollout/benchmarks/apex_2025/)。隔离官方判分参考 [IFBench](../src/general_rollout/benchmarks/ifbench/)，将文件摘要写入同目录的 `validator.lock.json`。
- 模型裁判由 `judge_payload` 和 `verdict` 定义请求与解析，参考 [AA-Omniscience Public v1.1](../src/general_rollout/benchmarks/aa_omniscience_public_v1_1/)。裁判调用、重试和证据重放由框架管理。
- 工具产物判分使用 `grade`，参考 [OfficeQA Pro v1](../src/general_rollout/benchmarks/officeqa_pro_v1/)。独立测试按 [DeepSWE v1.1](../src/general_rollout/benchmarks/deepswe_v1_1/) 的验证输入和结果解析接口接入，隐藏测试只交给验证阶段。

专用 Python 环境在基准的准备阶段调用 [environment](../src/general_rollout/data/environments.py)，参考 [AutomationBench v1.0.6](../src/general_rollout/benchmarks/automationbench_v1_0_6/)。需要运行预检时在适配器提供 `check_runtime()`，返回非敏感检查结果。失败直接抛错。多个基准复用同一检查函数时只检查一次。

## 配方版本

改动题集、请求协议、工具或评分规则时，在 [recipes/](../recipes/) 下新增版本，保留原版本的定义。按[配方加载器](../src/general_rollout/data/recipe.py)核对以下文件。

| 文件 | 维护内容 |
|---|---|
| `recipe.json` | 基准顺序、图像输入要求、构建摘要、模型请求参数、工具和裁判约束、超时 |
| `inventory.json` | 发布版本、抽样规则、样本数、来源锁及题单、顺序、材料摘要 |
| `builds/<repo>.json` | 经过验证的 Harness 提交、运行镜像摘要和构建凭证 |

### Harness 构建

`setup` 和 `data` 只选择配方，不加载 Harness 构建。`run` 在派发前核对所选 Harness 的构建、镜像和请求参数。`run` 与 `images` 都须显式传入 `--recipe` 和 `--repo`，可选的 `--commit` 须匹配该组合的锁定提交。

使用原生 Abra 验证对应仓库的 40 位小写提交和 Linux amd64 外层镜像。记录已核验作答的 Run、Session、Task 和镜像摘要。核对真实工具题回执的 `runtime.contextWindow`、`runtime.maxTokens` 和 `compaction.reserveTokens`。将实测值记入构建凭证，Lite 使用 `lite_defaults`，Next 使用 `tool_limits`，两者都须与配方的 `tool_limits` 一致。将凭证原始字节的 SHA-256 写入新配方 `builds` 下对应的仓库名。评测只复用已验证构建，无需本地检出 Harness。

提交请求在 [Abra 适配层](../src/general_rollout/abra/abra.py)指定顶层 `repo` 和 `commit`。只有 Next 设置 `disable-dag-filter` 和图片模型环境变量。Lite 工具题继承构建预算并保留原生记忆开关。采集与复判共用[运行时校验](../src/general_rollout/abra/audit.py)。适配器只描述任务、数据、工具和判分规则。

在 `recipe.json` 的 `order` 中登记基准，含图题也登记到 `image_inputs`。在 `inventory.json` 的 `sources`、`public`、`datasets` 中分别记录来源、选题依据、计数与摘要。独立核对题单、题序和材料后再锁定全套摘要。变更镜像后重新核对工具行为和材料摘要。`data prepare --recipe "$RECIPE" --runtime` 可额外获取工具语料和索引。

## 镜像维护

`uv run rollout images --recipe general_eval_v2 --repo abralite` 从配方和各项来源锁生成去重的 `仓库/路径@sha256:摘要` 清单，保存在 `.local/images/`。生成清单无需凭据。只有访问仓库的维护命令需要在 `.private/config.yaml` 的 `registry` 中填写 ACR 实例 `instance`、`access_key_id` 和 `access_key_secret`。

```bash
uv sync --locked --extra registry
uv run rollout images --recipe general_eval_v2 --repo abralite --check
uv run rollout images --recipe general_eval_v2 --repo abranext --check
uv run rollout images --recipe general_eval_v2 --repo abralite --inspect
```

`--check` 通过 SSH 使用分析机已有的 crane 读取原始清单，逐项计算 SHA-256。分析机只接收短期仓库授权，凭据文件放在内存目录并随进程清理。也可以在具备仓库访问权限的本机使用 `--inspect`。两种核验都比对外层镜像的源码提交标签和 Linux amd64 架构。本机核验与同步需要 skopeo，同步还需支持 `copy --preserve-digests`。仓库临时授权只供目标端使用。来源私有时先为 skopeo 配置来源读取权限。

### 同步一个镜像

1. 确认来源版本、许可证、架构和原始清单摘要。DeepSWE v1.1 的来源在各题来源锁的 `source`。自建运行镜像应先构建并验证，再按锁定摘要同步。
2. 在新配方的来源锁或 `builds/<repo>.json` 写入目标仓库和摘要。对应更新 `inventory.json` 的 `source_lock` 或 `recipe.json` 的 `builds` 项，使用相应文件原始字节的 SHA-256。检查 `images --recipe "$RECIPE" --repo "$REPO"` 输出。
3. 指定来源完整地址、配方名、Harness 和清单中的一条目标地址。下列命令会写入仓库。多架构来源选取唯一的 Linux amd64 清单。先核对来源摘要和已有标签，仅复制缺失的摘要，使用摘要派生的标签，再回读目标原始清单。

```bash
uv run rollout images --recipe "$RECIPE" --repo "$REPO" --sync "$SOURCE" "$TARGET"
uv run rollout images --recipe "$RECIPE" --repo "$REPO" --inspect
```

## 会话归档

平台请求复用 Abra CLI 的服务地址和登录状态。采集时在分析机 `~/MOUNTS.txt` 列出的 Sessions 挂载中按 Session ID 唯一定位目录。通过 SSH 临时执行只读 Python，按 Run、Session、Task 和执行 ID 核对会话日志、事件、工具产物及 UID/GID。原轨保留在 AgenticFS，批次保存索引、摘要及判分所需文件。采集失败按原账本续读。数学判分环境由本机 `setup` 管理。复判使用原有裁判记录和独立测试输出。

## 检查

在新检出中运行合成测试。将下面的配方名和基准 ID 换成待检查版本，分别核对单项和全套，再用本地缓存复验。所有命令均不提交作答。

```bash
uv sync --locked
uv run python -B -m unittest discover -s tests
uv run rollout data verify --recipe general_eval_v2 --dataset aa_omniscience_public_v1_1
uv run rollout data verify --recipe general_eval_v2
uv run rollout data verify --recipe general_eval_v2 --offline
uv run rollout images --recipe general_eval_v2 --repo abralite
```

测试覆盖两种 Harness 的相同任务输入、[参考隔离](../src/general_rollout/engine/prepare.py)、异常终止与判分重放。验证协议时分别记录真实运行证据和离线请求检查的范围。更新[基准目录](../README.md#基准目录)和对应配方说明。提交前确认 Git 中没有题库、运行结果或凭据。
