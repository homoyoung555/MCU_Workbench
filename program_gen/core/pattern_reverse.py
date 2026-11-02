"""Bounded reverse projection of Chroma ADDR_MAP page words.

Comments locate words, but never supply their values. Only the 32 PD9 data
symbols may differ; all other executable text must remain identical.
"""
from __future__ import annotations

import re


_MARKER = re.compile(r"ADDR_MAP\s+(\w+)\s+Word\[(\d+)\]\s*=\s*32'h([0-9A-Fa-f_]+)(?:\s*,.*)?$")
_VECTOR = re.compile(r"\s*\*([01HLX]+)\*\s*;\s*$")


def _parse(raw: bytes):
    # latin-1 is deliberately lossless: no undecodable byte is silently dropped.
    lines = raw.decode("latin-1").splitlines()
    code = [line.split("//", 1)[0].strip() for line in lines]
    text = "\n".join(code)
    headers = list(re.finditer(r"\bHEADER\s+([^;]+);", text))
    if len(headers) != 1:
        raise ValueError("Expected one HEADER pin declaration")
    pins = [p.strip() for p in headers[0][1].split(",")]
    if pins not in (["PD8", "PD9", "NRST"], ["PE5", "PE3", "NRST"]):
        raise ValueError("Unsupported HEADER; expected canonical clock/data/NRST pins")
    column = 1
    if len(re.findall(r"\bSPM_PATTERN\s*\([^()]+\)\s*\{", text)) != 1 or text.count("{") != 1 or text.count("}") != 1:
        raise ValueError("Expected one bounded SPM_PATTERN")
    body_start, body_end = text.index("{"), text.index("}")
    if body_end < body_start:
        raise ValueError("Invalid pattern body")
    words, occupied = {}, set()
    for start, line in enumerate(lines):
        if "ADDR_MAP" not in line:
            continue
        comment = line.split("//", 1)[1] if "//" in line else ""
        marker = _MARKER.fullmatch(comment.strip())
        if not marker:
            raise ValueError("Malformed ADDR_MAP marker")
        page, word = marker[1], int(marker[2])
        if page not in {"trim0", "trim1", "factory23", "option0", "option1", "ft"}:
            raise ValueError("Unsupported ADDR_MAP page")
        key = (page, word)
        if key in words or word > 63:
            raise ValueError("Duplicate or out of range ADDR_MAP word")
        if not (body_start < sum(len(c) + 1 for c in code[:start]) < body_end):
            raise ValueError("ADDR_MAP outside pattern body")
        bits, alphabet = [], None
        index = start - 1
        while len(bits) < 32:
            index += 1
            if index < len(lines) and (not code[index] or re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*:", code[index])):
                continue
            if index >= len(lines) or index in occupied:
                raise ValueError("Short or overlapping ADDR_MAP word")
            vector = _VECTOR.fullmatch(code[index])
            if not vector or len(vector[1]) != len(pins):
                raise ValueError("Data requires 32 explicit vectors without repeats")
            symbol = vector[1][column]
            current = "01" if symbol in "01" else "LH" if symbol in "LH" else None
            if current is None or (alphabet is not None and alphabet != current):
                raise ValueError("Unknown or mixed data symbols")
            alphabet = current
            bits.append(str(current.index(symbol)))
            occupied.add(index)
            chars = list(vector[1])
            chars[column] = "?"
            code[index] = "*" + "".join(chars) + "*;"
        annotated = int(marker[3].replace("_", ""), 16)
        if annotated > 0xFFFFFFFF:
            raise ValueError("Comment value exceeds 32 bits")
        words[key] = {"value": int("".join(bits), 2), "text": comment.strip(),
                      "annotated": annotated, "alphabet": alphabet}
    if not words or len({page for page, _ in words}) != 1:
        raise ValueError("Expected ADDR_MAP words for exactly one page")
    return words, [line for line in code if line]


def reverse_page_pattern(before: bytes, after: bytes) -> list[dict]:
    """Return changed words with integer before/after/XOR-mask and comment evidence.

    Raise ValueError for unsupported or ambiguous structure, including any
    executable change outside the mapped PD9 data. Comment stale flags compare
    annotated hex against actual vectors independently in each input.
    """
    old, old_structure = _parse(before)
    new, new_structure = _parse(after)
    if old.keys() != new.keys() or old_structure != new_structure:
        raise ValueError("Pattern structure changed outside mapped data")
    changes = []
    for (page, word), previous in old.items():
        current = new[page, word]
        if previous["alphabet"] != current["alphabet"]:
            raise ValueError("Pattern data direction changed")
        if previous["value"] == current["value"]:
            continue
        changes.append({"page": page, "word": word,
                        "before": previous["value"], "after": current["value"],
                        "mask": previous["value"] ^ current["value"],
                        "comment": {"before": previous["text"], "after": current["text"],
                                    "before_stale": previous["annotated"] != previous["value"],
                                    "after_stale": current["annotated"] != current["value"]}})
    return changes
