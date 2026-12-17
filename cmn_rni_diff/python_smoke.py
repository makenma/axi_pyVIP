"""Independent Python-side verification on the same real RN-I RTL."""
import json
import os
from dataclasses import asdict
from pathlib import Path

import cocotb
import pyuvm
from cocotb.triggers import ClockCycles, RisingEdge, with_timeout

from pyvip_axi import (
    AxiBurstType, AxiDomain, AxiMasterReadSequence, AxiMemoryType, AxiProtection,
)
from pyvip_chi import ChiBus, ChiConfig, ChiHnAgent, ChiSnAgent
from pyvip_chi.types import ReqOpcode

from replay import CHI_FLITS, RniReplay, sample


def chi_bus(top, side):
    names = {
        "txsactive": "rx_sactive", "rxsactive": "tx_sactive",
        "txlinkactivereq": "rx_link_req", "txlinkactiveack": "rx_link_ack",
        "rxlinkactivereq": "tx_link_req", "rxlinkactiveack": "tx_link_ack",
    }
    for channel in ("tx_req", "tx_rsp", "tx_dat", "rx_rsp", "rx_dat"):
        direction, kind = channel.split("_")
        peer = ("rx" if direction == "tx" else "tx") + kind
        for suffix, wire in (("flit", ""), ("flitv", "_v"), ("flitpend", "_pend"), ("lcrdv", "_crd")):
            names[peer + suffix] = channel + wire
    if side == "hn":
        names.update(txsnpflit="unused_snp", txsnpflitv="unused_snp_v",
                     txsnpflitpend="unused_snp_pend", txsnplcrdv="unused_snp_crd")
    return ChiBus(top.aclk, top.areset_n,
                  {name: getattr(top, pin) for name, pin in names.items()}, side=side)


@pyuvm.test(timeout_time=50, timeout_unit="us")
class CmnRniPythonSmoke(RniReplay):
    def build_phase(self):
        super().build_phase()
        self.coherent = "RNI_COHERENT" in cocotb.plusargs
        if self.coherent:
            self.peer = ChiHnAgent("hn", self, cfg=ChiConfig.dsu_e_hn(hn_snoop_enable=False),
                                   bus=chi_bus(cocotb.top, "hn"))
        else:
            self.peer = ChiSnAgent("sn", self, cfg=ChiConfig.dsu_e_sn(node_id=2),
                                   bus=chi_bus(cocotb.top, "sn"))

    async def run_phase(self):
        if self.coherent:
            await self.run_coherent_read()
        else:
            await super().run_phase()
        assert self.peer.monitor.error_count == 0, self.peer.monitor.violations
        assert self.peer.checker.error_count == 0, self.peer.checker.violations

    async def run_coherent_read(self):
        self.raise_objection()
        top = cocotb.top
        trace = {name: [] for name in ("axi", *CHI_FLITS)}
        monitor = cocotb.start_soon(sample(top, trace, True))
        address = 0x3000
        pattern = bytes(range(64))
        self.peer.memory.write_line(address, pattern)
        try:
            while top.link_ready.value != 1:
                await RisingEdge(top.aclk)
            await ClockCycles(top.aclk, 16)
            seq = AxiMasterReadSequence(
                cfg=self.cfg, id=9, address=address, burst_size=16, burst_length=4, qos=0,
                burst_type=AxiBurstType.INCREMENTING, protection=AxiProtection(),
                memory_type=AxiMemoryType.WRITE_BACK_READ_WRITE_ALLOCATE,
                domain=AxiDomain.INNER_SHAREABLE, snoop=4, addr_user=11, addr_trace=1,
            )
            await with_timeout(seq.start(self.master.sequencer), 10, "us")
            await ClockCycles(top.aclk, 16)
            self.axi_checker.assert_clean(require_idle=True)

            expected = [int.from_bytes(pattern[i:i + 16], "little") for i in range(0, 64, 16)]
            assert seq.data == expected and seq.response_raw == [0] * 4
            ar, *reads = trace["axi"]
            assert (ar["channel"], ar["snoop"], ar["domain"], ar["user"], ar["trace"]) == (
                "ar", 4, AxiDomain.INNER_SHAREABLE, 11, 1), ar
            assert [(r["id"], r["last"], r["data"]) for r in reads] == [
                (9, int(i == 3), value) for i, value in enumerate(expected)], reads
            assert len(trace["tx_req"]) == 1 and len(trace["rx_dat"]) == 2, trace
            req = trace["tx_req"][0]
            assert (req["opcode"], req["size"], req["addr"], req["snp_attr"],
                    req["trace_tag"], req["rsvdc"]) == (
                ReqOpcode.READ_ONCE_CLEAN_INVALID, 6, address, 1, 1, 11), req
        finally:
            monitor.cancel()
            trace["axi_protocol_violations"] = [asdict(event) for event in self.axi_checker.violations]
            Path(os.environ["RNI_TRACE"]).write_text(json.dumps(trace, indent=2) + "\n")
        self.drop_objection()
