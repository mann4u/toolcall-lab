# toolcall-lab

评测模型第一轮工具调用决策：是否该调用、选对工具、参数是否正确。首版只评价第一轮调用，不执行函数、不回传模拟结果，也不评价最终自然语言答案。

## 当前进度：v0.1（配置与离线判定）

- 本地配置检查：`tools/`、`cases/`、`models.yaml` 的加载、严格校验与引用检查。
- 离线判定：零次调用与单次调用，含工具名、参数 JSON 语法、必填字段、类型约束、`equals` / `one_of` 取值断言。
- 退出码：0 全部通过；1 有可判定失败；2 配置无效；3 响应或运行出错。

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

# 运行测试
.venv/bin/python -m pytest
```

## 目录

```text
src/toolcall_lab/
  cli.py          命令行入口
  config/         YAML 加载、严格校验、引用检查
  evaluation/     响应标准化、参数断言、一对一配对
tools/            工具定义与参数 JSON Schema
cases/            测试问题与预期
models.yaml       模型配置示例（不含凭据）
tests/fixtures/   固定模型响应
docs/             说明文档
```

详细设计与验收矩阵见 `PLAN.md`（本地文件，不纳入版本库）。
