#!/bin/bash
set -uo pipefail
ENV=/home/suzeyan/DME/dme-eswa/task_sets/envs/urllib3_env/bin/python
DL=/home/suzeyan/DME/dme-eswa/task_sets/repos_dl/urllib3-2.0.5
PR=/home/suzeyan/DME/dme-eswa/task_sets/repos/urllib3-2.0.5-pristine

"$ENV" -m pip install -q -i https://pypi.tuna.tsinghua.edu.cn/simple "tornado==6.4" || true

echo "== upstream test_retry.py on REAL 2.0.5 tree (baseline) =="
cd "$DL"
PYTHONPATH=src timeout 500 "$ENV" -m pytest test/test_retry.py -q -p no:cacheprovider -o addopts="" 2>&1 | tail -1

echo "== pristine integrity =="
if diff -q "$PR/src/urllib3/util/retry.py" "$DL/src/urllib3/util/retry.py" >/dev/null; then
  echo PRISTINE-BYTE-EXACT
else
  echo PRISTINE-DIFFERS
fi
