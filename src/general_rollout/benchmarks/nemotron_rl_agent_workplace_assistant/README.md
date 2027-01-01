# Nemotron RL Agent Workplace Assistant

[发布来源](https://huggingface.co/datasets/nvidia/Nemotron-RL-agent-workplace_assistant/tree/17d18b4e0e1e3960777bd54b2691da0dd93f83ed) · [版本锁](source.lock.json) · [数据准备](prepare.py) · [适配与判分](adapter.py)

train 与 validation 的应用工具任务。库存 1,800 题。从[授权快照](../../../../docs/datasets.md)导入，保持原有访问范围。

验收按种子 20270101 从合格库存均匀抽取 10 道不同题。主指标为任务通过。根据真实工具会话或隔离运行的 NeMo Gym 检查器判定应用任务。
