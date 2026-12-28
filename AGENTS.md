---
description: Core project rules for all AI assistants
---

### Critical rules in project:
- **Never use hard-coded values.** Always use `config.py`.
- **Never use os.path.** Use pathlib instead.
- **Never insert comments into the code.** Use docstrings instead.
- **The code must be fully modular**, which means using an object-oriented design. Use `modules` for it.
- **Minimum LOC.** The repository should contain the minimum possible number of lines of code.
- **Diagnose first, then fix.** Do not change working code for the sake of a hypothetical bug fix that has not been reproduced or confirmed. 

### Response style:
- Do not make assumptions. If you are unsure, ask - do not quess.
- Pause when confused: Identify the unclear points and ask for clarification.
- Be brief.
- If you notice unused code that you didnt introduce, mention it, but do not delete it.

### Сonfig use example:
Incorrect:
```python
SOME_MAGIC_VALUE = 10
print(SOME_MAGIC_VALUE)
```
Do this instead:
```yaml
some_magic_value: 10
```
```python
from . import config

print(config.cfg.some_magic_value)
```

### After changes:
- `ruff check --fix` and fix problems that were not resolved automatically
- `ruff format`
