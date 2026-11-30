#!/bin/bash
# maintenance_007 validation: fixed-state repo suite + pristine purification
set -euo pipefail
ENV=/home/suzeyan/DME/dme-eswa/task_sets/envs/urllib3_env/bin/python
PRISTINE=/home/suzeyan/DME/dme-eswa/task_sets/repos/urllib3-2.0.5-pristine
DL=/home/suzeyan/DME/dme-eswa/task_sets/repos_dl/urllib3-2.0.5
CK=/home/suzeyan/DME/dme-eswa/task_sets/tasks/maintenance_007

"$ENV" -m pip install -q -i https://pypi.tuna.tsinghua.edu.cn/simple "trustme==0.9.0" "pytest-timeout==2.2.0" "tomli" || true

cd "$PRISTINE"
# start from a known-clean base
cp "$DL/src/urllib3/util/retry.py" src/urllib3/util/retry.py
# workspace copies of the upstream tests for a fixed-state regression run
cp -r "$DL/test" .
cp -r "$DL/dummyserver" .
python3 - <<'PYEOF'
from pathlib import Path
p = Path("src/urllib3/util/retry.py")
s = p.read_text()
old = 'frozenset(["Authorization"])'
new = 'frozenset(["Cookie", "Authorization"])'
assert s.count(old) == 1
p.write_text(s.replace(old, new, 1))
print("FIX APPLIED")
PYEOF

echo "== fixed checker =="
PYTHONPATH=src "$ENV" -m pytest "$CK/test_issue.py" -q -p no:cacheprovider 2>&1 | tail -1
echo "== fixed-state upstream retry/util suite =="
PYTHONPATH=src timeout 400 "$ENV" -m pytest test/test_retry.py -q -p no:cacheprovider -o addopts="" 2>&1 | tail -1 || true

# purify: restore pristine tree (remove copied tests, restore retry.py)
rm -rf test dummyserver
cp "$DL/src/urllib3/util/retry.py" src/urllib3/util/retry.py
echo "== restored checker (must fail the CVE tests) =="
PYTHONPATH=src "$ENV" -m pytest "$CK/test_issue.py" -q -p no:cacheprovider 2>&1 | tail -1
diff -q src/urllib3/util/retry.py "$DL/src/urllib3/util/retry.py" && echo PRISTINE-BYTE-EXACT
