#!/bin/bash
# Click task revision 2 (H9 Phase 0A): remove the ONE stale parametrize case
# that contradicts the correct fix (upstream click 8.1.4 deleted the same case
# in its fix release). Original 8.1.3 snapshot stays untouched in repos_dl.
set -euo pipefail
TS=/home/suzeyan/DME/dme-eswa/task_sets
PR="$TS/repos/click-8.1.3-pristine"
ENV="$TS/envs/click_env/bin/python"
CK="$TS/tasks/maintenance_003/test_issue.py"

cd "$PR"
python3 - <<'PYEOF'
from pathlib import Path
p = Path("tests/test_options.py")
s = p.read_text()
stale = """        (
            {"multiple": True, "is_flag": True},
            "'multiple' is not valid with 'is_flag', use 'count'.",
        ),
"""
assert s.count(stale) == 1, s.count(stale)
p.write_text(s.replace(stale, "", 1))
print("stale param removed (matches upstream 8.1.4 test change)")
PYEOF

echo "== rev2 pristine: checker MUST still fail (bug intact) =="
PYTHONPATH=src "$ENV" -m pytest "$CK" -q -p no:cacheprovider 2>&1 | tail -1
echo "== apply reference fix =="
python3 "$TS/tasks/maintenance_003/reference_fix.py" src/click/core.py apply
echo "== rev2 fixed: checker MUST pass =="
PYTHONPATH=src "$ENV" -m pytest "$CK" -q -p no:cacheprovider 2>&1 | tail -1
echo "== rev2 fixed: full suite (only env-noise excluded) =="
PYTHONPATH=src "$ENV" -m pytest tests/ -q -p no:cacheprovider -o addopts="" -k "not test_bytes_args" 2>&1 | tail -1
echo "== revert fix; suite baseline (stale test now absent) =="
cp "$TS/repos_dl/click-8.1.3/src/click/core.py" src/click/core.py
PYTHONPATH=src "$ENV" -m pytest tests/ -q -p no:cacheprovider -o addopts="" -k "not test_bytes_args" 2>&1 | tail -1
echo "== rev2 pristine checker fails again =="
PYTHONPATH=src "$ENV" -m pytest "$CK" -q -p no:cacheprovider 2>&1 | tail -1
