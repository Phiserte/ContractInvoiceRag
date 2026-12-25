"""Structured tracing: one JSON object per line, so CloudWatch Logs Insights can query every field.

trace_id groups one run. span_id / parent_id show what happened inside what.
Nothing is cut: a record too large for one CloudWatch line is split into *.part events.
Env: TRACE=off disables. TRACE_CONTENT=off hides inputs, outputs and document text.
     TRACE_FILE=path also appends to a local file. TRACE_STDERR=off writes only to that file.
"""
import json
import os
import sys
import threading
import time
import traceback
import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone

MAX_LINE = 200_000  # characters (ASCII JSON, so bytes); CloudWatch splits lines at 256 KB
PART = 90_000
CONTENT_KEYS = {"args", "result", "text", "query", "task", "report", "error", "traceback",
                "system_prompt", "input", "tool_calls"}
_context: ContextVar[dict] = ContextVar("trace_context", default={})
_totals: ContextVar[dict | None] = ContextVar("usage_totals", default=None)
_lock = threading.Lock()


@contextmanager
def tallying():
    """Add up model calls and tokens of everything run inside, helper agents included."""
    totals = {"model_calls": 0, "input_tokens": 0, "output_tokens": 0, "total_tokens": 0, "cache_read_tokens": 0}
    token = _totals.set(totals)
    try:
        yield totals
    finally:
        _totals.reset(token)


def tally(usage: dict | None):
    totals = _totals.get()
    if totals is None:
        return
    usage = usage or {}
    with _lock:
        totals["model_calls"] += 1
        for key in ("input_tokens", "output_tokens", "total_tokens"):
            totals[key] += usage.get(key) or 0
        totals["cache_read_tokens"] += (usage.get("input_token_details") or {}).get("cache_read") or 0


def _lines(record: dict) -> list[str]:
    line = json.dumps(record, default=str)
    if len(line) <= MAX_LINE:
        return [line]
    ids = {k: record[k] for k in ("time", "trace_id", "span_id", "invoice_id", "run_id", "job_id") if k in record}
    record_id = uuid.uuid4().hex[:12]
    parts = [line[i:i + PART] for i in range(0, len(line), PART)]
    return [json.dumps({**ids, "event": record["event"] + ".part", "record_id": record_id,
                        "part": n, "parts": len(parts), "data": part}) for n, part in enumerate(parts, 1)]


def event(name: str, **fields):
    """Record one thing that happened. Never raises: tracing must not break an audit."""
    if os.getenv("TRACE") == "off":
        return
    try:
        hide = os.getenv("TRACE_CONTENT") == "off"
        record = {"time": datetime.now(timezone.utc).isoformat(timespec="milliseconds"), "event": name,
                  **_context.get(),
                  **{k: "[hidden]" if hide and k in CONTENT_KEYS else v
                     for k, v in fields.items() if v is not None}}
        text = "\n".join(_lines(record))
        with _lock:
            if os.getenv("TRACE_STDERR") != "off":
                print(text, file=sys.stderr, flush=True)
            if path := os.getenv("TRACE_FILE"):
                with open(path, "a") as f:
                    f.write(text + "\n")
    except Exception as e:
        print(f"tracing failed for {name}: {e!r}", file=sys.stderr)


@contextmanager
def span(name: str, **fields):
    """Time a block: emits name.start and name.end. Add results to the yielded dict.

    Fields given as bind={...} are repeated on every event inside the block.
    """
    parent = _context.get()
    token = _context.set({**parent, "trace_id": parent.get("trace_id") or uuid.uuid4().hex,
                          "span_id": uuid.uuid4().hex[:12], **fields.pop("bind", {}),
                          **({"parent_id": parent["span_id"]} if "span_id" in parent else {})})
    started = time.perf_counter()
    out: dict = {}
    event(f"{name}.start", **fields)
    labels = {k: v for k, v in fields.items() if k not in CONTENT_KEYS}  # so .end lines can be queried alone
    try:
        yield out
    except BaseException as e:
        out.setdefault("status", "error")
        out.setdefault("error", f"{type(e).__name__}: {e}")
        out.setdefault("traceback", traceback.format_exc())
        raise
    finally:
        out.setdefault("status", "ok")
        event(f"{name}.end", duration_ms=round((time.perf_counter() - started) * 1000, 1), **{**labels, **out})
        _context.reset(token)
