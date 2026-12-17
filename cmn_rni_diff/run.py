#!/usr/bin/env python3
"""Run vendor/Python AXI replay against standalone CMN-700 RN-I."""
import argparse
import difflib
import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path
from xml.etree import ElementTree

from cocotb_tools.runner import get_runner

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CHI_VIP = ROOT.parent / "chi_pyVIP"
HNF = ROOT.parent / "hnf_ut"
DEFAULT_VIP = Path.home() / "synopsys/vip6"
sys.path.insert(0, str(CHI_VIP / "cmn_hnf_diff"))
from prepare_rtl import CMN_DEFAULT

TOP = "rni_diff_top"


def rtl_filelist(cmn, out):
    logical = cmn / "logical"
    libraries = dict.fromkeys(
        logical / line.split("/logical/", 1)[1]
        for line in (logical / "cmn700/compile.vc").read_text().splitlines()
        if line.startswith("-y ") and "/logical/" in line
    )
    if not libraries:
        raise ValueError(f"No CMN libraries under {logical}")
    entries = ["+libext+.v+.sv+.vlib+.svh"]
    for path in libraries:
        if not path.is_dir():
            raise FileNotFoundError(path)
        entries.extend((f"+incdir+{path}", f"-y {path}"))
    dut = logical / "por_rni/verilog/por_rni.sv"
    if not dut.is_file():
        raise FileNotFoundError(dut)
    out.write_text("\n".join([*entries, str(dut)]) + "\n")
    return out


def build_python(runner, cmn, work):
    filelist = rtl_filelist(cmn, work / "cmn_rni.f")
    os.environ.setdefault("CCACHE_DISABLE", "1")
    runner.build(
        sources=[HERE / "cmn_rni_adapter.sv", HERE / f"{TOP}.sv"],
        defines={"RNI_PYTHON_ONLY": 1},
        build_args=["-f", str(filelist), "--timing", "-Wno-fatal", "-Wno-TIMESCALEMOD",
                    "-j", "4", "-CFLAGS", "-O0", "--output-split", "5000"],
        hdl_toplevel=TOP, build_dir=work / "build", log_file=work / "build.log",
    )


def build(runner, cmn, vip, work):
    filelist = rtl_filelist(cmn, work / "cmn_rni.f")
    versions = ("amba_svt", "common")
    includes = [vip / f"vip/svt/{package}/T-2022.06/sverilog/include" for package in versions]
    args = [
        "-f", str(filelist), "-ntb_opts", "uvm-1.2", "-j4", "-timescale=1ns/1ps",
        "-CFLAGS", "-fno-extended-identifiers",
        "+define+SVT_UVM_TECHNOLOGY", "+define+SYNOPSYS_SV",
        "+define+UVM_DISABLE_AUTO_ITEM_RECORDING", "+define+SVT_AMBA_OPTIMIZED_COMPILE",
        "+define+SVT_AMBA_INCLUDE_CHI_IN_AMBA_SYS_ENV", "+define+SVT_AMBA_EXCLUDE_AXI_IN_CHI_SYS_ENV",
        "+define+SVT_AMBA_EXCLUDE_AHB_IN_AMBA_SYS_ENV", "+define+SVT_AMBA_EXCLUDE_APB_IN_AMBA_SYS_ENV",
        "+define+SVT_AXI_MAX_NUM_MASTERS_1", "+define+SVT_AXI_MAX_NUM_SLAVES_1",
        "+define+SVT_CHI_MAX_NUM_RNS_1", "+define+SVT_CHI_MAX_NUM_SNS_1",
        "+define+SVT_ACE5_ENABLE", "+define+SVT_CHI_ISSUE_E_ENABLE",
        "+define+SVT_CHI_NODE_CFG_DEFAULT_CHI_SPEC_REVISION=ISSUE_E",
        "+define+SVT_CHI_INCLUDE_USER_DEFINES", f"+define+DESIGNWARE_INCDIR={vip}",
    ]
    sources = [HERE / "vendor_packages.sv", HERE / "rni_vendor_pkg.sv",
               HNF / "bus_wrapper/chi_switch/chi_switch_dat_codec.sv",
               HERE / "cmn_rni_adapter.sv", HERE / f"{TOP}.sv"]
    runner.build(
        sources=sources,
        includes=[*includes, HNF / "cfg"], build_args=args,
        hdl_toplevel=TOP, build_dir=work / "build", log_file=work / "build.log",
    )
    manifest = {
        "cmn_root": str(cmn), "vip_root": str(vip), "seed": 1,
        "sha256": {str(path): hashlib.sha256(path.read_bytes()).hexdigest() for path in
                   [*sources, filelist, runner.sim_file,
                    cmn / "logical/por_rni/verilog/por_rni.sv",
                    HNF / "cfg/svt_chi_user_defines.svi",
                    *HERE.glob("*.py"), *ROOT.glob("pyvip_axi/*.py"),
                    *CHI_VIP.glob("pyvip_chi/*.py")]},
    }
    (work / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")


def compare(work, mode, observed):
    # AW and W can handshake in either order. Preserve order within each
    # channel and compare every payload field recorded by the checker.
    def normalized(trace):
        axi = trace["axi"]
        return json.dumps({**trace, "axi": sorted(axi, key=lambda event: event["channel"])},
                          indent=2, sort_keys=True).splitlines(keepends=True)

    diff = "".join(difflib.unified_diff(normalized(observed["vendor"]),
                                       normalized(observed["python"]),
                                       fromfile="vendor", tofile="python"))
    result = work / f"{mode}_diff.log"
    result.write_text(diff or "PASS\n")
    if diff:
        raise SystemExit(f"{mode} AXI/CHI trace mismatch: {result}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cmn-root", type=Path, default=CMN_DEFAULT)
    parser.add_argument("--vip-root", type=Path, default=DEFAULT_VIP)
    parser.add_argument("--work", type=Path, default=HERE / "work" / time.strftime("%Y%m%d-%H%M%S"))
    parser.add_argument("--sim", choices=("vcs", "verilator"), default="vcs")
    parser.add_argument("--backend", choices=("vendor", "python", "both"))
    parser.add_argument("--mode", choices=("axi4", "ace", "coherent", "both"), default="both")
    parser.add_argument("--build-only", action="store_true")
    opts = parser.parse_args()
    python_only = opts.sim == "verilator"
    backend_choice = opts.backend or ("python" if python_only else "both")
    if python_only and backend_choice != "python":
        parser.error("Verilator uses Python endpoints on both sides")
    if opts.mode == "coherent" and not python_only:
        parser.error("The coherent case needs the Verilator flow with the Python HN endpoint")
    work = opts.work.resolve()
    work.mkdir(parents=True, exist_ok=False)
    runner = get_runner(opts.sim)
    print(f"{opts.sim} build: {work / 'build.log'}", flush=True)
    if python_only:
        build_python(runner, opts.cmn_root.resolve(), work)
    else:
        build(runner, opts.cmn_root.resolve(), opts.vip_root.resolve(), work)
    if opts.build_only:
        return

    sys.path[:0] = [str(HERE), str(ROOT), str(CHI_VIP)]
    from stimulus import cases, write_vendor_replay

    modes = ("axi4", "ace", "coherent") if python_only else ("axi4", "ace")
    backends = ("vendor", "python") if backend_choice == "both" else (backend_choice,)
    for mode in (modes if opts.mode == "both" else (opts.mode,)):
        stimulus = work / f"{mode}.json"
        vendor_replay = work / f"{mode}.txt"
        if mode != "coherent":
            stimulus.write_text(json.dumps(cases(mode), indent=2) + "\n")
            if not python_only:
                write_vendor_replay(vendor_replay, cases(mode))
        observed = {}
        for backend in backends:
            dest = work / f"{mode}_{backend}"
            dest.mkdir()
            plusargs = [f"+STIMULUS={vendor_replay}"]
            if mode != "axi4":
                plusargs.append("+ACE_MODE")
            if mode == "coherent":
                plusargs.append("+RNI_COHERENT")
            if backend == "python":
                plusargs.append("+PYTHON_AXI")
            print(f"{mode} {backend}: {dest / 'run.log'}", flush=True)
            xml = runner.test(
                test_module="python_smoke" if python_only else "replay",
                hdl_toplevel=TOP, hdl_toplevel_lang="verilog",
                build_dir=work / "build", test_dir=dest, log_file=dest / "run.log",
                seed=1, plusargs=plusargs, extra_env={
                    "RNI_STIMULUS": str(stimulus), "RNI_TRACE": str(dest / "trace.json"),
                },
            )
            log = (dest / "run.log").read_text(errors="replace")
            if not xml.is_file():
                raise SystemExit(f"{mode} {backend} did not finish: {dest / 'run.log'}")
            result = ElementTree.parse(xml)
            if (len(result.findall(".//testcase")) != 1
                    or any(result.findall(f".//{tag}") for tag in ("failure", "error", "skipped"))
                    or re.search(r"^\s*UVM_(?:ERROR|FATAL)\b(?!\s*:\s*0\b)", log, re.M)):
                raise SystemExit(f"{mode} {backend} failed: {dest / 'run.log'}")
            observed[backend] = json.loads((dest / "trace.json").read_text())
        if backend_choice == "both":
            compare(work, mode, observed)
            print(f"{mode} differential PASS ({len(cases(mode))} AXI transactions)", flush=True)
        else:
            print(f"{mode} {backend_choice} PASS", flush=True)


if __name__ == "__main__":
    main()
