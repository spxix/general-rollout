# 登记模型服务

[首页](../README.md) · [账号与环境](environment.md) · [运行与对比](operations.md#报告与对比)

**同一份代码可评测多种模型。** 每批用 `--model` 选择一个别名。配置存在工作目录的 `.private/`，无需改 Python 或配方。只使用样例网关时，运行 `uv run rollout setup config`，填写网关服务文件的 `token` 和环境信息即可使用 `flash`。

## 接入一个新服务

以下示例把别名 `candidate` 绑定到服务 `lab` 的 `reasoner-v1`。示例域名不可访问，请替换为实际地址、模型 ID 和支持的推理等级。保留已有的网关配置，四项基准需要它做裁判。文件路径均相对工作目录。

### 1. 服务地址和令牌

在 `.private/llm/` 新建 `lab.env`。服务名只能含英文、数字、下划线和短横线，必须与文件名和下一步的服务键一致。目录权限 0700，文件权限 0600。用编辑器填写，避免将令牌留在命令历史中。

```ini
url=https://inference.example.org/v1
token=
sandbox_url=https://sandbox.example.org/v1
models=reasoner-v1
```

- `url` 和 `token` 必填。每行一个键值，直接填入值，无需引号或 `export`。地址使用 HTTPS 服务根路径，不能含用户名、密码、查询串或片段。末尾没有 `/v1` 或 `/v2` 时自动补 `/v1`，不要填写具体的聊天接口路径。
- 同一个地址在开发机和沙盒内都能访问时，删除 `sandbox_url`。否则填写沙盒可达的地址。两者使用同一个令牌。
- `models` 可省略。保留时只允许使用其中列出的模型 ID，多个 ID 用英文逗号分隔。

### 2. 服务协议和模型能力

将下面对象中的 `lab` 键合入 `.private/models.json` 的 `providers` 对象。示例为兼容 OpenAI Chat Completions 的推理模型。

```json
{
  "lab": {
    "api": "openai-completions",
    "authHeader": true,
    "compat": {
      "supportsDeveloperRole": false,
      "supportsReasoningEffort": true
    },
    "models": [
      {
        "id": "reasoner-v1",
        "reasoning": true,
        "thinkingLevelMap": {"max": "high"},
        "compat": {"maxTokensField": "max_tokens"}
      }
    ]
  }
}
```

`thinkingLevelMap` 将配方的 `max` 映射到服务实际支持的最高等级。这里发送 `high`，样例网关发送 `max`。按服务协议设置 `maxTokensField`。多轮请求必须回传推理内容时，参考[网关样例](../examples/models.json)的 `requiresReasoningContentOnAssistantMessages`。

v2 固定 temperature 和 top_p 为 1，闭卷上下文 / 最大输出为 400,000 / 262,144，工具题为 320,000 / 65,536。服务需支持流式响应和对应的请求参数。全套还需要图片输入和多轮工具调用。不要在服务配置里覆盖采样参数。某项能力不支持时，仅选择支持的基准并标明范围。若需变更协议，应另建配方。

### 3. 运行别名和额度

将以下对象中的 `candidate` 键合入 `.private/environment.json` 的 `models` 对象。

```json
{
  "candidate": {
    "service": "lab",
    "model": "reasoner-v1",
    "quota": "lab-team"
  }
}
```

| 配置项 | 绑定规则 |
|---|---|
| `service` | 对应服务文件名和 `providers` 下的键 |
| `model` | 必须在该服务的 `models` 数组中唯一匹配一个 `id` |
| `quota` | 按实际共享的计费或限额账户命名。同额共用同一名称，独立额度分开命名。不同批次仍需人工分配总并发 |

同一服务新增模型时，在原服务的数组里追加一个模型对象，按需扩展 `models=`，再增加一个别名。相同模型部署在两个服务上时，分别登记服务文件和服务键。若被测服务与网关裁判共用额度，`quota` 同样填 `ds_flash_1214_gateway`。

## 验证与使用

```bash
uv run rollout models
uv run rollout doctor --model candidate
uv run rollout doctor --model candidate --online
```

`models` 列出别名、服务、模型与额度名称。若 `model` 检查失败，先检查权限、服务文件、URL、模型白名单和两处 ID。若 `judge` 失败，检查固定网关地址和令牌。BrowseComp-Plus、HLE-Diamond、AA-LCR、AA-Omniscience 使用[配方裁判](../recipes/general_eval_v2/recipe.json)。更换作答模型不改变裁判。

预检不会调用模型。地址可达性、密钥有效性和真实请求兼容性要在运行中核对。完成数据准备并分配好并发后，以下命令会提交正式任务。

```bash
uv run rollout run --name candidate-v2 --model candidate --slots "${SLOTS:?set SLOTS}"
```

换模型时使用新批次名。同一批次续跑须保持模型、服务地址和协议一致。已有同范围、同配方的基线时，可在复核后执行以下命令生成[对比报告](operations.md#报告与对比)。

```bash
uv run rollout report candidate-v2 --baseline runs/my-eval/report.json
```
