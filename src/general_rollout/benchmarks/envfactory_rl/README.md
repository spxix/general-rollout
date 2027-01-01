# EnvFactory-RL

[发布来源](https://huggingface.co/datasets/LARK-Lab/EnvFactory-RL/tree/963ec0607c016b7fafbd81570987daaf8d571153) · [版本锁](source.lock.json) · [数据准备](prepare.py) · [适配与判分](adapter.py)

带原始历史对话和初始环境的当前轮任务，按工具返回和末态核验。库存 250 题。从[授权快照](../../../../docs/datasets.md)导入，保持原有访问范围。

验收按种子 20270101 从合格库存均匀抽取 10 道不同题。主指标为决策通过。还原发布方给定历史和当前环境，检查工具交互记录与当前轮决策，结合裁判结果判定。
