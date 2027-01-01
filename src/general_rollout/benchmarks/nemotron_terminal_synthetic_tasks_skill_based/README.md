# Nemotron Terminal Synthetic Tasks Skill Based

[发布来源](https://huggingface.co/datasets/nvidia/Nemotron-Terminal-Synthetic-Tasks/tree/7e53648e183cee7bcb0aed623cc91a121d37fa38) · [版本锁](source.lock.json) · [数据准备](prepare.py) · [适配与判分](adapter.py)

skill_based 子集，使用冻结的九个分包。库存 200,069 题。从[授权快照](../../../../docs/datasets.md)导入，保持原有访问范围。

验收按种子 20270101 从合格库存均匀抽取 10 道不同题。主指标为测试通过。使用独立 shell 工作区，仅在作答结束后注入发布方 pytest 测试。要求存在有效 CTRF 结果，测试收集异常进入复核。
