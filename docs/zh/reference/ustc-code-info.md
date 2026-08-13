# `ustc-code info` 子命令

`ustc-code info` 显示 USTC Code 的版本和协议信息。

```sh
ustc-code info [--json]
```

## 选项

| 选项 | 说明 |
|------|------|
| `--json` | 以 JSON 格式输出 |

## 输出内容

| 字段 | 说明 |
|------|------|
| `ustc_code_version` | USTC Code 版本号 |
| `agent_spec_versions` | 支持的 Agent 规格版本列表 |
| `wire_protocol_version` | Wire 协议版本 |
| `python_version` | Python 运行时版本 |

## 示例

**文本输出**

```sh
$ ustc-code info
ustc-code version: 1.20.0
agent spec versions: 1
wire protocol: 1.5
python version: 3.13.1
```

**JSON 输出**

```sh
$ ustc-code info --json
{"ustc_code_version": "1.20.0", "agent_spec_versions": ["1"], "wire_protocol_version": "1.5", "python_version": "3.13.1"}
```
