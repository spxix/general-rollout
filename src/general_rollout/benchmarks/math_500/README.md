# MATH-500

[发布来源](https://media.githubusercontent.com/media/openai/prm800k/7ecc794703b2877f63226f2477a49b34f9b25163/prm800k/math_splits/test.jsonl) · [版本锁](source.lock.json) · [数据准备](prepare.py) · [适配与判分](adapter.py)

OpenAI PRM800K 发布的 MATH-500 测试题。库存 500 题。按来源锁获取发布方材料。

验收按种子 20270101 从合格库存均匀抽取 10 道不同题。主指标为等价匹配。隔离加载 LightEval 的 MATH-500 原题模板和数学等价判分器。
