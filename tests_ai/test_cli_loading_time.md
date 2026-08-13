# CLI Loading Time

## `ustc_code/__init__.py` be empty

**Scope**

`ustc_code/__init__.py`

**Requirements**

The `ustc_code/__init__.py` file must be empty, containing no code or imports.

## No unnecessary import in `ustc_code/cli.py`

**Scope**

`ustc_code/cli.py`

**Requirements**

The `ustc_code/cli.py` file must not import any modules from `ustc_code` or `kosong`, except for `ustc_code.constant`, at the top level.

## As-needed imports in `ustc_code/app.py`

**Scope**

`ustc_code/app.py`

**Requirements**

The `ustc_code/app.py` file must not import any modules prefixed with `ustc_code.ui` at the top level; instead, UI-specific modules should be imported within functions as needed.

<examples>

```python
# top-level
from ustc_code.ui.shell import ShellApp  # Incorrect: top-level import of UI module

# inside function
async def run_shell_app(...):
    from ustc_code.ui.shell import ShellApp  # Correct: import as needed
    app = ShellApp(...)
    await app.run()
```

</examples>

## `--help` should run fast

**Scope**

No specific source file.

**Requirements**

The time taken to run `uv run ustc-code --help` must be less than 150 milliseconds on average over 5 runs after a 3-run warm-up.
