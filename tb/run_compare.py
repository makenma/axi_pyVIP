#!/usr/bin/env python3
"""双端对比的 Python 侧运行入口.

用法::

    python3 tb/run_compare.py [sv_events.log]     # 跑 Python 侧并对比
"""

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def run_python_side() -> Path:
    code = f"""
from pathlib import Path
from cocotb_tools.runner import get_runner
runner = get_runner("verilator")
runner.build(sources=[Path("{ROOT}/tb/axi_vip_top.sv")], hdl_toplevel="axi_vip_top",
             build_dir=Path("{ROOT}/build/verilator"), build_args=["-Wno-fatal"],
             always=False)
runner.test(test_module="compare_sv", hdl_toplevel="axi_vip_top",
            build_dir=Path("{ROOT}/build/verilator"), test_dir=Path("{ROOT}/build/verilator"))
"""
    result = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True, text=True, cwd=ROOT,
        env=None,
    )
    print(result.stderr[-2000:] if result.stderr else "", file=sys.stderr)
    out = ROOT / "build" / "verilator" / "py_events.log"
    out.write_text("\n".join(
        line for line in result.stdout.splitlines() if line.startswith("EVT")
    ) + "\n")
    return out


def main():
    py_log = run_python_side()
    if len(sys.argv) > 1:
        sv_log = Path(sys.argv[1])
        subprocess.run(
            [sys.executable, str(ROOT / "tb" / "compare_events.py"),
             str(sv_log), str(py_log)],
            check=False,
        )
    else:
        print(f"Python 事件日志: {py_log}")
        print("对比: python3 tb/compare_events.py <sv_events.log> "
              f"{py_log}")


if __name__ == "__main__":
    main()
