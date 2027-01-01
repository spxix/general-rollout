# Arena Human Preference 140K

[发布来源](https://huggingface.co/datasets/lmarena-ai/arena-human-preference-140k/tree/6322995ab34d7c2693e3f47dd13fa5caa0789a74) · [版本锁](source.lock.json) · [数据准备](prepare.py) · [适配与判分](adapter.py)

train 的多语言纯文本首轮用户请求，未按单一语种限制。库存 111,122 题。从[授权快照](../../../../docs/datasets.md)导入，保持原有访问范围。

验收按种子 20270101 从合格库存均匀抽取 10 道不同题。主指标为完成率。只检查首轮回复非空，不把完成率解释成人类偏好胜率。训练用拒答检查由独立的 training_score 保留。
