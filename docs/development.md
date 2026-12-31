# 新增基准与维护评测协议

[首页](../README.md) · [标准横评 v2](../recipes/general_eval_v2/README.md)

## 基准目录

在 [benchmarks/](../src/general_rollout/benchmarks/) 下创建与基准 ID 同名的 Python 包。闭卷题参考 [AA](../src/general_rollout/benchmarks/aa/)，工具题参考 [OfficeQA](../src/general_rollout/benchmarks/office/)，独立测试参考 [DeepSWE](../src/general_rollout/benchmarks/deepswe/)。

| 文件 | 职责 |
|---|---|
| `README.md` | 来源、授权、选题范围、主指标及对公开标准的差异 |
| `source.lock.json` | 固定发布版本、文件摘要、评分来源、工具镜像 |
| `prepare.py` | 使用统一获取器校验授权文件，产生稳定、唯一、按最终顺序排列的 ID，必要时另备运行材料 |
| `adapter.py` | 消费已校验的本地材料，生成可见输入、任务描述和隔离参考，定义判分和指标 |
| `runtime/` | 只在需要时添加桥接程序、依赖锁、检索资产等 |

数据下载统一通过 [Fetch](../src/general_rollout/data/fetch.py) 完成。`prepare(fetch, lock, info)` 返回固定顺序的题号。适配器的 `prepare(src, lock, wanted)` 按相同顺序产出题号、输入文件、任务描述和参考材料。将通用判分器放在 [grading/](../src/general_rollout/grading/)。

参考答案和隐藏测试须通过[输入隔离检查](../src/general_rollout/engine/prepare.py)。主指标默认取 0 或 1。多指标在适配器中声明名称和范围，连续分数应附带可复核的依据。为准备、判分、异常终止和证据重放添加合成测试。

## 配方版本

改动题集、请求协议、工具或评分规则时，在 [recipes/](../recipes/) 下新增版本，保留原版本的定义。按[配方加载器](../src/general_rollout/data/recipe.py)核对以下文件。

| 文件 | 维护内容 |
|---|---|
| `recipe.json` | 基准顺序、图像输入要求、构建摘要、模型请求参数、工具和裁判约束、并发及超时 |
| `inventory.json` | 发布版本、抽样规则、样本数、来源锁及题单、顺序、材料摘要 |
| `builds/<repo>.json` | 经过验证的 Harness 提交、运行镜像摘要和构建凭证 |

### Harness 构建

使用原生 Abra 在 `eval-pre` 验证对应仓库的 40 位小写提交和 Linux amd64 外层镜像。记录已核验作答的 Run、Session、Task 和镜像摘要。Lite 还要核对该版本多轮回执中的窗口、输出上限和压缩预留，写入构建凭证的 `lite_defaults`。将凭证原始字节的 SHA-256 写入新配方 `builds` 下对应的仓库名。评测只复用已验证构建，无需本地检出 Harness。

提交请求在 [Abra 适配层](../src/general_rollout/abra/abra.py)指定顶层 `repo` 和 `commit`。只有 Next 设置 `disable-dag-filter` 和图片模型环境变量。Lite 工具题继承构建预算并保留原生记忆开关。采集与复判共用[运行时校验](../src/general_rollout/abra/audit.py)。适配器只描述任务、数据、工具和判分规则。

从独立核对过的来源建立对照。变更镜像后重新核对工具行为和材料摘要。`data prepare --runtime` 可额外获取工具语料和索引。

## 镜像维护

`uv run rollout images` 从配方和各项来源锁生成去重的 `仓库/路径@sha256:摘要` 清单，保存在 `.local/images/`。生成清单无需凭据。只有访问仓库的维护命令需要在 `.private/config.yaml` 的 `registry` 中填写 ACR 实例 `instance`、`access_key_id` 和 `access_key_secret`。

```bash
uv sync --locked --extra registry
uv run rollout images --check
uv run rollout images --repo abralite --check
uv run rollout images --inspect
```

`--check` 通过 SSH 使用分析机已有的 crane 读取原始清单，逐项计算 SHA-256。分析机只接收短期仓库授权，凭据文件放在内存目录并随进程清理。也可以在具备仓库访问权限的本机使用 `--inspect`。两种核验都比对外层镜像的源码提交标签和 Linux amd64 架构。本机核验与同步需要 skopeo，同步还需支持 `copy --preserve-digests`。仓库临时授权只供目标端使用。来源私有时先为 skopeo 配置来源读取权限。

### 同步一个镜像

1. 确认来源版本、许可证、架构和原始清单摘要。DeepSWE 的来源在各题来源锁的 `source`。自建运行镜像应先构建并验证，再按锁定摘要同步。
2. 在新配方的来源锁或 `builds/<repo>.json` 写入目标仓库和摘要。对应更新 `inventory.json` 的 `source_lock` 或 `recipe.json` 的 `builds` 项，使用相应文件原始字节的 SHA-256。检查 `images --recipe` 输出。
3. 指定来源完整地址、配方名和清单中的一条目标地址。下列命令会写入仓库。多架构来源选取唯一的 Linux amd64 清单。先核对来源摘要和已有标签，仅复制缺失的摘要，使用摘要派生的标签，再回读目标原始清单。

```bash
uv run rollout images --recipe "$RECIPE" --sync "$SOURCE" "$TARGET"
uv run rollout images --recipe "$RECIPE" --inspect
```

## 会话归档

控制器以原生 CLI 身份匹配分析机 `~/MOUNTS.txt` 中唯一的 `eval-pre` Sessions 目录，固定租户、账号和挂载。通过 SSH 临时执行只读 Python，按 Run、Session、Task 和执行 ID 核对会话日志、事件、工具产物及 UID/GID。原轨保留在 AgenticFS，批次保存索引、摘要及判分所需文件。采集失败按原账本续读。数学判分环境由本机 `setup` 管理。复判使用原有裁判记录和独立测试输出。

## 检查

在新检出中运行合成测试。将下面的配方名和基准 ID 换成待检查版本，分别核对单项和全套，再用本地缓存复验。所有命令均不提交作答。

```bash
uv sync --locked
uv run python -B -m unittest discover -s tests
uv run rollout data verify general_eval_v2 --dataset aa
uv run rollout data verify general_eval_v2
uv run rollout data verify general_eval_v2 --offline
uv run rollout images --recipe general_eval_v2
```

更新[基准目录](../README.md#基准目录)和对应配方说明。提交前确认 Git 中没有题库、运行结果或凭据。
