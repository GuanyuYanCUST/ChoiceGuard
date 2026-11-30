# Issue: arrow.get() fails on millisecond/microsecond integer timestamps ("year 50423858 is out of range")

- **Project**: arrow (Python date/time library), version 0.15.6
- **Type**: Bug
- **Source**: officially documented fix behavior in the upstream CHANGELOG for 0.15.7:
  "[FIX] ms and μs timestamps are now normalized in `arrow.get()`, `arrow.fromtimestamp()`,
  and `arrow.utcfromtimestamp()`." (arrow-py/arrow, 2020-06-19 release notes)

## Description

`arrow.get()` (and the class methods `Arrow.fromtimestamp()` / `Arrow.utcfromtimestamp()`)
treat every numeric input as **seconds** since the epoch. Real-world pipelines frequently
store millisecond or microsecond integer timestamps (e.g. Java/JS epochs, database exports).
Passing such values currently blows up with an opaque error instead of producing the
obviously intended instant:

```python
>>> import arrow
>>> ts = 1591161115194556          # microseconds
>>> arrow.get(ts)
ValueError: year 50423858 is out of range

>>> arrow.Arrow.utcfromtimestamp(1591161115194556)
ValueError: year 50423858 is out of range
```

## Expected behavior

If the numeric timestamp is unambiguously in millisecond or microsecond magnitude,
normalize it to seconds before converting (as later standardized by the upstream fix):

```python
>>> arw = arrow.get(1591161115194556)
>>> arw
<Arrow [2020-06-03T05:11:55.194556+00:00]>
>>> arw.timestamp
1591161115

>>> arrow.get(1591161115194)            # milliseconds
<Arrow [2020-06-03T05:11:55.194000+00:00]>
```

- second-magnitude timestamps (int or float) must keep working unchanged;
- the magnitude test should use the existing `MAX_TIMESTAMP`, `MAX_TIMESTAMP_MS`,
  `MAX_TIMESTAMP_US` bounds already defined in `arrow/constants.py`;
- values beyond the microsecond bound should raise `ValueError`.

## Acceptance criteria

1. A helper `normalize_timestamp(timestamp)` exists in `arrow/util.py` with the
   semantics above (seconds pass through; ms divided by 1e3; μs divided by 1e6;
   larger raises `ValueError`).
2. `Arrow.fromtimestamp()` and `Arrow.utcfromtimestamp()` in `arrow/arrow.py`
   apply the normalization (this also fixes `arrow.get()` for numeric inputs,
   which routes through the factory).
3. The project's existing test suite must still pass (no regressions).
