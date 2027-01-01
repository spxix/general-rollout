# GSM8K

[发布来源](https://raw.githubusercontent.com/openai/grade-school-math/3101c7d5072418e28b9008a6636bde82a006892c/grade_school_math/data/test.jsonl) · [版本锁](source.lock.json) · [数据准备](prepare.py) · [适配与判分](adapter.py)

OpenAI 发布的测试划分。库存 1,319 题。按来源锁获取发布方材料。

验收按种子 20270101 从合格库存均匀抽取 10 道不同题。主指标为灵活提取。按 lm-evaluation-harness 的 flexible-extract 计主分，保留严格提取结果。
