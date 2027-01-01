# InfographicVQA

[发布来源](https://huggingface.co/datasets/lmms-lab/DocVQA/tree/539088ef8a8ada01ac8e2e6d4e372586748a265e) · [版本锁](source.lock.json) · [数据准备](prepare.py) · [适配与判分](adapter.py)

DocVQA 发布包的 InfographicVQA 配置，train 信息图问答。库存 4,354 题。从[授权快照](../../../../docs/datasets.md)导入，保持原有访问范围。

验收按种子 20270101 从合格库存均匀抽取 10 道不同题。主指标为ANLS。用 Pix2Struct 计算小写归一化后的归一化编辑距离相似度，保留部分分。
