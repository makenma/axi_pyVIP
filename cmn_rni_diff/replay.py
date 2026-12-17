"""Drive a shared replay and check AXI and CHI at the CMN RN-I boundary."""
import json
import os
from dataclasses import asdict
from pathlib import Path

import cocotb
from cocotb.triggers import ClockCycles, RisingEdge, with_timeout
import pyuvm
from pyuvm import uvm_test

from pyvip_axi import (
    AxiBus, AxiConfig, AxiMasterAgent, AxiMasterReadSequence, AxiMasterWriteSequence,
    AxiProtocolChecker,
    AxiBurstType, AxiMemoryType, AxiProtection, AxiResponse,
)
from pyvip_chi import ChiConfig
from pyvip_chi.flit import DatFlit, ReqFlit, RspFlit
from pyvip_chi.types import ReqOpcode


AXI_FIELDS = {
    "aw": "id addr len size burst lock cache prot domain snoop qos user trace",
    "w": "data strb last user trace",
    "b": "id resp user trace",
    "ar": "id addr len size burst lock cache prot domain snoop qos user trace",
    "r": "id data resp last user trace",
}
CHI_FLITS = {
    "tx_req": (ReqFlit, "opcode src_id tgt_id txn_id addr size order mem_attr snp_attr trace_tag rsvdc"),
    "tx_dat": (DatFlit, "opcode src_id tgt_id txn_id data_id be data trace_tag rsvdc chunk_valid"),
    "tx_rsp": (RspFlit, "opcode src_id tgt_id txn_id resp resp_err trace_tag"),
    "rx_dat": (DatFlit, "opcode src_id tgt_id txn_id data_id be data resp resp_err trace_tag rsvdc chunk_valid"),
    "rx_rsp": (RspFlit, "opcode src_id tgt_id txn_id dbid resp resp_err trace_tag"),
}


def logic(top, name):
    value = getattr(top, name).value
    try:
        return int(value)
    except ValueError as exc:
        raise AssertionError(f"{name} contains X/Z on a valid transfer: {value}") from exc


def high(top, name):
    return getattr(top, name).value == 1


async def sample(top, trace, ace):
    widths = ChiConfig.dsu_e_sn().widths
    while True:
        await RisingEdge(top.aclk)
        if not high(top, "areset_n"):
            continue
        for channel, fields in AXI_FIELDS.items():
            if high(top, channel + "valid") and high(top, channel + "ready"):
                # AXI4 has no source DOMAIN. The adapter supplies System at S0.
                payload = {key: 0 if key == "domain" and not ace else logic(top, channel + key)
                           for key in fields.split()}
                trace["axi"].append(dict(channel=channel, **payload))
        for channel, (kind, fields) in CHI_FLITS.items():
            if high(top, channel + "_v"):
                flit = kind.unpack(widths, logic(top, channel))
                if flit.opcode:
                    trace[channel].append({key: getattr(flit, key) for key in fields.split()})


def check_trace(trace, records):
    axi = trace["axi"]
    by_channel = {channel: [event for event in axi if event["channel"] == channel]
                  for channel in AXI_FIELDS}
    for channel, rows in by_channel.items():
        expected = [row for row in records if row["write"] == (channel in ("aw", "w", "b"))]
        assert len(rows) == len(expected), (channel, rows, expected)
        for event, request in zip(rows, expected):
            if channel != "w":
                assert event["id"] == request["id"], event
            if channel in ("aw", "ar"):
                assert event == dict(channel=channel, id=request["id"], addr=request["address"],
                                     len=0, size=4, burst=1, lock=0, cache=0, prot=0,
                                     domain=request["domain"], snoop=0, qos=0,
                                     user=request["user"], trace=request["trace"]), event
            if channel == "w":
                assert event == dict(channel="w", data=request["data"], strb=request["strobe"],
                                     last=1, user=0, trace=0), event
            if channel in ("b", "r"):
                assert event["resp"] == 0, event
            if channel == "r":
                assert (event["last"], event["data"]) == (1, request["data"]), event

    assert len(trace["tx_req"]) == len(records), trace
    for flit, request in zip(trace["tx_req"], records):
        opcode = ReqOpcode.WRITE_NOSNP_PTL if request["write"] else ReqOpcode.READ_NOSNP
        assert flit["opcode"] == opcode, flit
        assert (flit["src_id"], flit["tgt_id"], flit["addr"], flit["size"]) == (
            4, 2, request["address"], 4), flit
        assert flit["snp_attr"] == 0, flit
        assert (flit["trace_tag"], flit["rsvdc"]) == (request["trace"], request["user"]), flit
    writes = [row for row in records if row["write"]]
    assert len(trace["tx_dat"]) == len(writes), trace
    for flit, request in zip(trace["tx_dat"], writes):
        assert flit["be"] == request["strobe"], flit
        byte_mask = sum(0xFF << (8 * i) for i in range(16) if request["strobe"] & (1 << i))
        assert flit["data"] & byte_mask == request["data"] & byte_mask, flit
    assert trace["rx_rsp"] and trace["rx_dat"], trace


@pyuvm.test(timeout_time=50, timeout_unit="us")
class RniReplay(uvm_test):
    def build_phase(self):
        self.python = "PYTHON_AXI" in cocotb.plusargs
        self.ace = "ACE_MODE" in cocotb.plusargs
        make_cfg = AxiConfig.ace_lite if self.ace else AxiConfig.axi4
        self.cfg = make_cfg(id_width=8, address_width=48, data_width=128)
        bus = AxiBus.from_entity(cocotb.top)
        if self.python:
            # Master outputs use separate VPI-driveable variables. Responses are
            # sampled from the same physical wires as the independent checker.
            driven = {name for name in bus.signal_names() if hasattr(cocotb.top, "py_" + name)}
            signals = {name: getattr(cocotb.top, "py_" + name) if name in driven else bus[name]
                       for name in bus.signal_names()}
            self.master = AxiMasterAgent("master", self, cfg=self.cfg,
                                         bus=AxiBus(bus.aclk, bus.areset_n, signals))
        else:
            self.axi_checker = AxiProtocolChecker("axi_checker", self, self.cfg, bus)

    def connect_phase(self):
        if self.python:
            self.axi_checker = self.master.checker

    async def run_phase(self):
        self.raise_objection()
        top = cocotb.top
        records = json.loads(Path(os.environ["RNI_STIMULUS"]).read_text())
        trace = {name: [] for name in ("axi", *CHI_FLITS)}
        monitor = cocotb.start_soon(sample(top, trace, self.ace))

        async def wait_high(signal):
            while signal.value != 1:
                await RisingEdge(top.aclk)

        try:
            await with_timeout(wait_high(top.link_ready), 5, "us")
            await ClockCycles(top.aclk, 16)
            if self.python:
                for row in records:
                    fields = dict(id=row["id"], address=row["address"],
                                  burst_size=16, burst_length=1, qos=0,
                                  burst_type=AxiBurstType.INCREMENTING, protection=AxiProtection(),
                                  memory_type=AxiMemoryType.DEVICE_NON_BUFFERABLE,
                                  domain=row["domain"], addr_user=row["user"], addr_trace=row["trace"])
                    if row["write"]:
                        seq = AxiMasterWriteSequence(cfg=self.cfg, data=[row["data"]],
                                                     strobe=[row["strobe"]], **fields)
                    else:
                        seq = AxiMasterReadSequence(cfg=self.cfg, **fields)
                    await with_timeout(seq.start(self.master.sequencer), 10, "us")
                    assert seq.response == [AxiResponse.OKAY], seq.response
                    channel = "b" if row["write"] else "r"
                    # The driver and independent sampler wake on the same edge.
                    await ClockCycles(top.aclk, 1)
                    sampled = [event for event in trace["axi"] if event["channel"] == channel]
                    last = sampled[-1]
                    assert (seq.response_raw, seq.response_user, seq.response_trace) == (
                        [last["resp"]], [last["user"]], [last["trace"]]), last
                    if not row["write"]:
                        assert seq.data == [row["data"]], seq.data
            else:
                top.go.value = 1
                await with_timeout(wait_high(top.vendor_done), 25, "us")
            await ClockCycles(top.aclk, 32)
            self.axi_checker.assert_clean(require_idle=True)
            check_trace(trace, records)
        finally:
            monitor.cancel()
            trace["axi_protocol_violations"] = [asdict(event) for event in self.axi_checker.violations]
            Path(os.environ["RNI_TRACE"]).write_text(json.dumps(trace, indent=2) + "\n")
        self.drop_objection()
