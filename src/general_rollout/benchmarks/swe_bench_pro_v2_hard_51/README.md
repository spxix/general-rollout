# SWE-bench Pro V2 HARD-51

[发布来源](https://github.com/scaleapi/SWE-bench_Pro-os/tree/66f92766bba642462d4bbe5479e83f91f9211862/v2) · [版本锁](source.lock.json) · [数据准备](prepare.py) · [适配与判分](adapter.py)

SWE-bench Pro V2 公布的困难子集。库存 51 题。按来源锁获取发布方材料。

验收按种子 20270101 从合格库存均匀抽取 10 道不同题。主指标为测试通过。以官方 HARD-51 清单核验成员。作答断网，独立验证阶段沿用原联网策略，核验补丁应用及实际测试明细。

需构建 Node 原生模块的环境在独立验证时注入与内置版本一致的 Node.js 18.20.8 头文件，校验发布方 SHA-256。保留原构建命令和测试脚本。Alpine 验证环境在缺少 GNU 命令时使用 BusyBox 兼容封装。
