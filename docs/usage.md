# 使用说明

## 配置

```text
<项目根>/
  tools/<name>.yaml   工具说明与参数 JSON Schema
  cases/<id>.yaml     用例、候选工具与预期调用
  models.yaml         模型别名、模型名、适配器、地址与凭据环境变量名
```

`models.yaml` 中的可选字段：`temperature`、`max_tokens`、`supports_tools`、`supports_multiple_calls`。首版适配器固定为 `openai-compatible`。

## 命令

### check

```bash
toolcall-lab check <项目根|cases 目录|用例文件>
```

只读本地文件，列出有效用例数、工具引用与错误位置，不发起任何请求。配置有错误时退出码为 2。

### evaluate

```bash
toolcall-lab evaluate <用例文件> <固定响应 JSON> [--tools <目录>] [--model <标识>]
```

用固定响应离线评价一条用例，输出统一结果 JSON。通过退出码 0，可判定失败退出码 1，配置无效 2，响应不可读或运行出错 3。`--tools` 覆盖项目根目录下的工具定义目录。

### run

```bash
toolcall-lab run <用例文件|cases 目录|项目根> --model <别名> [--fixtures <目录>] [--out <目录>]
```

运行一个模型，`--model` 只接受一个模型别名；多模型对照请使用 `compare`。运行前会打印用例数、模型数与预计请求次数。提供 `--fixtures` 时从已存在的固定响应目录读取响应，不发起网络请求。

### compare

```bash
toolcall-lab compare <用例文件|cases 目录|项目根> --models <别名,别名> [--fixtures <目录>] [--out <目录>]
```

在相同用例集上逐个运行模型，按用例编号对齐。`--models` 不接受空列表或重复别名。终端输出摘要；指定 `--out` 时同时生成 `results.json` 与 `summary.md`。

## 固定响应格式

单条固定响应（`evaluate`）使用 `calls` 列表：

```json
{
  "finish_reason": "tool_calls",
  "calls": [
    {"name": "get_weather", "arguments": {"city": "上海"}}
  ]
}
```

`run` / `compare` 的 `--fixtures` 目录按 `<case_id>__<model_alias>.json` 查找，找不到时退回 `<case_id>.json`；两者都不存在时记为 `missing_fixture` 错误。文件内容可写 `{"error": "...", "error_kind": "timeout"}` 模拟请求失败。

## 退出码

| 退出码 | 含义 |
|---|---|
| 0 | 有效用例全部通过 |
| 1 | 有可判定失败 |
| 2 | 配置无效或无有效用例 |
| 3 | 请求、响应处理或报告写入出错 |

配置错误在发起请求前终止。部分结果失败且有运行错误时返回 3，报告保留两类结果。

## 示例

`examples/demo/` 是完整可复核的示例项目：4 条用例、4 个工具、2 个模型、8 个固定响应。其中 model-b 在 `demo_order` 上超时，用于演示覆盖率与共同样本对比。

```bash
toolcall-lab check examples/demo
toolcall-lab compare examples/demo --models model-a,model-b \
  --fixtures examples/demo/fixtures --out reports/demo
```
