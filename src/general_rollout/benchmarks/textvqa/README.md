# TextVQA

[发布来源](https://huggingface.co/datasets/facebook/textvqa/tree/adeddaaa993f9f09c7ba460762c03628f37aa298) · [版本锁](source.lock.json) · [数据准备](prepare.py) · [适配与判分](adapter.py)

textvqa 配置的 train 自然场景文字问答。库存 21,951 题。从[授权快照](../../../../docs/datasets.md)导入，保持原有访问范围。

验收按种子 20270101 从合格库存均匀抽取 10 道不同题。主指标为VQA准确率。使用 MMF 的 TextVQAAccuracyEvaluator 和全部十份投票标注，保留部分分。
