# 数据集目录与独立复现

[首页](../README.md) · [维护规范](development.md) · [完整配方](../recipes/dataset_migration_10/README.md)

`dataset_migration_10` 包含 61 项、595 道不同题、610 次作答。每项固定 10 条，用于检查从作答到复判的链路。与标准横评 v2 分开运行。训练题源的库存是固定版本经授权和清洗后可复核的记录数。不同来源、阶段和版本可能重叠，勿把库存之和当作去重题数。

## 环境与材料

检出含本页的分支，按[首次使用](../README.md#首次使用)安装依赖和配置 AbraLite。准备有权访问的材料目录，将其根路径设为 `SNAPSHOT`。题库、答案和裁判日志只保存在受保护的本地目录，目录权限 0700，文件权限 0600。禁止提交运行工作区、原始文件和密钥。

- GPQA Diamond、AIME 2026、HMMT Feb 2026、GSM8K、MATH-500、MMLU-Pro 和 HARD-51 可按版本锁从发布方准备。受限仓库需要相应许可。快照可代替联网获取。
- 训练题和重建任务从授权快照导入。按 `source.lock.json` 提供 `.data/raw/<基准 ID>/` 下的文件，路径相对该目录，校验值见 `assets`。清单可能包含辅助材料、图像、初始状态、工具、锁定的验证器或依赖包。题序文件保存在 `.data/pools/<基准 ID>/ids.json`。
- 有 `pool_index` 的来源还需要同一基准的 `records.bin`（raw）与 `records.idx`（pools）。二进制索引每行 80 字节，依次是大端无符号 64 位偏移、长度和 32 字节的记录、题号 SHA-256。按来源记录顺序保留原字节，题号用 UTF-8。导入时核对全库与索引摘要、行数、逐条偏移和题号，取题时再次检查单条摘要。
- 已有上游审计导出时，可用 `.data/processed/records/<pool>.bin` 与 `.data/pools/<pool>/<来源 SHA-256>.idx` 替代上述三个记录文件。缺少规范化题序文件时由[导入器](../src/general_rollout/data/snapshot.py)读取版本锁的 `pool_index.source`，验证全库后按指定划分转换。辅助材料仍按基准 ID 放置。无需原编排代码、历史运行目录或原仓 Python 环境。
- Code Contests Plus 5x HQ CPP 的测试可随快照提供。在线提取在已配置的分析机上使用 PyArrow，按整片摘要核验，缓存每片约 10 GB。只传回指定行的测试和检查程序。工具题还需要有权拉取配方绑定的容器镜像。按[镜像维护](development.md#镜像维护)核对清单。

首次导入允许安装锁定的判分依赖。离线核验前须已准备好依赖和文件。以下命令只核验材料和镜像。

```bash
uv run rollout data verify --recipe dataset_migration_10 --source "$SNAPSHOT"
uv run rollout data verify --recipe dataset_migration_10 --offline
uv run rollout images --recipe dataset_migration_10 --repo abralite --check
```

## 作答和判分

以下命令实际调用模型。单项运行时用 `--dataset` 指定下表的基准 ID，表中“裁判”需要 `--judge-slots`，“独立验证”需要 `--verification-slots`，“无需”只填写作答并发 `--slots`。选择多项时取所需选项的并集。中断后从原运行目录续跑。更换运行名会创建新的作答。

```bash
uv run rollout run --name my-acceptance --recipe dataset_migration_10 \
  --repo abralite --provider simplex_gateway --model deepseek-v4.1-flash-1214 \
  --slots 400 --judge-slots 16 --verification-slots 16 --offline-data
```

按题号排序并以 20270101 为种子均匀不放回抽样。SWE-smith Multilingual 仅 4 题有通过原准入检查的材料，按冻结题序分别采 3、3、2、2 次。UltraTerminal 仅 1 题通过，采 10 次。其余各取 10 道不同题。按全部作答计分，不选择最佳结果。不同任务的二值通过、连续分、空回复检查等口径不能直接混合比较。

工具题的验证文件仅在作答结束后注入，或在独立验证环境中重放。模型错误按各项协议记分。裁判争议、轨迹缺失、验证环境故障须单列，保留分母和原件。封存和重放方法见[维护规范](development.md#并发和重试核验)。

## 更新题单

新建版本，保留当前来源锁和配方。按完整合格库存计算稳定抽样，在 `inventory.json` 中固定题号数组的紧凑 JSON 摘要。按需在 `recipe.json` 的 `sample_counts` 中逐题登记正整数次数，顺序与抽样一致。缺省为每题一次。已有抽样的 `positions` 仅用于按从零开始的递增位置恢复子集。

按新题单重新建立动态来源、测试、镜像与辅助材料绑定。当前逐题镜像只承诺锁定题单的覆盖范围。历史版本新增合格题须有相同准入检查的证据。按[配方版本](development.md#配方版本)重新冻结来源、题序和材料摘要。任何摘要不符都应先检查来源、依赖和题单。

## 逐项入口

### 在用题池

| 数据集 | 基准 ID | 库存 | 不同题数 | 主指标 | 判分并发 |
|---|---|---:|---:|---|---|
| [AppWorld 0.2.0 Train](../src/general_rollout/benchmarks/appworld_0_2_0_train/README.md) | `appworld_0_2_0_train` | 90 | 10 | 任务通过 | 无需 |
| [Arena Human Preference 140K](../src/general_rollout/benchmarks/arena_human_preference_140k/README.md) | `arena_human_preference_140k` | 111,122 | 10 | 完成率 | 无需 |
| [BigCodeBench v0.1.0 HF Complete Python](../src/general_rollout/benchmarks/bigcodebench_v0_1_0_hf_complete_python/README.md) | `bigcodebench_v0_1_0_hf_complete_python` | 1,084 | 10 | 测试通过 | 独立验证 |
| [ChartQA](../src/general_rollout/benchmarks/chartqa/README.md) | `chartqa` | 18,137 | 10 | 宽松匹配 | 无需 |
| [Cisco RL Reasoning](../src/general_rollout/benchmarks/cisco_rl_reasoning/README.md) | `cisco_rl_reasoning` | 600 | 10 | 裁判正确 | 裁判 |
| [ClassicalMechanicsV1](../src/general_rollout/benchmarks/classicalmechanicsv1/README.md) | `classicalmechanicsv1` | 1,048 | 10 | 数值正确 | 无需 |
| [Code Contests Plus 5x HQ CPP](../src/general_rollout/benchmarks/code_contests_plus_5x_hq_cpp/README.md) | `code_contests_plus_5x_hq_cpp` | 3,966 | 10 | 测试通过 | 独立验证 |
| [COLLIE v1](../src/general_rollout/benchmarks/collie_v1/README.md) | `collie_v1` | 1,307 | 10 | 约束通过 | 无需 |
| [DeepCoder Preview Dataset Python](../src/general_rollout/benchmarks/deepcoder_preview_dataset_python/README.md) | `deepcoder_preview_dataset_python` | 23,894 | 10 | 测试通过 | 独立验证 |
| [DeepMath 103K](../src/general_rollout/benchmarks/deepmath_103k/README.md) | `deepmath_103k` | 97,988 | 10 | 等价匹配 | 无需 |
| [DocVQA](../src/general_rollout/benchmarks/docvqa/README.md) | `docvqa` | 10,181 | 10 | ANLS | 无需 |
| [DR Tulu2 Finance](../src/general_rollout/benchmarks/dr_tulu2_finance/README.md) | `dr_tulu2_finance` | 100 | 10 | 发布方得分 | 裁判 |
| [DR Tulu2 Web](../src/general_rollout/benchmarks/dr_tulu2_web/README.md) | `dr_tulu2_web` | 1,021 | 10 | 发布方得分 | 裁判 |
| [EnvFactory-RL](../src/general_rollout/benchmarks/envfactory_rl/README.md) | `envfactory_rl` | 250 | 10 | 决策通过 | 裁判 |
| [FeatureBench v1.1 Full](../src/general_rollout/benchmarks/featurebench_v1_1_full/README.md) | `featurebench_v1_1_full` | 147 | 10 | 测试通过 | 独立验证 |
| [FinQA](../src/general_rollout/benchmarks/finqa/README.md) | `finqa` | 5,920 | 10 | 执行正确 | 无需 |
| [Geometry3K](../src/general_rollout/benchmarks/geometry3k/README.md) | `geometry3k` | 2,092 | 10 | 答案通过 | 无需 |
| [HotpotQA v1 Distractor](../src/general_rollout/benchmarks/hotpotqa_v1_distractor/README.md) | `hotpotqa_v1_distractor` | 68,136 | 10 | 联合精确 | 无需 |
| [IF Multi Constraints Upto5](../src/general_rollout/benchmarks/if_multi_constraints_upto5/README.md) | `if_multi_constraints_upto5` | 79,454 | 10 | 约束得分 | 无需 |
| [InfographicVQA](../src/general_rollout/benchmarks/infographicvqa/README.md) | `infographicvqa` | 4,354 | 10 | ANLS | 无需 |
| [KodCode V1 Algorithm Data Structure Python](../src/general_rollout/benchmarks/kodcode_v1_algorithm_data_structure_python/README.md) | `kodcode_v1_algorithm_data_structure_python` | 59,997 | 10 | 测试通过 | 独立验证 |
| [MathConstruct](../src/general_rollout/benchmarks/mathconstruct/README.md) | `mathconstruct` | 1,750 | 10 | 构造有效 | 独立验证 |
| [Multi-IF Chinese](../src/general_rollout/benchmarks/multi_if_chinese/README.md) | `multi_if_chinese` | 452 | 10 | 全轮通过 | 无需 |
| [Nemotron RL Agent Workplace Assistant](../src/general_rollout/benchmarks/nemotron_rl_agent_workplace_assistant/README.md) | `nemotron_rl_agent_workplace_assistant` | 1,800 | 10 | 任务通过 | 无需 |
| [Nemotron RL Instruction Following](../src/general_rollout/benchmarks/nemotron_rl_instruction_following/README.md) | `nemotron_rl_instruction_following` | 43,805 | 10 | 约束通过 | 无需 |
| [Nemotron RL Science v1 SO OpenQ No Tools](../src/general_rollout/benchmarks/nemotron_rl_science_v1_so_openq_no_tools/README.md) | `nemotron_rl_science_v1_so_openq_no_tools` | 59,805 | 10 | 裁判正确 | 裁判 |
| [Nemotron RL Science v1 SO OpenQ Python](../src/general_rollout/benchmarks/nemotron_rl_science_v1_so_openq_python/README.md) | `nemotron_rl_science_v1_so_openq_python` | 90,116 | 10 | 裁判正确 | 裁判 |
| [Nemotron Terminal Synthetic Tasks Skill Based](../src/general_rollout/benchmarks/nemotron_terminal_synthetic_tasks_skill_based/README.md) | `nemotron_terminal_synthetic_tasks_skill_based` | 200,069 | 10 | 测试通过 | 无需 |
| [Nemotron-SFT-Math-v4](../src/general_rollout/benchmarks/nemotron_sft_math_v4/README.md) | `nemotron_sft_math_v4` | 800 | 10 | 裁判正确 | 裁判 |
| [OfficeRL 500 Synth Doc Word PowerPoint](../src/general_rollout/benchmarks/officerl_500_synth_doc_word_powerpoint/README.md) | `officerl_500_synth_doc_word_powerpoint` | 312 | 10 | 文档通过 | 独立验证 |
| [OpenResearcher](../src/general_rollout/benchmarks/openresearcher/README.md) | `openresearcher` | 1,000 | 10 | 裁判正确 | 裁判 |
| [OpenThoughts Agent v1 RL](../src/general_rollout/benchmarks/openthoughts_agent_v1_rl/README.md) | `openthoughts_agent_v1_rl` | 711 | 10 | 输出匹配 | 无需 |
| [ORBIT 20K](../src/general_rollout/benchmarks/orbit_20k/README.md) | `orbit_20k` | 1,594 | 10 | 证据通过 | 裁判 |
| [PhysReason Full Medium Difficult](../src/general_rollout/benchmarks/physreason_full_medium_difficult/README.md) | `physreason_full_medium_difficult` | 558 | 10 | 全部正确 | 裁判 |
| [PolyMath](../src/general_rollout/benchmarks/polymath/README.md) | `polymath` | 800 | 10 | 等价匹配 | 无需 |
| [SAND MATH Train 500](../src/general_rollout/benchmarks/sand_math_train_500/README.md) | `sand_math_train_500` | 402 | 10 | 等价匹配 | 无需 |
| [ScienceWorld 1.2.3 Train](../src/general_rollout/benchmarks/scienceworld_1_2_3_train/README.md) | `scienceworld_1_2_3_train` | 1,464 | 10 | 终态满分 | 无需 |
| [SEQUOR Everything](../src/general_rollout/benchmarks/sequor_everything/README.md) | `sequor_everything` | 59 | 10 | 全轮通过 | 裁判 |
| [SheetCopilot](../src/general_rollout/benchmarks/sheetcopilot/README.md) | `sheetcopilot` | 221 | 10 | 工作簿通过 | 独立验证 |
| [SPARK-234K](../src/general_rollout/benchmarks/spark_234k/README.md) | `spark_234k` | 600 | 10 | 裁判正确 | 裁判 |
| [SWE-Gym Verified](../src/general_rollout/benchmarks/swe_gym_verified/README.md) | `swe_gym_verified` | 382 | 10 | 测试通过 | 独立验证 |
| [SWE-rebench V2.1 Multilingual](../src/general_rollout/benchmarks/swe_rebench_v2_1_multilingual/README.md) | `swe_rebench_v2_1_multilingual` | 18,187 | 10 | 测试通过 | 无需 |
| [SWE-smith Python](../src/general_rollout/benchmarks/swe_smith_python/README.md) | `swe_smith_python` | 4,928 | 10 | 测试通过 | 独立验证 |
| [TAT-QA](../src/general_rollout/benchmarks/tat_qa/README.md) | `tat_qa` | 12,875 | 10 | 精确匹配 | 无需 |
| [Terminal Lego 15K v1.1](../src/general_rollout/benchmarks/terminal_lego_15k_v1_1/README.md) | `terminal_lego_15k_v1_1` | 13,498 | 10 | 测试通过 | 无需 |
| [TextVQA](../src/general_rollout/benchmarks/textvqa/README.md) | `textvqa` | 21,951 | 10 | VQA准确率 | 无需 |
| [TMax 13K v1.1 Harbor Filtered](../src/general_rollout/benchmarks/tmax_13k_v1_1_harbor_filtered/README.md) | `tmax_13k_v1_1_harbor_filtered` | 6,851 | 10 | 测试通过 | 无需 |
| [Traj2Task](../src/general_rollout/benchmarks/traj2task/README.md) | `traj2task` | 1,178 | 10 | 测试通过 | 无需 |

### 重建任务的上游阶段

| 数据集 | 基准 ID | 库存 | 不同题数 | 主指标 | 判分并发 |
|---|---|---:|---:|---|---|
| [Traj2Task Audit](../src/general_rollout/benchmarks/traj2task_audit/README.md) | `traj2task_audit` | 1,425 | 10 | 合格判定 | 无需 |
| [Traj2Task Builder](../src/general_rollout/benchmarks/traj2task_builder/README.md) | `traj2task_builder` | 3,092 | 10 | 构建通过 | 无需 |

### 历史训练版本

| 数据集 | 基准 ID | 库存 | 不同题数 | 主指标 | 判分并发 |
|---|---|---:|---:|---|---|
| [FineVision](../src/general_rollout/benchmarks/finevision/README.md) | `finevision` | 54,231 | 10 | 裁判正确 | 裁判 |
| [Nemotron RL Structured Outputs v2](../src/general_rollout/benchmarks/nemotron_rl_structured_outputs_v2/README.md) | `nemotron_rl_structured_outputs_v2` | 35,220 | 10 | 结构通过 | 无需 |
| [SWE-smith Multilingual](../src/general_rollout/benchmarks/swe_smith_multilingual/README.md) | `swe_smith_multilingual` | 59,644 | 4 | 测试通过 | 独立验证 |
| [UltraTerminal](../src/general_rollout/benchmarks/ultraterminal/README.md) | `ultraterminal` | 778 | 1 | 测试通过 | 独立验证 |

### 独立基准

| 数据集 | 基准 ID | 库存 | 不同题数 | 主指标 | 判分并发 |
|---|---|---:|---:|---|---|
| [AIME 2026](../src/general_rollout/benchmarks/aime_2026/README.md) | `aime_2026` | 30 | 10 | 等价匹配 | 无需 |
| [GPQA Diamond](../src/general_rollout/benchmarks/gpqa_diamond/README.md) | `gpqa_diamond` | 198 | 10 | 选项正确 | 无需 |
| [GSM8K](../src/general_rollout/benchmarks/gsm8k/README.md) | `gsm8k` | 1,319 | 10 | 灵活提取 | 无需 |
| [HMMT Feb 2026](../src/general_rollout/benchmarks/hmmt_feb_2026/README.md) | `hmmt_feb_2026` | 33 | 10 | 等价匹配 | 无需 |
| [MATH-500](../src/general_rollout/benchmarks/math_500/README.md) | `math_500` | 500 | 10 | 等价匹配 | 无需 |
| [MMLU-Pro](../src/general_rollout/benchmarks/mmlu_pro/README.md) | `mmlu_pro` | 12,032 | 10 | 选项正确 | 无需 |
| [SWE-bench Pro V2 HARD-51](../src/general_rollout/benchmarks/swe_bench_pro_v2_hard_51/README.md) | `swe_bench_pro_v2_hard_51` | 51 | 10 | 测试通过 | 独立验证 |
