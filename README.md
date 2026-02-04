# toolcall-lab

评测模型第一轮工具调用决策：是否该调用、选对工具、参数是否正确。首版只评价第一轮调用，不执行函数、不回传模拟结果，也不评价最终自然语言答案。

## 版本 1.0

- 配置检查：`tools/`、`cases/`、`models.yaml` 的加载、严格校验与引用检查。
- 离线判定：零次、单次与多次工具调用；无序一对一匹配；`equals` / `one_of` 取值断言。
- 运行：OpenAI 兼容 Chat Completions 非流式适配器，顺序执行、关闭隐式重试、单任务错误隔离。
- 报告：终端摘要、`results.json`、`summary.md`，含通过率、覆盖率与共同样本对比。
- 退出码：0 全部通过；1 有可判定失败；2 配置无效；3 请求、响应处理或报告写入出错。

## 安装

```bash
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -e ".[dev]"
```

## 使用

```bash
# 只读本地文件，检查配置
.venv/bin/toolcall-lab check .

# 用固定响应离线评价一条用例
.venv/bin/toolcall-lab evaluate cases/weather_one_city.yaml tests/fixtures/responses/one_call_shanghai.json

# 用固定响应离线运行整个示例（不发起网络请求）
.venv/bin/toolcall-lab compare examples/demo --models model-a,model-b \
  --fixtures examples/demo/fixtures --out reports/demo

# 运行测试
.venv/bin/python -m pytest
```

真实请求需要在环境中设置 `models.yaml` 声明的凭据环境变量，例如 `MODEL_A_API_KEY`；凭据不会进入报告。

## 目录

```text
src/toolcall_lab/
  cli.py          命令行入口与退出码
  config/         YAML 加载、严格校验、引用检查
  adapters/       OpenAI 兼容适配器与固定响应适配器
  runner/         任务计划、顺序执行、运行编号
  evaluation/     响应标准化、参数断言、一对一配对
  reports/        统一汇总、终端、JSON、Markdown
tools/            工具定义与参数 JSON Schema
cases/            测试问题与预期
examples/demo/    不含凭据的公开示例（含固定响应）
models.yaml       模型配置示例
tests/fixtures/   固定模型响应
docs/             使用说明、计分说明、已知限制
```

更多说明见 `docs/usage.md`、`docs/scoring.md`、`docs/limitations.md`。
