"""Context composition snapshot for the Chat sidebar panel.

Every unit here is the same conservative UTF-8 byte upper bound the input
filter already uses: the canonical JSON wire size of each protocol item plus
a fixed per-item allowance and the image quota. Values are never Provider
tokens, are never divided by the model window and are never scaled against a
Provider measurement (see PR-CTX-05). The snapshot is a bounded display
summary: it keeps short labels and item references, never full message bodies.
"""
from __future__ import annotations

import json
from typing import Any

from app.context_compaction.protocol import is_checkpoint

COMPOSITION_VERSION = 1
UNIT = "bytes-upper-bound"
ITEM_ALLOWANCE = 24
IMAGE_QUOTA = 8192
MAX_ENTRIES = 16
MAX_LABEL = 60
MAX_MESSAGE_PREVIEW = 40

_IMAGE_TYPES = frozenset({"input_image", "image_url", "image"})
_FILE_TOOLS = frozenset({"read_file", "list_files", "write_file", "patch_file"})
_SHELL_TOOLS = frozenset({"terminal", "run_command", "get_command_output", "cancel_command"})
_KERNEL_FILE_TOOLS = frozenset({
    "kernel_file_search", "kernel_file_read", "kernel_file_create", "kernel_file_write_text",
    "kernel_file_set_attribute", "kernel_file_grant_read", "kernel_fs_list",
})
_KERNEL_SHELL_TOOLS = frozenset({"kernel_shell_run", "kernel_shell_poll"})
_LABEL_KEYS = ("command", "path", "file_path", "pattern", "query", "reference",
               "execution_id", "name", "description")
_TEXT_BLOCKS = frozenset({"text", "input_text", "output_text"})
_MESSAGE_ROLES = frozenset({"user", "assistant", "system", "developer"})

BUCKET_ORDER = ("terminal", "files", "otherTools", "reasoning", "images", "messages", "compaction", "other")
_AGGREGATE_LABELS = {
    "reasoning": "思考",
    "images": "图片",
    "compaction": "历史摘要",
    "other": "其他协议项",
}


def _wire(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _bytes(text: str) -> int:
    return len(text.encode("utf8"))


def count_images(value) -> int:
    """Same image quota the input filter charges in `_upper_bound`."""
    if isinstance(value, dict):
        return int(value.get("type") in _IMAGE_TYPES) + sum(count_images(v) for v in value.values())
    return sum(count_images(v) for v in value) if isinstance(value, list) else 0


def item_units(item) -> int:
    """Wire bytes + fixed allowance + image quota for one protocol item."""
    return _bytes(_wire(item)) + ITEM_ALLOWANCE + count_images(item) * IMAGE_QUOTA


def _compact(text: Any, limit: int = MAX_LABEL) -> str:
    return " ".join(str(text or "").split())[:limit]


def classify_tool(name: Any) -> str:
    """Map a tool name to its session bucket (terminal / files / otherTools)."""
    normalized = str(name or "").strip().lower().replace(".", "_")
    if normalized in _FILE_TOOLS or normalized in _KERNEL_FILE_TOOLS:
        return "files"
    if normalized in _SHELL_TOOLS or normalized in _KERNEL_SHELL_TOOLS:
        return "terminal"
    return "otherTools"


def tool_label(name: Any, arguments: Any) -> str:
    """Short human label for one tool call: its command, path or first useful argument."""
    parsed = arguments
    if isinstance(arguments, str):
        try:
            parsed = json.loads(arguments)
        except (TypeError, ValueError):
            parsed = None
    if isinstance(parsed, dict):
        for key in _LABEL_KEYS:
            value = parsed.get(key)
            if isinstance(value, str) and value.strip():
                return _compact(value)
    return _compact(name) or "工具调用"


def _content_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(block.get("text", "") for block in content
                         if isinstance(block, dict) and block.get("type") in _TEXT_BLOCKS
                         and isinstance(block.get("text"), str))
    return ""


def _message_label(item: dict) -> str:
    preview = _compact(_content_text(item.get("content")), MAX_MESSAGE_PREVIEW)
    if preview:
        return preview
    return "用户消息" if item.get("role") == "user" else "助手消息"


class _SessionBuckets:
    """Accumulates bucket units and bounded entries while walking protocol items."""

    def __init__(self, tool_names: dict | None = None):
        self.tool_names = tool_names or {}
        self.units = {key: 0 for key in BUCKET_ORDER}
        self.items = {key: 0 for key in BUCKET_ORDER}
        self.entries: dict[str, dict[str, dict]] = {key: {} for key in BUCKET_ORDER}
        self.calls: dict[str, tuple[str, str, str]] = {}
        self._anonymous = 0

    def _entry(self, bucket: str, key: str, label: str) -> dict:
        entry = self.entries[bucket].get(key)
        if entry is None:
            entry = {"label": label or _AGGREGATE_LABELS.get(bucket, bucket), "units": 0, "count": 0}
            self.entries[bucket][key] = entry
        return entry

    def _add(self, bucket: str, key: str, label: str, units: int, *, ref: dict | None = None) -> None:
        created = key not in self.entries[bucket]
        entry = self._entry(bucket, key, label)
        if created:
            self.items[bucket] += 1
        entry["units"] += units
        entry["count"] += 1
        if ref:
            entry["ref"] = ref
        self.units[bucket] += units

    def _add_images(self, count: int) -> None:
        units = count * IMAGE_QUOTA
        self.units["images"] += units
        self.items["images"] += count
        entry = self._entry("images", "images", _AGGREGATE_LABELS["images"])
        entry["units"] += units
        entry["count"] += count

    def add(self, item: dict) -> None:
        base = _bytes(_wire(item)) + ITEM_ALLOWANCE
        images = count_images(item)
        if images:
            self._add_images(images)
        kind = item.get("type")
        if kind == "function_call":
            call_id = str(item.get("call_id") or item.get("id") or "")
            raw_name = str(item.get("name") or "")
            display = str(self.tool_names.get(raw_name) or raw_name)
            bucket = classify_tool(raw_name)
            label = tool_label(display, item.get("arguments"))
            self.calls[call_id] = (bucket, label, display)
            self._add(bucket, call_id or self._anonymous_key("call"), label, base,
                      ref={"kind": "tool", "callId": call_id, "toolName": display} if call_id else None)
        elif kind == "function_call_output":
            call_id = str(item.get("call_id") or "")
            known = self.calls.get(call_id)
            bucket, label, display = known if known else ("otherTools", _compact(call_id) or "工具输出", "")
            self._add(bucket, call_id or self._anonymous_key("output"), label, base,
                      ref={"kind": "tool", "callId": call_id, "toolName": display} if call_id else None)
        elif kind == "reasoning":
            self._add("reasoning", "reasoning", _AGGREGATE_LABELS["reasoning"], base)
        elif kind == "compaction" or is_checkpoint(item):
            self._add("compaction", "compaction", _AGGREGATE_LABELS["compaction"], base)
        elif item.get("role") in _MESSAGE_ROLES:
            self._add("messages", self._anonymous_key("message"), _message_label(item), base)
        else:
            self._add("other", "other", _AGGREGATE_LABELS["other"], base)

    def _anonymous_key(self, prefix: str) -> str:
        self._anonymous += 1
        return f"{prefix}:{self._anonymous}"

    def result(self) -> dict:
        buckets = []
        total = 0
        for key in BUCKET_ORDER:
            units = self.units[key]
            if units <= 0:
                continue
            total += units
            ranked = sorted(self.entries[key].values(), key=lambda entry: entry["units"], reverse=True)[:MAX_ENTRIES]
            public = []
            for entry in ranked:
                public.append({
                    "label": entry["label"],
                    "units": entry["units"],
                    **({"count": entry["count"]} if entry["count"] > 1 else {}),
                    **({"ref": entry["ref"]} if entry.get("ref") else {}),
                })
            buckets.append({"id": key, "units": units, "items": self.items[key], "entries": public})
        buckets.sort(key=lambda bucket: bucket["units"], reverse=True)
        return {"units": total, "buckets": buckets}


def session_composition(items, *, tool_names: dict | None = None) -> dict:
    """Buckets for the protocol items actually sent to the model."""
    buckets = _SessionBuckets(tool_names)
    for item in items if isinstance(items, list) else []:
        if isinstance(item, dict):
            try:
                buckets.add(item)
            except (TypeError, ValueError):
                # A non-serializable item is still present in the request; keep it
                # accounted for instead of dropping the whole snapshot.
                buckets._add("other", "other", _AGGREGATE_LABELS["other"], ITEM_ALLOWANCE)
    return buckets.result()


def rules_composition(sections, tools) -> dict:
    """Instruction sections and tool schemas, in the same upper-bound units."""
    merged: dict[str, dict] = {}
    order: list[str] = []
    for section_id, text in sections or ():
        if not isinstance(text, str) or not text:
            continue
        units = _bytes(text)
        if not section_id:
            continue
        if section_id not in merged:
            merged[section_id] = {"id": str(section_id), "units": 0}
            order.append(section_id)
        merged[section_id]["units"] += units
    entries = [merged[key] for key in order]
    total = sum(entry["units"] for entry in entries)
    if tools:
        units = _bytes(_wire(tools))
        entries.append({"id": "tools", "units": units, "count": len(tools)})
        total += units
    return {"units": total, "sections": entries}


def build_context_composition(items, sections, tools, *, tool_names: dict | None = None) -> dict:
    """Bounded composition snapshot for one model input."""
    return {
        "version": COMPOSITION_VERSION,
        "unit": UNIT,
        "session": session_composition(items, tool_names=tool_names),
        "rules": rules_composition(sections, tools),
    }
