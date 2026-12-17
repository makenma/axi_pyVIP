"""
pyvip_axi 示例/自测环境（对应 tvip-axi 的 sample env）.

拓扑：master VIP -- m_axi_* -- [直通 or 寄存切片] -- s_axi_* -- slave VIP

测试：
* AxiWriteReadTest   - 定向 + item 级延迟控制的基本读写
* AxiDelayOooTest    - 全链路随机延迟 + out-of-order + read interleave + 寄存切片
* AxiLiteTest        - AXI4-Lite
* AxiResetTest       - 传输过程中复位，复位后继续收发
"""

import os
import random
import sys
from pathlib import Path

import cocotb
import pyuvm
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, Timer
from pyuvm import (
    ConfigDB,
    uvm_component,
    uvm_env,
    uvm_subscriber,
    uvm_test,
)

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pyvip_axi import (
    AxiAccessType,
    AxiBurstType,
    AxiBus,
    AxiConfig,
    AxiItem,
    AxiItemSequence,
    AxiMasterAgent,
    AxiMasterItem,
    AxiMasterReadSequence,
    AxiMasterWriteSequence,
    AxiOrderingMode,
    AxiResponse,
    AxiSlaveAgent,
    AxiSlaveDefaultSequence,
    DelayConfig,
)

# 必须与 tb/axi_vip_top.sv 的参数一致
ADDR_W = 32
DATA_W = 64
ID_W = 4


# ---------------------------------------------------------------------------
# 环境
# ---------------------------------------------------------------------------
class AxiScoreboard(uvm_subscriber):
    """按字节记录写数据，读回时核对."""

    def __init__(self, name, parent):
        super().__init__(name, parent)
        self.byte_width = DATA_W // 8
        self.model = {}
        self.writes = 0
        self.reads = 0
        self.errors = 0

    def write(self, item):
        if item.is_write():
            self.writes += 1
            for index in range(item.get_burst_length()):
                beat = item.beat_address(index)
                base = beat & ~(self.byte_width - 1)
                data = item.get_data(index)
                strobe = item.get_strobe(index)
                for lane in range(self.byte_width):
                    if (strobe >> lane) & 1:
                        self.model[base + lane] = (data >> (8 * lane)) & 0xFF
        elif item.is_read():
            self.reads += 1
            for index in range(item.get_burst_length()):
                beat = item.beat_address(index)
                for offset in range(item.get_burst_size()):
                    address = beat + offset
                    if address not in self.model:
                        continue  # 未写过的字节，slave 返回随机数据
                    lane = address & (self.byte_width - 1)
                    actual = (item.get_data(index) >> (8 * lane)) & 0xFF
                    expected = self.model[address]
                    if actual != expected:
                        self.errors += 1
                        self.logger.error(
                            "read data mismatch @0x%x: 0x%02x (expected 0x%02x)",
                            address,
                            actual,
                            expected,
                        )


class AxiTbEnv(uvm_env):
    """两 agent + scoreboard."""

    def __init__(self, name, parent, master_cfg, slave_cfg):
        super().__init__(name, parent)
        self.master_cfg = master_cfg
        self.slave_cfg = slave_cfg

    def build_phase(self):
        dut = cocotb.top
        master_bus = AxiBus.from_entity(dut, prefix="m_axi_", name="master_bus")
        slave_bus = AxiBus.from_entity(dut, prefix="s_axi_", name="slave_bus")
        self.master_agent = AxiMasterAgent(
            "master_agent", self, cfg=self.master_cfg, bus=master_bus
        )
        self.slave_agent = AxiSlaveAgent(
            "slave_agent", self, cfg=self.slave_cfg, bus=slave_bus
        )
        self.scoreboard = AxiScoreboard("scoreboard", self)

    def connect_phase(self):
        self.master_agent.item_port.connect(self.scoreboard.analysis_export)


# ---------------------------------------------------------------------------
# 测试基类
# ---------------------------------------------------------------------------
class AxiBaseTest(uvm_test):
    """时钟/复位/从端默认序列等公共流程."""

    master_cfg = None  # 子类覆盖
    slave_cfg = None
    reg_slice = 0

    def build_phase(self):
        self.env = AxiTbEnv("env", self, self.master_cfg, self.slave_cfg)

    async def run_phase(self):
        self.raise_objection()
        random.seed(int(os.environ.get("PYVIP_AXI_SEED", "20260930")))
        dut = cocotb.top
        clock = Clock(dut.aclk, 10, unit="ns")
        clock.start()
        dut.reg_slice_en.value = self.reg_slice
        await self.do_reset()

        self.slave_sequence = AxiSlaveDefaultSequence(
            "slave_default", cfg=self.slave_cfg
        )
        cocotb.start_soon(
            self.slave_sequence.start(self.env.slave_agent.sequencer)
        )

        try:
            await self.main()
            await Timer(200, unit="ns")
        finally:
            scoreboard = self.env.scoreboard
            self.logger.info(
                "scoreboard: %d writes, %d reads, %d errors",
                scoreboard.writes,
                scoreboard.reads,
                scoreboard.errors,
            )
            assert scoreboard.errors == 0, f"{scoreboard.errors} data mismatches"
        for agent in (self.env.master_agent, self.env.slave_agent):
            agent.checker.assert_clean(require_idle=True)
        self.drop_objection()

    async def do_reset(self, cycles=8):
        dut = cocotb.top
        dut.areset_n.value = 0
        await ClockCycles(dut.aclk, cycles)
        dut.areset_n.value = 1
        await ClockCycles(dut.aclk, 2)

    async def main(self):
        raise NotImplementedError

    # ------------------------------------------------------------------
    async def send_item(self, item: AxiItem):
        seq = AxiItemSequence(f"{item.get_name()}_seq", item)
        await seq.start(self.env.master_agent.sequencer)


def compare_beats(write_item, read_item) -> int:
    """按 strobe 对比写/读数据，返回错误数（对应 sample 的 compare_data）."""
    errors = 0
    byte_width = DATA_W // 8
    for index in range(write_item.get_burst_length()):
        beat = write_item.beat_address(index)
        offset = beat & (byte_width - 1)
        for lane in range(offset, offset + write_item.get_burst_size()):
            if not ((write_item.get_strobe(index) >> lane) & 1):
                continue
            wdata = (write_item.get_data(index) >> (8 * lane)) & 0xFF
            rdata = (read_item.get_data(index) >> (8 * lane)) & 0xFF
            if wdata != rdata:
                errors += 1
    return errors


# ---------------------------------------------------------------------------
# 测试 1：基本读写（直通桥）
# ---------------------------------------------------------------------------
class AxiWriteReadTest(AxiBaseTest):
    master_cfg = AxiConfig.axi4(
        id_width=ID_W,
        address_width=ADDR_W,
        data_width=DATA_W,
        max_burst_length=16,
    )
    slave_cfg = AxiConfig.axi4(
        id_width=ID_W,
        address_width=ADDR_W,
        data_width=DATA_W,
        max_burst_length=16,
    )
    reg_slice = 0

    async def main(self):
        sequencer = self.env.master_agent.sequencer
        cfg = self.master_cfg

        # 定向：序列 API 的写 + 读回
        write = AxiMasterWriteSequence(
            "w0",
            cfg=cfg,
            id=0,
            address=0x00001000,
            burst_length=4,
            burst_size=8,
            burst_type=AxiBurstType.INCREMENTING,
            data=[0x11111111_22222222, 0x33333333_44444444,
                  0x55555555_66666666, 0x77777777_88888888],
            strobe=[0xFF] * 4,
            start_delay=0,
            write_data_delay=[0] * 4,
        )
        await write.start(sequencer)
        assert write.response == [AxiResponse.OKAY], write.response

        read = AxiMasterReadSequence(
            "r0",
            cfg=cfg,
            id=1,
            address=0x00001000,
            burst_length=4,
            burst_size=8,
            burst_type=AxiBurstType.INCREMENTING,
        )
        await read.start(sequencer)
        assert read.response == [AxiResponse.OKAY] * 4, read.response
        assert read.data == write.request_item.data, (
            f"{[hex(x) for x in read.data]} != "
            f"{[hex(x) for x in write.request_item.data]}"
        )

        # 定向：item 级 API，注入写数据间隔和响应 ready 延迟
        item = AxiMasterItem("wd0", cfg)
        item.access_type = AxiAccessType.WRITE
        item.id = 2
        item.address = 0x00002000
        item.burst_length = 6
        item.burst_size = 8
        item.burst_type = AxiBurstType.INCREMENTING
        item.data = [random.getrandbits(DATA_W) for _ in range(6)]
        item.strobe = [random.getrandbits(DATA_W // 8) for _ in range(6)]
        item.start_delay = 2
        item.write_data_delay = [0, 0, 3, 0, 2, 0]
        item.response_ready_delay = [1]
        item.need_response = False
        await self.send_item(item)
        await item.wait_for_done()

        read_item = AxiMasterItem("rd0", cfg)
        read_item.access_type = AxiAccessType.READ
        read_item.id = 3
        read_item.address = item.address
        read_item.burst_length = item.burst_length
        read_item.burst_size = item.burst_size
        read_item.burst_type = item.burst_type
        read_item.start_delay = 1
        read_item.need_response = False
        await self.send_item(read_item)
        await read_item.wait_for_done()
        assert compare_beats(item, read_item) == 0, "write/read data mismatch"
        assert read_item.response == [AxiResponse.OKAY] * 6, read_item.response


# ---------------------------------------------------------------------------
# 测试 2：随机延迟 + out-of-order + read interleave + 寄存切片
# ---------------------------------------------------------------------------
class AxiDelayOooTest(AxiBaseTest):
    master_cfg = AxiConfig.axi4(
        id_width=ID_W,
        address_width=ADDR_W,
        data_width=DATA_W,
        max_burst_length=16,
        request_start_delay=DelayConfig(0, 4, no_delay_weight=2, mid_delay_weight=2),
        write_data_delay=DelayConfig(0, 3, no_delay_weight=4, mid_delay_weight=2),
        bready_delay=DelayConfig(0, 2, no_delay_weight=3, mid_delay_weight=2),
        rready_delay=DelayConfig(0, 2, no_delay_weight=3, mid_delay_weight=2),
    )
    slave_cfg = AxiConfig.axi4(
        id_width=ID_W,
        address_width=ADDR_W,
        data_width=DATA_W,
        max_burst_length=16,
        response_ordering=AxiOrderingMode.OUT_OF_ORDER,
        outstanding_responses=4,
        enable_response_interleaving=True,
        min_interleave_size=1,
        max_interleave_size=4,
        response_start_delay=DelayConfig(0, 4, no_delay_weight=3, mid_delay_weight=2),
        response_delay=DelayConfig(0, 2, no_delay_weight=4, mid_delay_weight=2),
        default_awready=False,
        awready_delay=DelayConfig(0, 3, no_delay_weight=1, mid_delay_weight=2),
        default_wready=False,
        wready_delay=DelayConfig(0, 3, no_delay_weight=1, mid_delay_weight=2),
        default_arready=False,
        arready_delay=DelayConfig(0, 3, no_delay_weight=1, mid_delay_weight=2),
    )
    reg_slice = 1

    async def main(self):
        cfg = self.master_cfg
        num = 48

        # 并发随机写（FIXED burst 每 beat 写同一地址，逐拍比对无意义，排除）
        write_items = []
        for index in range(num):
            item = AxiMasterItem(f"w{index}", cfg)
            item.randomize(
                random,
                access_type=AxiAccessType.WRITE,
                burst_type=random.choice(
                    (AxiBurstType.INCREMENTING, AxiBurstType.WRAPPING)
                ),
            )
            write_items.append(item)
        tasks = [cocotb.start_soon(self.send_item(item)) for item in write_items]
        for task in tasks:
            await task
        for item in write_items:
            await item.wait_for_done()

        # 并发随机读（回读校验由 scoreboard 完成）
        read_items = []
        for index, write_item in enumerate(write_items):
            item = AxiMasterItem(f"r{index}", cfg)
            item.access_type = AxiAccessType.READ
            item.id = write_item.id
            item.address = write_item.address
            item.burst_length = write_item.burst_length
            item.burst_size = write_item.burst_size
            item.burst_type = write_item.burst_type
            item.need_response = False
            read_items.append(item)
        tasks = [cocotb.start_soon(self.send_item(item)) for item in read_items]
        for task in tasks:
            await task
        for item in read_items:
            await item.wait_for_done()

        total_errors = sum(
            compare_beats(w, r) for w, r in zip(write_items, read_items)
        )
        assert total_errors == 0, f"{total_errors} beat mismatches"


# ---------------------------------------------------------------------------
# 测试 3：AXI4-Lite
# ---------------------------------------------------------------------------
class AxiLiteTest(AxiBaseTest):
    master_cfg = AxiConfig.axi4lite(address_width=ADDR_W, data_width=DATA_W)
    slave_cfg = AxiConfig.axi4lite(address_width=ADDR_W, data_width=DATA_W)
    reg_slice = 0

    async def main(self):
        sequencer = self.env.master_agent.sequencer
        cfg = self.master_cfg

        for index in range(8):
            address = 0x00003000 + 8 * index
            data = random.getrandbits(DATA_W)
            write = AxiMasterWriteSequence(
                f"lw{index}",
                cfg=cfg,
                address=address,
                data=[data],
                strobe=[0xFF],
            )
            await write.start(sequencer)
            assert write.response == [AxiResponse.OKAY]

            read = AxiMasterReadSequence(f"lr{index}", cfg=cfg, address=address)
            await read.start(sequencer)
            assert read.response == [AxiResponse.OKAY]
            assert read.data == [data], f"{read.data} != [{data}]"

        # item 级：随机延迟 + 部分 strobe
        for index in range(8):
            item = AxiMasterItem(f"lw_item{index}", cfg)
            item.randomize(
                access_type=AxiAccessType.WRITE,
                address=0x00004000 + 8 * index,
            )
            await self.send_item(item)
            await item.wait_for_done()

            read_item = AxiMasterItem(f"lr_item{index}", cfg)
            read_item.access_type = AxiAccessType.READ
            read_item.address = item.address
            read_item.need_response = False
            await self.send_item(read_item)
            await read_item.wait_for_done()
            assert compare_beats(item, read_item) == 0


# ---------------------------------------------------------------------------
# 测试 4：中途复位
# ---------------------------------------------------------------------------
class AxiResetTest(AxiBaseTest):
    master_cfg = AxiConfig.axi4(
        id_width=ID_W,
        address_width=ADDR_W,
        data_width=DATA_W,
        max_burst_length=8,
    )
    slave_cfg = AxiConfig.axi4(
        id_width=ID_W,
        address_width=ADDR_W,
        data_width=DATA_W,
        max_burst_length=8,
    )
    reg_slice = 0

    async def main(self):
        cfg = self.master_cfg
        sequencer = self.env.master_agent.sequencer

        async def write_read(round_index):
            write = AxiMasterWriteSequence(
                f"rw{round_index}",
                cfg=cfg,
                address=0x00005000 + 0x100 * round_index,
                burst_length=2,
                burst_size=8,
                burst_type=AxiBurstType.INCREMENTING,
                data=[0xA5A5_0000_0000_5A5A + round_index] * 2,
                strobe=[0xFF] * 2,
            )
            await write.start(sequencer)
            read = AxiMasterReadSequence(
                f"rr{round_index}",
                cfg=cfg,
                address=write.request_item.address,
                burst_length=2,
                burst_size=8,
                burst_type=write.request_item.burst_type,
            )
            await read.start(sequencer)
            assert read.data == write.request_item.data

        # 第一轮正常流量
        await write_read(0)

        # 发起一轮流量，飞行中复位（不用等完成）
        cocotb.start_soon(write_read(1))
        await ClockCycles(cocotb.top.aclk, 5)
        cocotb.top.areset_n.value = 0
        await ClockCycles(cocotb.top.aclk, 10)
        cocotb.top.areset_n.value = 1
        await ClockCycles(cocotb.top.aclk, 5)
        # 复位后 VIP 应恢复工作
        await write_read(2)
        await write_read(3)
        assert self.env.scoreboard.errors == 0


# pyuvm 测试注册
pyuvm.test(timeout_time=200, timeout_unit="us")(AxiWriteReadTest)
pyuvm.test(timeout_time=500, timeout_unit="us")(AxiDelayOooTest)
pyuvm.test(timeout_time=200, timeout_unit="us")(AxiLiteTest)
pyuvm.test(timeout_time=200, timeout_unit="us")(AxiResetTest)
