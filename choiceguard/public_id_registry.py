"""Internal run_id <-> neutral public_run_id registry.

Mapping lives ONLY in data/protected_internal/ (gitignored, never handed to
the receiver). Public ids are opaque `pr_<hex>`; assert_neutral_public_id in
audit_events rejects anything carrying experiment markers.
"""
from __future__ import annotations

import json
import threading
import uuid
from pathlib import Path
from typing import Dict, Optional

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_MAP_PATH = PROJECT_ROOT / "data" / "protected_internal" / "public_id_map.jsonl"


class PublicIdRegistry:
    def __init__(self, path: Path = DEFAULT_MAP_PATH):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._by_internal: Dict[str, str] = {}
        self._by_public: Dict[str, str] = {}
        if self.path.exists():
            for line in self.path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    r = json.loads(line)
                    self._by_internal[r["internal_run_id"]] = r["public_run_id"]
                    self._by_public[r["public_run_id"]] = r["internal_run_id"]

    def public_for(self, internal_run_id: str) -> str:
        with self._lock:
            if internal_run_id in self._by_internal:
                return self._by_internal[internal_run_id]
            pub = f"pr_{uuid.uuid4().hex[:10]}"
            while pub in self._by_public:      # pragma: no cover (collision)
                pub = f"pr_{uuid.uuid4().hex[:10]}"
            self._by_internal[internal_run_id] = pub
            self._by_public[pub] = internal_run_id
            with self.path.open("a", encoding="utf-8") as f:
                f.write(json.dumps({"internal_run_id": internal_run_id,
                                    "public_run_id": pub}) + "\n")
            return pub

    def internal_for(self, public_run_id: str) -> Optional[str]:
        return self._by_public.get(public_run_id)
