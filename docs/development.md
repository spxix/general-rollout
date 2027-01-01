# 新增基准与维护评测协议

[首页](../README.md) · [数据集与快照](datasets.md) · [标准横评 v2](../recipes/general_eval_v2/README.md)

## 代码边界

评测分支只保留独立评测。完整功能在 `main` 维护。沿用 `uv run rollout` 和现有目录，按职责放置功能。

| 位置 | 职责 |
|---|---|
| [cli.py](../src/general_rollout/cli.py)、[config.py](../src/general_rollout/config.py)、[paths.py](../src/general_rollout/paths.py) | 解析显式运行参数、私有配置、权限和工作路径 |
| [abra/](../src/general_rollout/abra/) | 复用原生登录，绑定模型和裁判，处理 AbraLite 请求、AgenticFS 采集和参数核验。镜像维护按需读取凭据 |
| [data/](../src/general_rollout/data/) | 按配方加载基准，校验下载、隔离环境、题序和材料 |
| [engine/](../src/general_rollout/engine/) | 调度评测任务，管理并发与额度，按固定 UUID 派发，通过账本续跑、归档、复判和封存 |
| [grading/](../src/general_rollout/grading/) | 共享数学判分、隔离校验器、裁判请求和轨迹复核 |
| [reporting/](../src/general_rollout/reporting/) | 读取封存裁决，按固定分母汇总得分、用量与缺测，离线生成报告 |

`init` 只在配置缺失时创建文件。`setup` 只读已有配置，缺项或主机指纹未受信时直接报错。服务配置遵循[原生模型格式](models.md)。作答按 `--provider` 和 `--model` 联合定位，ID 在各服务内唯一。配方在 `judge` 中锁定裁判的原始模型 ID 和服务地址摘要。启动时解析对应 provider，与同一服务上的作答模型共享额度。评测记录只冻结非敏感的任务标识和摘要。凭据只在实际调用时交给对应服务，独立验证使用离线配置。

`run` 从命令行读取作答并发 `--slots`。选中的适配器提供 `judge_payload` 时须传 `--judge-slots`，提供 `verification` 时须传 `--verification-slots`。调度器、裁判线程池和服务预算共用同一组并发参数。`resume` 读取已保存的评测参数。归档复判只解析已有裁判记录。

## 新增基准

在 [benchmarks/](../src/general_rollout/benchmarks/) 下按基准 ID 新建 Python 包并登记配方。沿用现有判分方式时，无需改 CLI、调度器、AbraLite 或报告模板。

基准 ID 取完整官方名称，保留官方版本号、年份和区分子集的名称。未发布版本号时不补版本。统一用 [benchmark_id](../src/general_rollout/benchmarks/__init__.py) 计算 `re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")`，不缩写、不拆驼峰。比如 `AutomationBench v1.0.6` 对应 `automationbench_v1_0_6`，`MMMU-Pro Vision-only` 对应 `mmmu_pro_vision_only`。包名、配方键和 `--dataset` 必须相同。

各版本独立建包并锁定来源。使用 `fetch.raw` 下载到 `.data/raw/<基准 ID>/`，适配器的 `src` 指向同一目录。保留题号和上游文件名。仅改基准 ID 时，重新计算题单与题序摘要，逐项核对材料摘要不变。报告使用评测记录中的基准 ID 加载对应版本的计分规则。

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
| `builds/abralite.json` | 经过验证的 AbraLite 提交、运行镜像摘要和构建凭证 |

在 `recipe.json` 的 `order` 中登记基准，含图题也登记到 `image_inputs`。在 `inventory.json` 的 `sources`、`public`、`datasets` 中分别记录来源、选题依据、计数与摘要。独立核对题单、题序和材料后再锁定全套摘要。变更镜像后重新核对工具行为和材料摘要。

### 沙盒资源

在 `recipe.json` 的 `dind` 中声明工具题资源。作答和独立验证共用同一基准的规格。闭卷题不提交 DinD 资源。

| 配置 | 字段与单位 |
|---|---|
| `outer_sandbox` | Abra 平台分配的 `cpuMillis`（毫核）、`memoryMiB`（MiB）、`ephemeralStorageGiB`（GiB） |
| `inner_container` | 执行工具的容器使用 `cpu`（核）、`memory_mib`（MiB） |

公共字段必须完整。仅特殊基准在 `dind.overrides.<基准 ID>` 中填写有变化的字段，例如 `outer_sandbox.ephemeralStorageGiB`。其余字段逐项继承，无例外时省略 `overrides`。调整内层规格会改变任务材料，须重新核验材料摘要。提交前核对容器限制，归档时核对平台模板与容器回执。

### AbraLite 构建

普通评测直接使用已验证的版本锁。`--commit` 如显式指定，须与锁定提交一致。升级时准备 AbraLite 源码读取权限、Node.js 24、npm 和下文的 ACR 读取环境。将 `COMMIT` 设为待验证的 40 位小写提交 SHA。

**以下命令会通过 Abra 触发构建并提交一个合成算术用例，调用指定模型。**

```bash
uv run rollout build --recipe general_eval_v2 --repo abralite --commit "$COMMIT" \
  --provider simplex_gateway --model deepseek-v4.1-flash-1214
```

程序在临时目录检出指定提交，运行原生会话解析器，核对 `tool_limits`。随后核对平台镜像、Linux amd64 架构、OCI 源码标签和 AgenticFS 中的合成回答。核验通过后，检查并一起提交 `builds/abralite.json` 和 `recipe.json`。中断后用原命令读取已有 Run，保留 `.local/builds/` 下的回执。提交状态不明时先核对原 Run。

[Abra 适配层](../src/general_rollout/abra/abra.py) 在请求顶层指定 `repo` 和 `commit`，沿用原生记忆开关。采集与复判共用[运行时校验](../src/general_rollout/abra/audit.py)。

## 镜像维护

`uv run rollout images --recipe general_eval_v2 --repo abralite` 将去重清单写入 `.local/images/`。只有仓库维护操作读取 `.private/config.yaml` 的 `registry.instance`、`access_key_id` 和 `access_key_secret`。请使用配方对应的上海 ACR 实例和最小授权。

```bash
uv sync --locked --extra registry
uv run rollout images --recipe general_eval_v2 --repo abralite --check
uv run rollout images --recipe general_eval_v2 --repo abralite --inspect
```

两种只读核验任选其一。`--check` 在 AgenticFS 主机上临时调用 crane，`--inspect` 在能访问仓库的本机调用 skopeo。两者都核对原始清单 SHA-256 和 AbraLite 镜像的架构与源码提交。

### 同步锁定镜像

**同步会创建私有仓库、写入镜像，按需创建或更新本工作目录管理的制品订阅规则并启动订阅任务。** 先核实来源、授权、平台和完整摘要，更新来源锁及 `inventory.json` 的 `source_lock`，检查清单，再执行以下任一命令。

```bash
uv run rollout images --recipe general_eval_v2 --repo abralite --dataset deepswe_v1_1 --sync-locked
uv run rollout images --recipe general_eval_v2 --repo abralite --sync "$SOURCE" "$TARGET"
```

`--sync-locked` 按来源锁同步工具镜像。可重复使用 `--sync` 指定来源与目标，目标必须是配方锁定的完整 `仓库/路径@sha256:摘要`。正式仓库须为私有，新增标签要求不可变。缺少来源且没有可复用摘要时停止。

1. 按完整摘要合并任务。先查目标和指定 ACR 库，再查同命名空间下的私有不可变仓库。已有摘要直接核验，同实例跨仓只挂载缺少的层并发布原始清单。配置了 AgenticFS 时通过 SSH 临时执行挂载，否则在能访问 VPC 的本机执行。
2. Docker Hub 来源使用 `docker.io/命名空间/镜像:精确标签`。ACR 加速订阅锁定 Linux amd64，最多四路并行，按基础版五条规则总额度扣除已有占用。每条规则使用独立中转仓，只复用有本地归属回执的规则。任务和标签明细成功且摘要匹配后才发布。
3. 对公共 ECR 等外部源，在可访问源和目标的机器上用 skopeo 核对架构和摘要，按摘要保真复制。ACR 临时授权只交给目标端。
4. 逐项核对配置、层、清单摘要、目标标签与原有标签。保留 `.local/images/<实例>/` 下的存量快照、规则和任务回执。中断后执行原命令复查并继续。缺少提交确认或出现归属、摘要冲突时，先核实已有资源，禁止重复提交或覆盖。

## 并发和重试核验

初始并发随评测参数冻结，`scale` 将每次调整前后的值写入 `runs/<name>/scaling/`。调度器按现有在途量补位，提交状态未知时保留占用，已确认结束的任务在异步归档期间释放并发。状态查询失败时沿用已确认的结束证据。

复核和报告按提交回执核对每次尝试、冻结输入、原件摘要、故障释放及最终归属。`report.json` 的 `accounting` 记录重试、隔离和并发统计。作答峰值从提交预约到回执结束时间计算，缺少结束时间时保留占用并标记为上界。作答服务故障最多尝试三次，耗尽后单题隔离。裁判异常保留原作答，镜像拉取超时只留证，未知故障保持暂停。

## 会话归档

平台请求复用 Abra CLI 的服务地址和登录状态。采集时在分析机 `~/MOUNTS.txt` 列出的 Sessions 挂载中按 Session ID 唯一定位目录。通过 SSH 临时执行只读 Python，按 Run、Session、Task 和执行 ID 核对会话日志、事件、工具产物及 UID/GID。原轨保留在 AgenticFS，评测目录保存索引、摘要及判分所需文件。采集失败按原账本续读。数学判分环境由本机 `setup` 管理。复判使用原有裁判记录和独立测试输出。

## 检查

### 单独校验数据

日常评测由 `setup` 自动准备并校验数据。维护基准时，`data prepare` 只准备数据和题单，`data verify` 还会核对题序和评测材料。按需选择以下命令。

```bash
# 只准备数据，构建工具镜像时可追加 --runtime 获取完整语料和索引
uv run rollout data prepare --recipe general_eval_v2

# 校验单项或全套
uv run rollout data verify --recipe general_eval_v2 --dataset aa_omniscience_public_v1_1
uv run rollout data verify --recipe general_eval_v2

# 仅用本地缓存复验
uv run rollout data verify --recipe general_eval_v2 --offline
```

若使用独立数据盘，在 `init` 前将 `ROLLOUT_HOME` 设为工作目录的绝对路径，后续命令沿用同一目录。若已有授权快照，将 `SNAPSHOT` 设为快照根目录。以下命令从快照准备评测，平台预检仍需联网。

```bash
uv run rollout setup --recipe general_eval_v2 --source "$SNAPSHOT" --offline-data
```

### 提交前检查

在干净检出中运行合成测试，并核对待发布配方的镜像清单。

```bash
uv sync --locked
uv run python -B -m unittest discover -s tests
uv run rollout images --recipe general_eval_v2 --repo abralite
```

测试覆盖 AbraLite 的请求参数、[参考隔离](../src/general_rollout/engine/prepare.py)、异常终止与判分重放。验证协议时分别记录真实运行证据和离线请求检查的范围。更新[基准目录](../README.md#基准目录)和对应配方说明。提交前确认 Git 中没有题库、运行结果或凭据。
