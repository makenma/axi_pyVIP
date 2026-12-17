"""
常用序列（对应 tvip_axi_master_access_sequence / write / read /
tvip_axi_slave_default_sequence）.

用法::

    seq = AxiMasterWriteSequence("w0", cfg=cfg, address=0x1000,
                                 data=[0xdeadbeef], strobe=[0xff])
    await seq.start(master_agent.sequencer)
    print(seq.response)
"""

import random

import cocotb

from pyuvm import uvm_sequence

from .bus import ADDRESS_SIDEBANDS
from .config import AxiConfig
from .item import AxiItem, AxiMasterItem, AxiSlaveItem
from .sequencer import AxiSlaveSequencer
from .types import AxiAccessType, AxiResponse

# 用户未指定的字段在 randomize 时按配置随机填充
_ACCESS_FIELDS = (
    "access_type",
    "id",
    "address",
    "burst_length",
    "burst_size",
    "burst_type",
    "memory_type",
    "protection",
    "qos",
    *ADDRESS_SIDEBANDS,
    "data_user",
    "data_trace",
    "data",
    "strobe",
    "start_delay",
    "write_data_delay",
    "response_ready_delay",
)


class AxiMasterAccessSequence(uvm_sequence):
    """一次 AXI 访问：发送请求并等待响应回填.

    用户显式指定的字段直接使用，其余字段按 cfg 随机生成。
    响应结果在 ``self.response``（响应码列表）和 ``self.data``（读数据）。
    """

    def __init__(self, name="axi_master_access_sequence", cfg: AxiConfig = None, **fields):
        super().__init__(name)
        self.cfg = cfg
        self.rng = random
        for field in _ACCESS_FIELDS:
            setattr(self, field, fields.pop(field, None))
        if fields:
            raise TypeError(f"unknown fields: {sorted(fields)}")
        self.request_item: AxiItem = None
        self.response_item: AxiItem = None
        # 响应结果容器；读访问完成后 data 存回读数据
        self.response = []
        self.response_raw = []
        self.response_user = []
        self.response_trace = []

    async def body(self):
        cfg = self.cfg or getattr(self.sequencer, "cfg", None)
        overrides = {
            field: getattr(self, field)
            for field in _ACCESS_FIELDS
            if getattr(self, field) is not None
        }
        request = AxiMasterItem("request_item", cfg)
        request.randomize(self.rng, **overrides)
        request.need_response = True
        self.request_item = request

        await self.start_item(request)
        await self.finish_item(request)

        response = await self.get_response(request.transaction_id)
        self.response_item = response
        self.response = list(response.response)
        self.response_raw = list(response.response_raw)
        self.response_user = list(response.response_user)
        self.response_trace = list(response.response_trace)
        if response.is_read():
            self.data = list(response.data)


class AxiMasterWriteSequence(AxiMasterAccessSequence):
    """写访问序列（access_type 固定为 WRITE）."""

    def __init__(self, name="axi_master_write_sequence", cfg=None, **fields):
        fields["access_type"] = AxiAccessType.WRITE
        super().__init__(name, cfg, **fields)


class AxiMasterReadSequence(AxiMasterAccessSequence):
    """读访问序列（access_type 固定为 READ）."""

    def __init__(self, name="axi_master_read_sequence", cfg=None, **fields):
        fields["access_type"] = AxiAccessType.READ
        super().__init__(name, cfg, **fields)


class AxiItemSequence(uvm_sequence):
    """把一个已构造好的 item 发给 driver（不等待响应）.

    用于直接控制 item 级延迟等细节的场景；之后可以
    ``await item.wait_for_done()`` 等待响应完成。
    """

    def __init__(self, name="axi_item_sequence", item: AxiItem = None):
        super().__init__(name)
        self.item = item

    async def body(self):
        await self.start_item(self.item)
        await self.finish_item(self.item)


class AxiSlaveDefaultSequence(uvm_sequence):
    """slave 默认序列：持续取出总线请求并生成随机响应.

    响应延迟/响应码默认按 cfg 随机；子类可覆盖各 get_*_delay /
    get_response_status 钩子做定向控制（对应 SV 版本的虚函数）。
    读数据默认从 agent 的后备存储取出（写过的数据回读一致）。
    """

    def __init__(self, name="axi_slave_default_sequence", cfg: AxiConfig = None):
        super().__init__(name)
        self.cfg = cfg

    async def body(self):
        # 两个方向的请求处理循环都不会自行结束（随 run_phase 结束被取消）
        tasks = [
            cocotb.start_soon(self._process(AxiAccessType.WRITE)),
            cocotb.start_soon(self._process(AxiAccessType.READ)),
        ]
        while True:
            await tasks[0]
            await tasks[1]

    async def _process(self, access_type: AxiAccessType):
        sequencer = self.sequencer
        while True:
            item = await sequencer.get_request(access_type)
            self.randomize_response(item)
            await self.start_item(item)
            await self.finish_item(item)

    def randomize_response(self, item: AxiSlaveItem):
        """填充响应（对应 SV 的 randomize_response + 各种钩子）."""
        cfg = self.cfg or getattr(self.sequencer, "cfg", None)
        item.randomize_response()

        self._overwrite_delay(
            item, "address_ready_delay", self.get_address_ready_delay(item)
        )
        self._overwrite_delay(item, "start_delay", self.get_response_start_delay(item))

        response_size = 1 if item.is_write() else item.get_burst_length()
        for index in range(response_size):
            self._overwrite_delay(
                item.response_delay,
                index,
                self.get_response_delay(item, index),
            )
            if item.is_write():
                self._overwrite_delay(
                    item.write_data_ready_delay,
                    index,
                    self.get_write_data_ready_delay(item, index),
                )
            if self.get_response_existence(item, index):
                item.response[index] = self.get_response_status(item, index)
            if item.is_read() and self.get_read_data_existence(item, index):
                item.data[index] = self.get_read_data(item, index)

    # 钩子（返回 -1 / False 表示不覆盖，保持随机值）
    def get_address_ready_delay(self, item) -> int:
        return -1

    def get_write_data_ready_delay(self, item, index: int) -> int:
        return -1

    def get_response_start_delay(self, item) -> int:
        return -1

    def get_response_delay(self, item, index: int) -> int:
        return -1

    def get_response_status(self, item, index: int) -> AxiResponse:
        return AxiResponse.OKAY

    def get_response_existence(self, item, index: int) -> bool:
        return False

    def get_read_data(self, item, index: int) -> int:
        return self.sequencer.memory.get_item(item, index)

    def get_read_data_existence(self, item, index: int) -> bool:
        memory = getattr(self.sequencer, "memory", None)
        return memory is not None and memory.item_exists(item, index)

    def _overwrite_delay(self, container, key, new_delay):
        if new_delay is None or new_delay < 0:
            return
        if isinstance(container, AxiSlaveItem):
            setattr(container, key, new_delay)
        else:
            container[key] = new_delay
