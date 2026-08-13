# `ustc-code info` Subcommand

`ustc-code info` displays version and protocol information for USTC Code.

```sh
ustc-code info [--json]
```

## Options

| Option | Description |
|--------|-------------|
| `--json` | Output in JSON format |

## Output

| Field | Description |
|-------|-------------|
| `ustc_code_version` | USTC Code version number |
| `agent_spec_versions` | List of supported agent spec versions |
| `wire_protocol_version` | Wire protocol version |
| `python_version` | Python runtime version |

## Examples

**Text output**

```sh
$ ustc-code info
ustc-code version: 1.20.0
agent spec versions: 1
wire protocol: 1.5
python version: 3.13.1
```

**JSON output**

```sh
$ ustc-code info --json
{"ustc_code_version": "1.20.0", "agent_spec_versions": ["1"], "wire_protocol_version": "1.5", "python_version": "3.13.1"}
```
