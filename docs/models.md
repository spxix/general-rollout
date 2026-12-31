# 登记和切换模型

所有服务都在工作目录的 `.private/config.yaml` 中登记。首次执行 [`uv run rollout setup`](../README.md#首次使用) 自动生成该文件。保留默认服务 `ds_flash_1214_gateway`，BrowseComp-Plus、HLE-Diamond、AA-LCR 和 AA-Omniscience 使用它做[固定裁判](../recipes/general_eval_v2/recipe.json)。

## 新增服务

在现有的 `services` 下增加以下 `lab` 项，与 `ds_flash_1214_gateway` 同级。将示例地址、令牌、模型 ID 和推理等级换成实际值。这个示例使用兼容 OpenAI Chat Completions 的推理服务。

```yaml
  lab:
    url: https://inference.example.org/v1
    sandbox_url: https://sandbox.example.org/v1
    token: ""
    quota: lab-team
    api: openai-completions
    authHeader: true
    compat:
      supportsDeveloperRole: false
      supportsReasoningEffort: true
    models:
      candidate:
        id: reasoner-v1
        reasoning: true
        thinkingLevelMap: {max: high}
        compat:
          maxTokensField: max_tokens
```

| 字段 | 填写方式 |
|---|---|
| `lab`、`candidate` | 服务名和模型别名，只用字母、数字、下划线或短横线。别名全局唯一 |
| `url`、`sandbox_url` | 开发机和沙盒共用一个地址时删掉 `sandbox_url`。填写 HTTPS 服务根地址，末尾没有 `/v1` 或 `/v2` 时自动补 `/v1`。不要包含凭据、查询参数或聊天接口路径 |
| `token` | 两个地址共用的密钥。用引号包裹，直接在私有文件中编辑 |
| `quota` | 共享同一额度的服务使用相同名称。与网关裁判共用额度时填 `ds_flash_1214_gateway`。多个批次仍需分配各自的并发 |
| `id` | 服务实际接受的模型 ID。同一服务新增模型只需在 `models` 下追加一个别名及其能力，ID 在该服务内唯一 |
| `thinkingLevelMap`、`compat` | 将配方的 `max` 映射到支持的推理等级，并指定输出上限字段。需要回传推理内容时参考[默认模板](../config.example.yaml) |

v2 固定 temperature 和 top_p 为 1。闭卷的上下文和最大输出分别为 400,000 和 262,144，工具题为 320,000 和 65,536。服务需支持流式响应和相应参数，全套还需支持图片和多轮工具调用。若能力有限，可用 `--dataset` 选择支持的基准。修改评测协议请[新建配方](development.md#配方版本)。

## 切换模型

将 `defaults.model` 改成 `candidate` 即可切换默认模型。只对本次评测切换时可用命令行覆盖。先确认别名和预检结果。

```bash
uv run rollout models
uv run rollout doctor --model candidate --online
```

`model` 失败时核对所选服务、令牌格式和模型 ID，`judge` 失败时核对默认网关。预检不会调用模型，服务连通性、令牌有效性和真实请求兼容性在正式运行时验证。

以下命令会提交正式评测。切换模型时使用新批次名，既有批次继续使用原服务和协议。

```bash
uv run rollout run --name candidate-v2 --model candidate
```
