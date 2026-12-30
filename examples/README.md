# 本机配置

将 `environment.json`、`models.json` 复制到工作目录的 `.private/`。服务文件按 `service.env.example` 的格式写入 `.private/llm/<服务名>.env`，目录权限 0700，文件权限 0600。令牌只写在该文件内。可增加 `sandbox_url` 区分沙盒与开发机的地址。

`environment.json` 记录 eval-pre 身份、分析机和模型别名。`host_key` 采用已核实的 SSH 主机公钥，形如 `ssh-ed25519 AAAA…`，登录密码放在 `.private/analysis-ssh.key`。作答与裁判若共用额度，指定相同的 `quota`。新增模型时在两个 JSON 中分别增加别名和同名服务下的模型能力，保留配方裁判档案。示例 `flash` 复用裁判服务进行作答，正式对比请按实际被测模型修改。
