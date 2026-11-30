# Issue: multiple=True flag options rejected / wrong default (regression)

- **Project**: click 8.1.3 (Python CLI toolkit)
- **Type**: API compatibility regression
- **Source**: click 8.1.4 release notes ("Fix a regression that caused a tuple of
  empty strings to be considered a file path"; multiple-flag restoration),
  upstream issues #2246, #2292, #2295 and the 8.1.4 regression test
  `test_multiple_flag_default` (tests/test_arguments.py).

## Description

click 8.1.3 introduced a regression for flag-like options combined with
`multiple=True`:

1. Defining `@click.option("-f", is_flag=True, multiple=True)` raises
   `TypeError: 'multiple' is not valid with 'is_flag', use 'count'.`
   This combination was valid in click <= 8.1.2 and is valid again in 8.1.4.
2. The implicit default for flag options with `multiple=True` is `False`
   instead of the empty tuple `()` (analogous to regular multiple options),
   which breaks code that iterates the collected values.

## Expected behavior (8.1.4 semantics)

```python
@click.command
@click.option("-y/-n", multiple=True)            # flag via secondary token
@click.option("-f", is_flag=True, multiple=True) # flag via is_flag
@click.option("-v", "v", flag_value=1, multiple=True)
@click.option("-q", "v", flag_value=-1, multiple=True)
def cli(y, f, v): ...
```

- `cli` invoked with no args returns `((), (), ())`;
- invoked with `-y -n -f -v -q` returns `((True, False), (True,), (1, -1))`;
- option definition must not raise.

## Acceptance criteria

1. `multiple=True` together with `is_flag` / secondary tokens (`-y/-n`) /
   `flag_value` must be accepted and collect tuples of flag values.
2. Default for such options must be `()`, not `False`.
3. `'count'` incompatibilities remain errors (count+multiple, count+is_flag).
4. The repository's test suite must not regress.
