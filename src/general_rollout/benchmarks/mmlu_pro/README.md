# MMLU-Pro

[发布来源](https://raw.githubusercontent.com/TIGER-AI-Lab/MMLU-Pro/f418b116db00b065c2aea046518d8fcf74d39872/evaluate_from_local.py) · [版本锁](source.lock.json) · [数据准备](prepare.py) · [适配与判分](adapter.py)

发布方测试划分，保留原始学科与同科示例。库存 12,032 题。按来源锁获取发布方材料。

验收按种子 20270101 从合格库存均匀抽取 10 道不同题。主指标为选项正确。沿用发布方五样例提示和选项提取。未能提取时计零，停用随机猜测。
