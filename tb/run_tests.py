#!/usr/bin/env python3
"""用 cocotb_tools runner 跑 pyvip_axi 的自测.

用法::

    python3 tb/run_tests.py [verilator|icarus]          # 跑全部测试
    PYVIP_AXI_SEED=123 python3 tb/run_tests.py verilator # 指定随机种子
"""

import sys
import os
from pathlib import Path
from xml.etree import ElementTree

from cocotb_tools.runner import get_runner

ROOT = Path(__file__).resolve().parent.parent


def main():
    simulator = sys.argv[1] if len(sys.argv) > 1 else "verilator"

    sys.path[:0] = [str(ROOT / "tb"), str(ROOT)]
    if simulator == "verilator":
        os.environ.setdefault("CCACHE_DISABLE", "1")
    build_args = {"verilator": ["-Wno-fatal"], "vcs": ["-timescale=1ns/1ps"]}
    runner = get_runner(simulator)
    runner.build(
        sources=[ROOT / "tb" / "axi_vip_top.sv"],
        hdl_toplevel="axi_vip_top",
        build_dir=ROOT / "build" / simulator,
        build_args=build_args.get(simulator, []),
        parameters={"RW": 3},
        always=False,
    )
    xml = runner.test(
        test_module=["test_axi", "test_axi_checker"],
        hdl_toplevel="axi_vip_top",
        build_dir=ROOT / "build" / simulator,
        test_dir=ROOT / "build" / simulator,
    )
    result = ElementTree.parse(xml)
    if (not result.findall(".//testcase")
            or any(result.findall(f".//{tag}") for tag in ("failure", "error", "skipped"))):
        raise SystemExit(f"AXI self-tests failed: {xml}")


if __name__ == "__main__":
    main()
