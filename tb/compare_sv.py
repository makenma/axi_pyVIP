"""
pyvip_axi 与 tvip-axi 的双端仿真对比：Python 侧.

场景与 tvip-axi/compare/tb_axi_compare_pkg.sv 完全一致：
固定延迟（全 0）、固定数据的 3 写 3 读定向序列。
事件由独立的裸总线 monitor 打印（不复用 pyvip_axi 的 monitor），
格式与 SV 侧 tb_axi_compare_top.sv 一致，可直接 diff。
"""

import sys
from pathlib import Path

import cocotb
import pyuvm
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, ReadOnly, RisingEdge
from pyuvm import uvm_env, uvm_test

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pyvip_axi import (
    AxiAccessType,
    AxiBurstType,
    AxiBus,
    AxiConfig,
    AxiMasterAgent,
    AxiMasterReadSequence,
    AxiMasterWriteSequence,
    AxiOrderingMode,
    AxiSlaveAgent,
    AxiSlaveDefaultSequence,
    read_bool,
    read_int,
)


class RawEventMonitor:
    """裸总线事件打印，与 SV 侧 tb_axi_compare_top.sv 格式一致."""

    def __init__(self, dut):
        self.bus = AxiBus.from_entity(dut, prefix="m_axi_")
        self.cycle = 0

    async def run(self):
        bus = self.bus
        while True:
            await RisingEdge(bus.aclk)
            await ReadOnly()
            if not read_bool(bus.areset_n):
                continue
            self.cycle += 1
            cycle = self.cycle
            if read_bool(bus.awvalid) and read_bool(bus.awready):
                print(
                    f"EVT {cycle} AW id=0x{read_int(bus.awid):x}"
                    f" addr=0x{read_int(bus.awaddr):x}"
                    f" len={read_int(bus.awlen) + 1}"
                    f" size={1 << read_int(bus.awsize)}"
                    f" burst={read_int(bus.awburst)}"
                )
            if read_bool(bus.wvalid) and read_bool(bus.wready):
                print(
                    f"EVT {cycle} W data=0x{read_int(bus.wdata):x}"
                    f" strb=0x{read_int(bus.wstrb):x}"
                    f" last={int(read_bool(bus.wlast))}"
                )
            if read_bool(bus.bvalid) and read_bool(bus.bready):
                print(
                    f"EVT {cycle} B id=0x{read_int(bus.bid):x}"
                    f" resp={read_int(bus.bresp)}"
                )
            if read_bool(bus.arvalid) and read_bool(bus.arready):
                print(
                    f"EVT {cycle} AR id=0x{read_int(bus.arid):x}"
                    f" addr=0x{read_int(bus.araddr):x}"
                    f" len={read_int(bus.arlen) + 1}"
                    f" size={1 << read_int(bus.arsize)}"
                    f" burst={read_int(bus.arburst)}"
                )
            if read_bool(bus.rvalid) and read_bool(bus.rready):
                print(
                    f"EVT {cycle} R id=0x{read_int(bus.rid):x}"
                    f" data=0x{read_int(bus.rdata):x}"
                    f" resp={read_int(bus.rresp)}"
                    f" last={int(read_bool(bus.rlast))}"
                )


def compare_cfg() -> AxiConfig:
    return AxiConfig.axi4(
        id_width=4,
        address_width=32,
        data_width=64,
        max_burst_length=16,
        response_ordering=AxiOrderingMode.IN_ORDER,
        outstanding_responses=0,
        enable_response_interleaving=False,
    )


class CompareEnv(uvm_env):
    def build_phase(self):
        dut = cocotb.top
        self.master = AxiMasterAgent(
            "master", self, cfg=compare_cfg(),
            bus=AxiBus.from_entity(dut, prefix="m_axi_"),
        )
        self.slave = AxiSlaveAgent(
            "slave", self, cfg=compare_cfg(),
            bus=AxiBus.from_entity(dut, prefix="s_axi_"),
        )


@pyuvm.test(timeout_time=100, timeout_unit="us")
class SvCompareTest(uvm_test):
    def build_phase(self):
        self.env = CompareEnv("env", self)

    async def run_phase(self):
        self.raise_objection()
        dut = cocotb.top
        clock = Clock(dut.aclk, 10, unit="ns")
        clock.start()
        dut.reg_slice_en.value = 0
        monitor = RawEventMonitor(dut)
        cocotb.start_soon(monitor.run())

        dut.areset_n.value = 0
        await ClockCycles(dut.aclk, 10)
        dut.areset_n.value = 1

        cocotb.start_soon(
            AxiSlaveDefaultSequence("slave_default").start(
                self.env.slave.sequencer
            )
        )

        seqr = self.env.master.sequencer
        cfg = self.env.master.cfg

        async def wr(name, axi_id, address, data):
            seq = AxiMasterWriteSequence(
                name, cfg=cfg, id=axi_id, address=address,
                burst_length=len(data), burst_size=8,
                burst_type=AxiBurstType.INCREMENTING,
                data=data, strobe=[0xFF] * len(data),
                start_delay=0, write_data_delay=[0] * len(data),
                response_ready_delay=[0],
            )
            await seq.start(seqr)
            return seq

        async def rd(name, axi_id, address, length):
            seq = AxiMasterReadSequence(
                name, cfg=cfg, id=axi_id, address=address,
                burst_length=length, burst_size=8,
                burst_type=AxiBurstType.INCREMENTING,
                start_delay=0, response_ready_delay=[0] * length,
            )
            await seq.start(seqr)
            return seq

        w1 = await wr("w1", 1, 0x1000, [0x1111111111111111, 0x2222222222222222,
                                        0x3333333333333333, 0x4444444444444444])
        w2 = await wr("w2", 2, 0x2FC0, [0xAA55AA55AA55AA55, 0x55AA55AA55AA55AA])
        r1 = await rd("r1", 3, 0x1000, 4)
        r2 = await rd("r2", 1, 0x2FC0, 2)
        w3 = await wr("w3", 0, 0x3000, [0xDEADBEEFCAFEF00D])
        r3 = await rd("r3", 2, 0x3000, 1)

        # 数据一致性断言（与 SV 侧 slave memory 回读行为对应）
        assert r1.data == w1.request_item.data, r1.data
        assert r2.data == w2.request_item.data, r2.data
        assert r3.data == w3.request_item.data, r3.data

        await ClockCycles(dut.aclk, 10)
        self.drop_objection()
