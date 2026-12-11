#!/usr/bin/env python3
"""
peek.py - show where an ssmp command and its output actually live.

This is a diagnostic, not a measurement. It prints nothing but structure.
READ-ONLY.

Usage:
    python3 peek.py
"""

import glob
import json
import os
import re

HOME = os.path.expanduser("~")
LOGS = os.path.join(HOME, "thesis", "logs")

TARGET_RUN = "a12_c2"
NEEDLE = re.compile(r"ssmp\s+(claim|read|release|promise)\s+\S", re.I)


def shape(v, depth=0, maxd=3):
    pad = "  " * depth
    if depth > maxd:
        return f"{pad}..."
    if isinstance(v, dict):
        out = [f"{pad}dict keys: {list(v.keys())[:14]}"]
        for k, x in list(v.items())[:6]:
            out.append(f"{pad}  '{k}':")
            out.append(shape(x, depth + 2, maxd))
        return "\n".join(out)
    if isinstance(v, list):
        out = [f"{pad}list, length {len(v)}"]
        if v:
            out.append(shape(v[0], depth + 1, maxd))
        return "\n".join(out)
    s = str(v).replace("\n", " ")
    return f"{pad}{type(v).__name__}: {s[:120]}"


def walk(node, path="$"):
    """Yield (json_path, string_value) for every string in the document."""
    if isinstance(node, dict):
        for k, v in node.items():
            yield from walk(v, f"{path}.{k}")
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from walk(v, f"{path}[{i}]")
    elif isinstance(node, str):
        yield path, node


def main():
    pat = os.path.join(LOGS, TARGET_RUN, "**", "*_traj.json")
    files = [p for p in sorted(glob.glob(pat, recursive=True))
             if "_full_traj" not in os.path.basename(p)]

    if not files:
        print(f"No trajectory found for {TARGET_RUN}. Looking wider.\n")
        files = [p for p in sorted(glob.glob(
            os.path.join(LOGS, "a*_c2", "**", "*_traj.json"), recursive=True))
            if "_full_traj" not in os.path.basename(p)][:1]
    if not files:
        print("No trajectory files at all under", LOGS)
        return

    path = files[0]
    print("=" * 74)
    print("FILE")
    print("=" * 74)
    print(" ", path.replace(HOME, "~"))
    print("  size:", os.path.getsize(path), "bytes")
    print()

    obj = json.load(open(path))

    print("=" * 74)
    print("TOP-LEVEL SHAPE")
    print("=" * 74)
    print(shape(obj, 0, 2))
    print()

    print("=" * 74)
    print("WHERE A REAL ssmp COMMAND APPEARS")
    print("=" * 74)
    print()
    hits = []
    for jpath, text in walk(obj):
        m = NEEDLE.search(text)
        if m:
            hits.append((jpath, text, m.start()))

    if not hits:
        print("  No string in this file contains a real ssmp command such as")
        print("  'ssmp claim <file>'. The commands are NOT recorded here.")
        print()
        print("  Listing every other file in this run's folder, in case the")
        print("  commands live somewhere else:\n")
        for p in sorted(glob.glob(os.path.join(LOGS, TARGET_RUN, "**", "*"),
                                  recursive=True))[:40]:
            if os.path.isfile(p):
                print(f"    {os.path.getsize(p):>10}  "
                      f"{p.replace(HOME, '~')}")
        return

    print(f"  {len(hits)} strings contain a real ssmp command.")
    print(f"  Showing the first 4, with their JSON path.\n")

    for jpath, text, pos in hits[:4]:
        print("  path :", jpath)
        lo = max(0, pos - 60)
        print("  text : ..." + " ".join(text[lo:pos + 220].split()) + "...")
        print()

    print("=" * 74)
    print("THE RECORD THAT CONTAINS THE FIRST COMMAND, IN FULL")
    print("=" * 74)
    print()
    first = hits[0][0]
    m = re.match(r"^\$((?:\.\w+|\[\d+\])*?)\[(\d+)\]", first)
    node = obj
    try:
        for token in re.findall(r"\.(\w+)|\[(\d+)\]", first):
            key, idx = token
            if key:
                node = node[key]
            else:
                node = node[int(idx)]
                if isinstance(node, dict):
                    parent = node
    except Exception:
        parent = None

    container = obj
    tokens = re.findall(r"\.(\w+)|\[(\d+)\]", first)
    chain = [obj]
    try:
        for key, idx in tokens:
            container = container[key] if key else container[int(idx)]
            chain.append(container)
    except Exception:
        pass

    record = None
    for node in reversed(chain):
        if isinstance(node, dict):
            record = node
            break

    if record is None:
        print("  Could not isolate the record. Full path was:", first)
        return

    dumped = json.dumps(record, indent=2, default=str)
    if len(dumped) > 2600:
        dumped = dumped[:2600] + "\n  ... truncated ..."
    print("  " + dumped.replace("\n", "\n  "))
    print()
    print("=" * 74)
    print("Send this whole output. It says which key holds the command and")
    print("which key holds its output, and the parser will be corrected.")
    print("=" * 74)


if __name__ == "__main__":
    main()
