# ChartQA

[发布来源](https://huggingface.co/datasets/ahmed-masry/ChartQA/tree/af8b6f5c08c95085271561c2a3f9d15f2b5a9031) · [版本锁](source.lock.json) · [数据准备](prepare.py) · [适配与判分](adapter.py)

原始 train 图表问答，含人工与增强题。库存 18,137 题。从[授权快照](../../../../docs/datasets.md)导入，保持原有访问范围。

验收按种子 20270101 从合格库存均匀抽取 10 道不同题。主指标为宽松匹配。用 Pix2Struct 的 relaxed_correctness 对照原始标注，保留数值容差。
