# 登记和切换模型

[首次使用](../README.md#首次使用)时，`uv run rollout init` 创建 `.private/config.yaml`。只编辑这一份文件。把原生 `models.json` 的 `providers` 对象写成等价的 YAML，保留所有字段名、层级和数组。不要把密钥写入仓库中的[脱敏模板](../config.example.yaml)。

## 新增服务

在已有的 `providers` 下加入下例的 `lab` 项，与 `simplex_gateway` 同级。将地址、密钥和模型信息换成服务实际提供的值。已有服务新增模型时，直接在该服务的 `models` 数组中追加对象。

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
- `id` 使用服务提供的原始模型 ID。同一 provider 内的 ID 必须唯一，不同 provider 可登记同名模型。`--provider` 和 `--model` 必须同时精确匹配，区分大小写。框架按 provider 管理共享额度。
- 请求只包含命中的 provider 和模型。原生扩展字段随模型传递。v2 依[配方](../recipes/general_eval_v2/recipe.json)指定推理等级 `max`、temperature 和 top_p 为 1。两种 Harness 共用同一预算。闭卷上下文和最大输出分别为 400,000 和 262,144。工具题上下文为 360,000，最大输出为 65,536，压缩预留为 32,768。请按服务实际能力填写 `thinkingLevelMap`。
- 含图的 HLE-Diamond 和 MMMU-Pro Vision-only 要求模型支持图片。如果声明了 `input`，请确认包含 `image`。Lite 在图片任务中为未声明 `input` 的模型补充文本和图片输入能力。
- BrowseComp-Plus、HLE-Diamond、AA-LCR v1.1 和 AA-Omniscience Public v1.1 固定使用 Simplex 网关的 `deepseek-v4.1-flash-1214` 判分。更换作答模型时保留该项及其令牌。

## 同一网关的多个模型

在 `providers.simplex_gateway.models` 数组中保留裁判模型，并追加网关实际提供的其他模型对象。每个对象分别声明原始 `id` 和模型能力。地址、密钥和 provider 级参数只填写一次，同一 provider 下的模型共享额度。运行时只发送被选中的模型及其所属 provider。

固定裁判独立按配方中的原始 ID 和服务地址摘要匹配。缺少匹配项或多个服务同时匹配时，运行前校验失败。provider 名称可以自定，改名后请使用新的评测名称。更换被测模型无需改名。网关专用请求头仅对匹配的网关地址生效。

## 选择模型

先查看登记结果。`run` 在提交前校验服务名、原始 ID、模型能力和所需裁判，不发送模型探测请求。

```bash
uv run rollout models
```

以下命令会提交全套评测。按[所选基准](../README.md#运行评测)和可用额度填写并发数。

```bash
uv run rollout run --name lab-eval --recipe general_eval_v2 --repo abralite \
  --provider lab --model reasoner-v1 --slots 32 \
  --judge-slots 4 --verification-slots 4
```

[恢复评测](../README.md#恢复评测)时保持服务、模型和配方不变。
