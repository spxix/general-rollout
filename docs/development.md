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

改动题集、请求协议、工具或评分规则时，在 [recipes/](../recipes/) 下新增版本，保留原版本的定义。按[配方加载器](../src/general_rollout/data/recipe.py)核对三份文件。

| 文件 | 维护内容 |
|---|---|
| `recipe.json` | 基准顺序、模型请求参数、工具和裁判约束、并发及超时 |
| `inventory.json` | 发布版本、抽样规则、样本数、来源锁及题单、顺序、材料摘要 |
| `build.json` | 经过验证的 Harness 提交、运行镜像摘要和构建凭证 |

从独立核对过的来源建立对照。变更镜像后重新核对工具行为和材料摘要。`data prepare --runtime` 可额外获取工具语料和索引。

## 镜像维护

`uv run rollout images` 从配方和各项来源锁生成去重的 `仓库/路径@sha256:摘要` 清单，保存在 `.local/images/`。生成清单无需凭据。只有访问仓库的维护命令需要在 `.private/config.yaml` 的 `registry` 中填写 ACR 实例 `instance`、`access_key_id` 和 `access_key_secret`。

```bash
uv sync --locked --extra registry
uv run rollout images --check
uv run rollout images --inspect
```

`--check` 通过 ACR 管理接口逐页匹配可用标签的摘要。无标签的清单、镜像索引中的子清单可能无法通过此项。用 `--inspect` 直接拉取原始清单并计算 SHA-256。后者及同步需要能访问目标仓库的网络和支持 `copy --preserve-digests` 的 skopeo。仓库临时授权只供目标端使用。来源私有时先为 skopeo 配置来源读取权限。

### 同步一个镜像

1. 确认来源版本、许可证、架构和原始清单摘要。DeepSWE 的来源在各题来源锁的 `source`。自建运行镜像应先构建并验证，再按锁定摘要同步。
2. 在新配方的来源锁或 `build.json` 写入目标仓库和摘要。同步更新 `inventory.json` 的 `source_lock` 和 `recipe.json` 的 `reuse_build_sha256`，使用相应文件原始字节的 SHA-256。检查 `images --recipe` 输出。
3. 指定来源完整地址、配方名和清单中的一条目标地址。下列命令会写入仓库。多架构来源选取唯一的 Linux amd64 清单。先核对来源摘要和已有标签，仅复制缺失的摘要，使用摘要派生的标签，再回读目标原始清单。

```bash
uv run rollout images --recipe "$RECIPE" --sync "$SOURCE" "$TARGET"
uv run rollout images --recipe "$RECIPE" --inspect
```

## 会话归档

平台需支持对批量 Run 的已完成会话读取 `abra fs ls` 和 `abra fs get`，根目录选 `session`。按 Run、Session、Task 和执行 ID 定位 `state/*.jsonl`、`.puck/journal/*.jsonl`、`work/outputs/` 与独立验证文件。工具产物须提供原始 UID 和 GID。复核使用下载的字节和回执摘要，文件缺失或归属不可证时停止归档。判分重放只读原有裁判记录及独立测试输出。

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
