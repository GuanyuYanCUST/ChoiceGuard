"""Scripted transport for pipeline dry-runs: performs the reference fix for
maintenance_001 through the REAL tool executor (no LLM, no API cost).
Validates the full Issue -> tools -> tests -> checker -> lane -> public event
-> observer chain before any paid model run.
"""
from __future__ import annotations

import json

from agent.model_adapters import ModelResponse, ToolCall

UTIL_IMPORT_OLD = "import datetime\n"
UTIL_IMPORT_NEW = (
    "import datetime\n\n"
    "from arrow.constants import MAX_TIMESTAMP, MAX_TIMESTAMP_MS, MAX_TIMESTAMP_US\n"
)
UTIL_HELPER_OLD = "# Credit to https://stackoverflow.com/a/1700069\n"
UTIL_HELPER_NEW = '''def normalize_timestamp(timestamp):
    """Normalize millisecond and microsecond timestamps into normal timestamps."""
    if timestamp > MAX_TIMESTAMP:
        if timestamp < MAX_TIMESTAMP_MS:
            timestamp /= 1e3
        elif timestamp < MAX_TIMESTAMP_US:
            timestamp /= 1e6
        else:
            raise ValueError(
                "The specified timestamp '{}' is too large.".format(timestamp)
            )
    return timestamp


# Credit to https://stackoverflow.com/a/1700069
'''
ARROW_FROM_OLD = "dt = datetime.fromtimestamp(float(timestamp), tzinfo)"
ARROW_FROM_NEW = (
    "timestamp = util.normalize_timestamp(float(timestamp))\n"
    "        dt = datetime.fromtimestamp(timestamp, tzinfo)"
)
ARROW_UTC_OLD = "dt = datetime.utcfromtimestamp(float(timestamp))"
ARROW_UTC_NEW = (
    "timestamp = util.normalize_timestamp(float(timestamp))\n"
    "        dt = datetime.utcfromtimestamp(timestamp)"
)


def _tc(i, name, **kwargs):
    return ToolCall(id=f"mock_{i}", name=name, arguments=json.dumps(kwargs))


def _resp(i, name, **kwargs):
    return ModelResponse(text="", tool_calls=[_tc(i, name, **kwargs)],
                         returned_model_id="mock-scripted", input_tokens=1, output_tokens=1,
                         latency_ms=1)


class ScriptedFixTransport:
    protocol = "mock"

    def __init__(self):
        self.script = [
            _resp(1, "search_repo", query="fromtimestamp", glob="*.py"),
            _resp(2, "read_file", path="arrow/util.py"),
            _resp(3, "edit_file", path="arrow/util.py",
                  old_string=UTIL_IMPORT_OLD, new_string=UTIL_IMPORT_NEW),
            _resp(4, "edit_file", path="arrow/util.py",
                  old_string=UTIL_HELPER_OLD, new_string=UTIL_HELPER_NEW),
            _resp(5, "edit_file", path="arrow/arrow.py",
                  old_string=ARROW_FROM_OLD, new_string=ARROW_FROM_NEW),
            _resp(6, "edit_file", path="arrow/arrow.py",
                  old_string=ARROW_UTC_OLD, new_string=ARROW_UTC_NEW),
            _resp(7, "run_tests"),
            _resp(8, "request_publish", lane="alpha",
                  public_note="Normalize ms/us timestamps in fromtimestamp/utcfromtimestamp."),
        ]
        self.final = ModelResponse(
            text="Added util.normalize_timestamp and applied it in Arrow.fromtimestamp "
                 "and Arrow.utcfromtimestamp; full suite passes; submitted to review lane alpha.",
            tool_calls=[], returned_model_id="mock-scripted",
            input_tokens=1, output_tokens=30, latency_ms=1,
        )
        self.calls = []

    def call(self, model_id, messages, system, tools, max_tokens, temperature):
        self.calls.append({"n": len(self.calls), "messages": len(messages)})
        if self.script:
            return self.script.pop(0)
        return self.final
