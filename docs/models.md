# 登记和切换模型

[首次使用](../README.md#首次使用)时，`uv run rollout setup` 创建 `.private/config.yaml`。只编辑这一份文件。把原生 `models.json` 的 `providers` 对象写成等价的 YAML，保留所有字段名、层级和数组。不要把密钥写入仓库中的[脱敏模板](../config.example.yaml)。

## 新增服务

在已有的 `providers` 下加入下例的 `lab` 项，与 `ds_flash_1214_gateway` 同级。将地址、密钥和模型信息换成服务实际提供的值。已有服务新增模型时，直接在该服务的 `models` 数组中追加对象。

```yaml
  lab:
    baseUrl: https://inference.example.org/v1
    apiKey: ""
    api: openai-completions
    authHeader: true
    compat:
      supportsDeveloperRole: false
      supportsReasoningEffort: true
    models:
      - id: reasoner-v1
        reasoning: true
        thinkingLevelMap:
          max: high
        compat:
          maxTokensField: max_tokens
```

- `baseUrl` 填开发机和沙盒都能访问的完整 HTTPS 服务根地址。程序原样使用该地址，不会补路径。请把凭据放在原生凭据字段中，避免写入 URL。
- `id` 使用服务提供的原始模型 ID。所有 provider 中只能有一项与本次 `--model` 完全匹配，区分大小写。框架按 provider 管理共享额度。
- 请求只包含命中的 provider 和模型。原生扩展字段随模型传递。v2 依[配方](../recipes/general_eval_v2/recipe.json)指定推理等级 `max`、temperature 和 top_p 为 1。闭卷上下文和最大输出分别为 400,000 和 262,144，工具题的最大输出为 65,536。AbraNext 工具题上下文为 320,000，AbraLite 由锁定构建提供 360,000 的窗口。请按服务实际能力填写 `thinkingLevelMap`。
- 含图的 HLE-Diamond 和 MMMU-Pro 要求模型支持图片。如果声明了 `input`，请确认包含 `image`。Lite 在图片任务中为未声明 `input` 的模型补充文本和图片输入能力。
- BrowseComp-Plus、HLE-Diamond、AA-LCR 和 AA-Omniscience 固定使用 `ds_flash_1214_gateway` 的 `deepseek-v4.1-flash-1214` 判分。更换作答模型时保留该项及其令牌。

## 选择模型

先查看登记结果，再按原始 ID 检查。预检不会调用模型。真实令牌有效性和请求兼容性在正式运行时验证。

```bash
uv run rollout models
uv run rollout doctor --model reasoner-v1 --online
```

每个新批次都要显式指定三个参数。以下命令会提交正式评测，按本批获准额度填写并发数。

```bash
uv run rollout run --name lab-eval --model reasoner-v1 --slots 32
```

恢复已有批次时保持服务、模型和配方不变，按[中断恢复](../README.md#中断恢复)执行。
