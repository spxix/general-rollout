# Nemotron RL Science v1 SO OpenQ No Tools

[发布来源](https://huggingface.co/datasets/nvidia/Nemotron-RL-Science-v1/tree/cc485d0ec5b53d430a43c756db0a4d6f00dc4cee) · [版本锁](source.lock.json) · [数据准备](prepare.py) · [适配与判分](adapter.py)

so_openq.jsonl 开放题，无工具。库存 59,805 题。从[授权快照](../../../../docs/datasets.md)导入，保持原有访问范围。

验收按种子 20270101 从合格库存均匀抽取 10 道不同题。主指标为裁判正确。采用 NeMo Gym 的提取与等价判定，使用完整最终回答，不开放工具。
