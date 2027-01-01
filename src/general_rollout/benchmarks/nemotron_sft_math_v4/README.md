# Nemotron-SFT-Math-v4

[发布来源](https://huggingface.co/datasets/nvidia/Nemotron-SFT-Math-v4/tree/6ff59db36a066c3382c1febb8d0b4a87d14320c6) · [版本锁](source.lock.json) · [数据准备](prepare.py) · [适配与判分](adapter.py)

全量 12 个训练分片中的高难数学题，按已冻结的标准答案与解题证据判分。库存 800 题。从[授权快照](../../../../docs/datasets.md)导入，保持原有访问范围。

验收按种子 20270101 从合格库存均匀抽取 10 道不同题。主指标为裁判正确。使用 NeMo-Skills 锁定版本的数学裁判模板，比较完整最终答案。裁判要求复核的题不计为错误。
