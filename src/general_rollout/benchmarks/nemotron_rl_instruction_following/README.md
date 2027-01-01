# Nemotron RL Instruction Following

[发布来源](https://huggingface.co/datasets/nvidia/Nemotron-RL-instruction_following/tree/bcdec57a62a1c817dfc7d1796efd6838b4a173e1) · [版本锁](source.lock.json) · [数据准备](prepare.py) · [适配与判分](adapter.py)

instruction_following.jsonl 指令遵从任务。库存 43,805 题。从[授权快照](../../../../docs/datasets.md)导入，保持原有访问范围。

验收按种子 20270101 从合格库存均匀抽取 10 道不同题。主指标为约束通过。在隔离的 NeMo Gym 环境运行原始指令校验，保留逐条布尔结果及复判证据。
