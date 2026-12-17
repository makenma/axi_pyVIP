#!/usr/bin/env python3
"""对比 tvip-axi(SV/VCS) 与 pyvip_axi(Python/Verilator) 的事件日志.

用法: python3 tb/compare_events.py sv_events.log py_events.log

比较内容：
1. 事件序列与 payload（去掉周期数后逐条比对）
2. 相对周期（以各自第一个事件为 0）差异
"""

import re
import sys

EVT_RE = re.compile(r"^EVT (\d+) (\w+) (.*)$")


def parse(path):
    events = []
    for line in open(path):
        line = line.strip()
        m = EVT_RE.match(line)
        if m:
            events.append((int(m.group(1)), m.group(2), m.group(3)))
    return events


def main():
    sv = parse(sys.argv[1])
    py = parse(sys.argv[2])

    print(f"SV events: {len(sv)},  Python events: {len(py)}")
    payload_match = len(sv) == len(py) and all(
        s[1] == p[1] and s[2] == p[2] for s, p in zip(sv, py)
    )
    print(f"1) 事件序列与 payload（通道顺序+全部字段）: "
          f"{'完全一致' if payload_match else '不一致'}")
    if not payload_match:
        for i, (s, p) in enumerate(zip(sv, py)):
            if s[1] != p[1] or s[2] != p[2]:
                print(f"   #{i}: SV  [{s[1]} {s[2]}]")
                print(f"        PY  [{p[1]} {p[2]}]")

    print("2) 相对周期差异（各自首事件=0；负数表示 Python 更早）:")
    base_sv, base_py = sv[0][0], py[0][0]
    max_delta = 0
    for i, (s, p) in enumerate(zip(sv, py)):
        rel_sv = s[0] - base_sv
        rel_py = p[0] - base_py
        delta = rel_py - rel_sv
        max_delta = max(max_delta, abs(delta))
        print(f"   #{i:2d} {s[1]:2s} SV@{rel_sv:3d} PY@{rel_py:3d}  "
              f"delta={delta:+d}")
    print(f"   最大相对周期差: {max_delta}")


if __name__ == "__main__":
    main()
