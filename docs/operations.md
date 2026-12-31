# 运行与恢复

[首页](../README.md) · [登记模型](models.md) · [环境与数据](environment.md) · [配方](../recipes/general_eval_v2/README.md)

## 派发与进度

完成身份、数据、服务和镜像检查后，核对本账号的在途任务和实际配额。`--slots` 填本批可使用的净作答并发，上限 700。DeepSWE 独立验证、模型裁判各有最多 16 个额外并发。共享模型服务的作答与裁判合计上限为作答额度加 16，且不超过 716。运行前分别为服务和沙盒留足余量。

```bash
uv run rollout run --name my-eval --model flash --slots "$SLOTS" --offline-data
uv run rollout status my-eval
```

`--offline-data` 禁止准备阶段下载数据，实际评测仍需联网。不加此项会自动准备缺失材料。只评一项时在 `run` 后追加 `--dataset aa`。任务使用独立目录 `runs/my-eval/`。预检通过后按配方顺序补满可用槽位，前项余量不足时继续分配后项。正式派发没有试跑阶段。

`status` 读取本地快照。平台的单题状态可能在会话执行期间仍显示排队，实际活动另见批次目录 `activity.json` 的 `visible`、`pending` 和 `missing` 计数。先看时间，再看已判、保留槽位、空闲原因、额度暂停和隔离情况。`certified` 说明裁决已封存，`retired` 说明本批资源已核销。两者独立于未决题量。已封存后以报告中的复核结果为准。

## 断点与异常

进程中断后保持同一代码版本、工作目录、模型配置和名称，执行 `uv run rollout resume my-eval`。每个目录只有一个控制器。主动暂停时在批次目录创建空文件 `pause-controller`，待控制器退出后移走该文件再接续。暂停本地控制器不会停止平台上已提交的任务。

| 现象 | 处理 |
|---|---|
| 提交结果未知 | 依据原回执和 UUID 查询状态。正常接续会复用回执。确需确认未受理时使用 `recover my-eval --run-id "$RUN_ID"`，只在核实未受理且请求摘要一致后按原 UUID 补交 |
| 明确额度耗尽 | 共享该额度的新增请求暂停，独立额度及可安全收集的作答继续。补充额度或更换凭据后，使用 `recover my-eval --quota answer` 或 `--quota judge`。此操作会在暂停状态下调用对应服务验证恢复 |
| 确认的基础设施异常 | 先核对归档、运行归属和终态。人工恢复使用 `recover my-eval --evidence "$EVIDENCE"`。证据须与原回执、故障类别和批次内证明文件摘要绑定。详细验证条件见[恢复逻辑](../src/general_rollout/engine/reconcile.py) |
| 已有有效作答 | 保留首次有效结果。判分环境问题重放同一产物。错答、拒答、提取失败、截断、空补丁或补丁无法应用都不触发重新作答 |

`recover` 与 `resume` 共用批次锁，先停下本地控制器，再恢复和接续。不要删除回执、修改账本或手工清除额度暂停文件。运行只引用已构建镜像，核销核对本批回执、沙盒终态和归档，不删除共享镜像或模板。

## 报告与对比

复核后自动生成以下文件。离线重建需要保留同一工作目录的账本、原件和裁判证据。

```bash
uv run rollout report my-eval
uv run rollout report my-eval --baseline runs/previous/report.json
```

| 文件 | 用途 |
|---|---|
| `summary.html` | 按能力分类的分项成绩、得分计数、未决数、输出长度与覆盖率 |
| `report.json` | 机器汇总、题集摘要、裁决分布和基于控制器快照的时长统计 |
| `report-samples.json` | 按样本摘要关联的分数、状态与输出长度 |
| `analysis.md` | 指标、未决原因、裁决标签分布 |
| `feishu.md` | 供人工审阅的纯文本简报，程序不外发 |

对比要求配方、协议摘要、题单、题序和材料一致。重新生成仅替换这五份派生报告，不改裁决、回执或对照批次。未决保留计划分母，暂不公布所在分项的分数。每题累计被测模型各轮返回的 `completion_tokens`，缺失时读取同轮的 `usage.output`。只统计已判分作答，排除工具返回和裁判用量。整题没有可用计数时标为缺测。
