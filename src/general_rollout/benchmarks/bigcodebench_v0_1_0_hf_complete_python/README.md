# BigCodeBench v0.1.0 HF Complete Python

[发布来源](https://huggingface.co/datasets/bigcode/bigcodebench/tree/b74c0d0bf70d2c0bc459be537895cca163007f1a) · [版本锁](source.lock.json) · [数据准备](prepare.py) · [适配与判分](adapter.py)

v0.1.0_hf 分区的 complete_prompt，离线 Python 函数题。库存 1,084 题。从[授权快照](../../../../docs/datasets.md)导入，保持原有访问范围。

验收按种子 20270101 从合格库存均匀抽取 10 道不同题。主指标为测试通过。从首份回答提取 Python 程序，在隔离容器中执行锁定的函数测试。
