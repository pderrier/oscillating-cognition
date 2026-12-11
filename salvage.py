"""Recover complete items from truncated or malformed JSON instead of dropping the whole reply."""
import json
import re
from typing import Optional

_decoder = json.JSONDecoder()


def loads(content: str) -> Optional[object]:
    """json.loads, then the outermost {...} or [...] block; None if neither parses."""
    if not content:
        return None
    try:
        return json.loads(content)
    except json.JSONDecodeError:
        pass
    for pattern in (r"\{.*\}", r"\[.*\]"):
        m = re.search(pattern, content, re.DOTALL)
        if m:
            try:
                return json.loads(m.group())
            except json.JSONDecodeError:
                continue
    return None


def array_items(content: str, key: Optional[str] = None) -> list:
    """Complete elements of the array under "key" (or the first top-level array), up to the
    first element cut off by truncation."""
    if not content:
        return []
    if key:
        m = re.search(r'"%s"\s*:\s*\[' % re.escape(key), content)
        if not m:
            return []
        pos = m.end()
    else:
        start = content.find("[")
        if start < 0:
            return []
        pos = start + 1
    out = []
    n = len(content)
    while pos < n:
        while pos < n and content[pos] in " \t\r\n,":
            pos += 1
        if pos >= n or content[pos] == "]":
            break
        try:
            value, pos = _decoder.raw_decode(content, pos)
        except json.JSONDecodeError:
            break
        out.append(value)
    return out


def string_field(content: str, key: str) -> Optional[str]:
    m = re.search(r'"%s"\s*:\s*' % re.escape(key), content or "")
    if not m:
        return None
    try:
        value, _ = _decoder.raw_decode(content, m.end())
        return value if isinstance(value, str) else None
    except json.JSONDecodeError:
        return None


def salvage(content: str, array_keys: list, string_keys: tuple = (), bool_keys: tuple = ()) -> dict:
    """Best-effort object from a truncated reply: every complete array element and field."""
    out = {}
    for k in array_keys:
        vals = array_items(content, k)
        if vals:
            out[k] = vals
    for k in string_keys:
        v = string_field(content, k)
        if v is not None:
            out[k] = v
    for k in bool_keys:
        m = re.search(r'"%s"\s*:\s*(true|false)' % re.escape(k), content or "")
        if m:
            out[k] = m.group(1) == "true"
    return out
