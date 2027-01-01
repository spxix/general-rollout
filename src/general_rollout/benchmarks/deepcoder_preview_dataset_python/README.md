# DeepCoder Preview Dataset Python

[发布来源](https://huggingface.co/datasets/agentica-org/DeepCoder-Preview-Dataset/tree/177913a7bd43791646ef6a43645caa3c871ab3db) · [版本锁](source.lock.json) · [数据准备](prepare.py) · [适配与判分](adapter.py)

train 的 PrimeIntellect、TACO 与 LiveCodeBench v5，Python 函数及标准输入输出。库存 23,894 题。从[授权快照](../../../../docs/datasets.md)导入，保持原有访问范围。

验收按种子 20270101 从合格库存均匀抽取 10 道不同题。主指标为测试通过。从原答中提取代码，离线容器中的 rLLM 验证器执行锁定测试。
