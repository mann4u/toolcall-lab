# T01–T16 验收记录

环境：macOS，Python 3.12.15（uv 虚拟环境 `.venv`），toolcall-lab 1.0.0。固定样例负责验证评测逻辑，真实模型请求负责验证接口兼容性；本记录中的在线部分为固定响应模拟，未使用真实密钥。

| 编号 | 操作 | 结果 | 证据 |
|---|---|---|---|
| T01 | 重复编号、未声明工具、空候选集 | 通过：明确文件与字段，零请求 | `tests/test_v01.py::test_t01_*` |
| T02 | 零次预期下返回空列表与一个调用 | 通过：区分通过和误调 | `test_t02_*` |
| T03 | 工具名错误、缺字段、错误类型 | 通过：分别定位失败层级 | `test_t03_*` |
| T04 | 上海、上海市、北京及布尔值与数字 | 通过：仅显式允许值通过，类型不混用 | `test_t04_*` |
| T05 | 上海杭州两次调用顺序颠倒 | 通过：判定不变，两个索引各用一次 | `tests/test_v02.py::test_t05_*` |
| T06 | 预期上海杭州，实返两次上海 | 通过：记录遗漏与重复，失败只计一次 | `test_t06_single_failure_count` |
| T07 | 宽松与严格预期同时接受上海 | 通过：找到完整配对，不因顺序失败 | `test_t07_*` |
| T08 | 两次相同预期只有一个实际调用 | 通过：只有一项匹配，另一项漏调 | `test_t08_*` |
| T09 | 四个用例乘两个模型，均可用 | 通过：发出八次请求，不发送预期字段 | `tests/test_v03.py::test_t09_*` |
| T10 | 一次超时，其他请求正常 | 通过：继续完成其余组合，超时单列 | `test_t10_*` |
| T11 | 完整响应参数损坏与响应截断 | 通过：前者参数失败，后者运行异常 | `test_t11_*` |
| T12 | 模型请求调用函数 | 通过：不触发函数执行或第二轮请求 | `test_t12_*` |
| T13 | 对照第 05 节样例生成三种报告 | 通过：共同样本与覆盖率一致 | `tests/test_v04.py::test_t13_three_reports_consistent` |
| T14 | 所有请求超时或共同样本为空 | 通过：无效分母显示暂无结果，JSON 为 null | `test_t14_*` |
| T15 | 参数含换行、竖线，输出目录不可写 | 通过：正确转义，写入失败明确提示并非零退出 | `test_t15_*` |
| T16 | 新环境安装、检查配置、运行测试 | 通过：CLI 可用，示例可复核，报告不含密钥 | 见下 |

## T16 复核步骤

```bash
uv venv --python 3.12 /tmp/tcl-venv
uv pip install --python /tmp/tcl-venv/bin/python -e ".[dev]"
/tmp/tcl-venv/bin/toolcall-lab check examples/demo
/tmp/tcl-venv/bin/toolcall-lab compare examples/demo --models model-a,model-b \
  --fixtures examples/demo/fixtures --out /tmp/tcl-report
/tmp/tcl-venv/bin/python -m pytest
```

预期：CLI 帮助与命令可用；`examples/demo` 检查通过（4 用例、4 工具、2 模型）；`compare` 退出码 3（model-b 在 `demo_order` 超时），报告保留失败与异常两类结果；报告中不含 `Bearer`、`api_key_env` 或密钥名。
