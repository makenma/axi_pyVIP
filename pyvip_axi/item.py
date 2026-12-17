"""
AXI sequence item（对应 tvip_axi_item.svh）.

一个 :class:`AxiItem` 描述一次完整的 AXI 访问（地址 + 数据 + 响应 + 各种延迟）。
开始/结束通过 cocotb :class:`~cocotb.triggers.Event` 通知，与 tvip_axi_item 的
``*_begin_event``/``*_end_event`` 对应。
"""

import random

from cocotb.triggers import Event
from cocotb.utils import get_sim_time
from pyuvm import uvm_sequence_item

from .config import AxiConfig
from .types import (
    AxiAccessType,
    AxiBurstType,
    AxiDomain,
    AxiMemoryType,
    AxiProtection,
    AxiProtocol,
    AxiResponse,
    beat_address,
    encode_memory_type,
    decode_memory_type,
    pack_burst_length,
    pack_burst_size,
    unpack_burst_length,
    unpack_burst_size,
)


class AxiItem(uvm_sequence_item):
    """AXI 事务对象."""

    def __init__(self, name="axi_item", cfg: AxiConfig = None):
        super().__init__(name)
        self.cfg = cfg

        # 请求字段
        self.access_type = AxiAccessType.WRITE
        self.id = 0
        self.address = 0
        self.burst_length = 1
        self.burst_size = None  # bytes per beat; None -> cfg.byte_width
        self.burst_type = AxiBurstType.INCREMENTING
        self.memory_type = AxiMemoryType.DEVICE_NON_BUFFERABLE
        self.protection = AxiProtection()
        self.qos = 0
        self.lock = 0
        self.domain = None  # ACE-Lite 默认值由 AxCACHE 决定
        self.snoop = 0       # 读写使用各自的 AxSNOOP 编码
        self.bar = 0
        self.addr_user = 0
        self.addr_trace = 0
        self.data_user = []
        self.data_trace = []
        self.response_raw = []
        self.response_user = []
        self.response_trace = []
        # payload
        self.data = []      # 每拍数据
        self.strobe = []    # 每拍字节使能
        self.response = []  # 每拍响应（写只有 1 个）
        # 延迟控制
        self.start_delay = 0
        self.write_data_delay = []
        self.response_delay = []
        self.address_ready_delay = 0
        self.write_data_ready_delay = []
        self.response_ready_delay = []
        # master 需要 driver 回填响应到 sequencer 时置 1
        self.need_response = True

        # begin/end 事件与时间戳
        self._events = {
            "address_begin": Event(),
            "address_end": Event(),
            "write_data_begin": Event(),
            "write_data_end": Event(),
            "response_begin": Event(),
            "response_end": Event(),
        }
        self.address_begin_time = None
        self.address_end_time = None
        self.write_data_begin_time = None
        self.write_data_end_time = None
        self.response_begin_time = None
        self.response_end_time = None

    # ------------------------------------------------------------------
    # 属性辅助
    # ------------------------------------------------------------------
    def is_write(self) -> bool:
        return self.access_type == AxiAccessType.WRITE

    def is_read(self) -> bool:
        return self.access_type == AxiAccessType.READ

    @property
    def _lite(self) -> bool:
        return self.cfg is not None and self.cfg.protocol == AxiProtocol.AXI4LITE

    def get_burst_length(self) -> int:
        if self._lite:
            return 1
        return self.burst_length

    def get_packed_burst_length(self) -> int:
        return pack_burst_length(self.get_burst_length())

    def set_packed_burst_length(self, packed_burst_length: int):
        if self._lite:
            self.burst_length = 1
        else:
            self.burst_length = unpack_burst_length(packed_burst_length)

    def get_burst_size(self) -> int:
        if self.burst_size is not None:
            return self.burst_size
        if self.cfg is not None:
            return self.cfg.byte_width
        return 1

    def get_packed_burst_size(self) -> int:
        return pack_burst_size(self.get_burst_size())

    def set_packed_burst_size(self, packed_burst_size: int):
        if self._lite or self.cfg is None:
            self.burst_size = None
        else:
            self.burst_size = unpack_burst_size(packed_burst_size)

    def get_cache(self) -> int:
        if self._lite:
            return 0
        return encode_memory_type(self.memory_type, self.is_read())

    def get_domain(self) -> int:
        if self.domain is not None:
            return self.domain
        if self.cfg is not None and self.cfg.protocol == AxiProtocol.ACE_LITE:
            return AxiDomain.NON_SHAREABLE if self.get_cache() & 0x2 else AxiDomain.SYSTEM
        return 0

    def put_cache(self, cache: int):
        if self._lite:
            self.memory_type = AxiMemoryType.DEVICE_NON_BUFFERABLE
        else:
            self.memory_type = decode_memory_type(cache, self.is_read())

    # payload 访问（越界安全）
    def get_data(self, index: int) -> int:
        return self.data[index] if index < len(self.data) else 0

    def get_strobe(self, index: int) -> int:
        return self.strobe[index] if index < len(self.strobe) else 0

    def get_response_code(self, index: int) -> AxiResponse:
        if index < len(self.response):
            return self.response[index]
        return AxiResponse.OKAY

    def get_write_data_delay(self, index: int) -> int:
        return (
            self.write_data_delay[index]
            if index < len(self.write_data_delay)
            else 0
        )

    def get_response_delay(self, index: int) -> int:
        return (
            self.response_delay[index]
            if index < len(self.response_delay)
            else 0
        )

    def get_response_ready_delay(self, index: int) -> int:
        return (
            self.response_ready_delay[index]
            if index < len(self.response_ready_delay)
            else 0
        )

    def get_write_data_ready_delay(self, index: int) -> int:
        return (
            self.write_data_ready_delay[index]
            if index < len(self.write_data_ready_delay)
            else 0
        )

    def beat_address(self, index: int) -> int:
        """第 index 拍的字节地址（考虑 FIXED/INCR/WRAP）."""
        return beat_address(
            self.address,
            self.get_burst_size(),
            self.get_burst_length(),
            self.burst_type,
            index,
        )

    def beat_lane_mask(self, index: int) -> int:
        """第 index 拍在数据总线上的合法字节通道掩码."""
        offset = self.beat_address(index) % self.get_data_bus_width_bytes()
        size = self.get_burst_size()
        return ((1 << size) - 1) << offset

    def get_data_bus_width_bytes(self) -> int:
        if self.cfg is not None:
            return self.cfg.byte_width
        return 1

    # ------------------------------------------------------------------
    # begin/end 事件 API（对应 SV 的 begin_address/end_address 等）
    # ------------------------------------------------------------------
    def _begin(self, kind: str):
        event = self._events[f"{kind}_begin"]
        if not event.is_set():
            setattr(self, f"{kind}_begin_time", get_sim_time("ns"))
            event.set()

    def _end(self, kind: str):
        event = self._events[f"{kind}_end"]
        if not event.is_set():
            setattr(self, f"{kind}_end_time", get_sim_time("ns"))
            event.set()

    def _began(self, kind: str) -> bool:
        return self._events[f"{kind}_begin"].is_set()

    def _ended(self, kind: str) -> bool:
        return self._events[f"{kind}_end"].is_set()

    def begin_address(self):
        self._begin("address")

    def end_address(self):
        self._end("address")

    def address_began(self) -> bool:
        return self._began("address")

    def address_ended(self) -> bool:
        return self._ended("address")

    def begin_write_data(self):
        self._begin("write_data")

    def end_write_data(self):
        self._end("write_data")

    def write_data_began(self) -> bool:
        return self._began("write_data")

    def write_data_ended(self) -> bool:
        return self._ended("write_data")

    def begin_response(self):
        self._begin("response")

    def end_response(self):
        self._end("response")

    def response_began(self) -> bool:
        return self._began("response")

    def response_ended(self) -> bool:
        return self._ended("response")

    def request_began(self) -> bool:
        return self.address_began()

    def request_ended(self) -> bool:
        if self.is_write():
            return self.address_ended() and self.write_data_ended()
        return self.address_ended()

    async def wait_for_done(self):
        """等待响应完成."""
        await self._events["response_end"].wait()

    async def wait_for_request_done(self):
        """等待请求（地址+写数据）完成."""
        await self._events["address_end"].wait()
        if self.is_write():
            await self._events["write_data_end"].wait()

    # ------------------------------------------------------------------
    # 随机化（替代 SV constraint）
    # ------------------------------------------------------------------
    def randomize(self, rng: random.Random = None, **overrides):
        """随机化请求侧字段（master 场景）.

        只随机化请求和请求相关的延迟；响应字段保持不变。
        可通过关键字参数覆盖任意字段（在随机化之后赋值）。
        """
        rng = rng or random
        cfg = self.cfg
        if cfg is None:
            raise RuntimeError(
                f"{self.get_name()} has no AxiConfig; item.randomize() needs one"
            )
        lite = cfg.protocol == AxiProtocol.AXI4LITE

        # 先应用显式指定的字段，后续随机化逻辑基于最终取值
        for key, value in overrides.items():
            setattr(self, key, value)

        if "access_type" not in overrides:
            self.access_type = rng.choice(
                (AxiAccessType.WRITE, AxiAccessType.READ)
            )

        if lite:
            self.burst_length = 1
            self.burst_size = None
            self.burst_type = AxiBurstType.FIXED
            self.memory_type = AxiMemoryType.DEVICE_NON_BUFFERABLE
            self.qos = 0
        else:
            if "burst_length" not in overrides:
                self.burst_length = rng.randint(1, cfg.max_burst_length)
            if "burst_size" not in overrides:
                sizes = [
                    size
                    for size in (1, 2, 4, 8, 16, 32, 64, 128)
                    if size <= cfg.byte_width
                ]
                self.burst_size = rng.choice(sizes)
            if "burst_type" not in overrides:
                self.burst_type = rng.choice(
                    (
                        AxiBurstType.FIXED,
                        AxiBurstType.INCREMENTING,
                        AxiBurstType.WRAPPING,
                    )
                )
            if (self.burst_type == AxiBurstType.WRAPPING
                    and self.burst_length not in (2, 4, 8, 16)):
                self.burst_type = AxiBurstType.INCREMENTING
            if "burst_length" not in overrides:
                if self.burst_type == AxiBurstType.FIXED:
                    self.burst_length = min(self.burst_length, 16)
                elif self.burst_type == AxiBurstType.INCREMENTING:
                    self.burst_length = min(self.burst_length, 4096 // self.burst_size)
            if "memory_type" not in overrides:
                self.memory_type = rng.choice(list(AxiMemoryType))
            if "qos" not in overrides:
                self.qos = rng.randint(*cfg.qos_range)

        if cfg.id_width > 0:
            if "id" not in overrides:
                self.id = rng.getrandbits(cfg.id_width)
        else:
            self.id = 0

        if "protection" not in overrides:
            self.protection = AxiProtection.from_value(rng.getrandbits(3))

        # 地址：与 burst_size 对齐且不跨 4KB 边界
        if "address" not in overrides:
            size = self.get_burst_size()
            span = size * self.get_burst_length() if self.burst_type == AxiBurstType.INCREMENTING else size
            address = rng.getrandbits(cfg.address_width) & ~(size - 1)
            if (address & 0xFFF) + span > 4096:
                address &= ~0xFFF
            self.address = address

        # payload
        length = self.get_burst_length()
        if self.is_write():
            if "data" not in overrides:
                self.data = [
                    rng.getrandbits(cfg.data_width) for _ in range(length)
                ]
            if "strobe" not in overrides:
                # strobe 只在本 beat 覆盖的字节通道内随机（AXI 协议要求）
                self.strobe = [
                    rng.getrandbits(cfg.strobe_width)
                    & self.beat_lane_mask(index)
                    for index in range(length)
                ]
        else:
            if "data" not in overrides:
                self.data = []
            if "strobe" not in overrides:
                self.strobe = []

        # 延迟
        if "start_delay" not in overrides:
            self.start_delay = cfg.request_start_delay.next(rng)
        if "write_data_delay" not in overrides:
            if self.is_write():
                self.write_data_delay = [
                    cfg.write_data_delay.next(rng) for _ in range(length)
                ]
            else:
                self.write_data_delay = []
        if "response_ready_delay" not in overrides:
            if self.is_write():
                self.response_ready_delay = [cfg.bready_delay.next(rng)]
            else:
                self.response_ready_delay = [
                    cfg.rready_delay.next(rng) for _ in range(length)
                ]

        return self

    def randomize_response(self, rng: random.Random = None, **overrides):
        """随机化响应侧字段（slave 场景；请求字段保持不变）."""
        rng = rng or random
        cfg = self.cfg
        if cfg is None:
            raise RuntimeError(
                f"{self.get_name()} has no AxiConfig; "
                "item.randomize_response() needs one"
            )
        # 先应用显式指定的字段
        for key, value in overrides.items():
            setattr(self, key, value)
        length = self.get_burst_length()
        response_size = 1 if self.is_write() else length

        weights = (
            cfg.response_weight_okay,
            cfg.response_weight_exokay,
            cfg.response_weight_slave_error,
            cfg.response_weight_decode_error,
        )
        codes = (
            AxiResponse.OKAY,
            AxiResponse.EXOKAY,
            AxiResponse.SLAVE_ERROR,
            AxiResponse.DECODE_ERROR,
        )
        if "response" not in overrides and sum(weights) > 0:
            self.response = [
                rng.choices(codes, weights=weights, k=1)[0]
                for _ in range(response_size)
            ]
        elif "response" not in overrides:
            self.response = [AxiResponse.OKAY] * response_size

        if "data" not in overrides and self.is_read():
            self.data = [
                rng.getrandbits(cfg.data_width) for _ in range(length)
            ]

        if "start_delay" not in overrides:
            self.start_delay = cfg.response_start_delay.next(rng)
        if "response_delay" not in overrides:
            self.response_delay = [
                cfg.response_delay.next(rng) for _ in range(response_size)
            ]
        if "address_ready_delay" not in overrides:
            if self.is_write():
                self.address_ready_delay = cfg.awready_delay.next(rng)
            else:
                self.address_ready_delay = cfg.arready_delay.next(rng)
        if "write_data_ready_delay" not in overrides and self.is_write():
            self.write_data_ready_delay = [
                cfg.wready_delay.next(rng) for _ in range(length)
            ]

        return self

    # ------------------------------------------------------------------
    def __str__(self):
        length = self.get_burst_length()
        size = self.get_burst_size()
        data_width = self.cfg.data_width if self.cfg else 32
        hex_width = max(1, data_width // 4)
        head = (
            f"{self.get_name()}: {self.access_type.value} "
            f"id=0x{self.id:x} addr=0x{self.address:x} "
            f"len={length} size={size} burst={self.burst_type.name}"
        )
        details = []
        if self.is_write() and self.data:
            shown = ", ".join(f"{d:0{hex_width}x}" for d in self.data[:4])
            details.append(
                f"data=[{shown}{'...' if len(self.data) > 4 else ''}]"
            )
            shown = ", ".join(f"{s:x}" for s in self.strobe[:4])
            details.append(
                f"strobe=[{shown}{'...' if len(self.strobe) > 4 else ''}]"
            )
        if self.response:
            shown = ", ".join(r.name for r in self.response[:4])
            details.append(
                f"response=[{shown}{'...' if len(self.response) > 4 else ''}]"
            )
        if self.is_read() and self.data:
            details.append(f"rdata[{len(self.data)} beats]")
        return head + ("  " + " ".join(details) if details else "")


class AxiMasterItem(AxiItem):
    """master agent 使用的 item（默认不需要 driver 回填响应）."""

    def __init__(self, name="axi_master_item", cfg=None):
        super().__init__(name, cfg)
        self.need_response = False


class AxiSlaveItem(AxiItem):
    """slave agent 使用的 item（默认需要响应）."""

    def __init__(self, name="axi_slave_item", cfg=None):
        super().__init__(name, cfg)
        self.need_response = True


class PayloadStore:
    """按拍收集 payload（对应 tvip_axi_payload_store）."""

    def __init__(self, item: AxiItem):
        self.item = item
        self.data = []
        self.strobe = []
        self.response = []
        self.data_user = []
        self.data_trace = []
        self.response_user = []
        self.response_trace = []

    def store_write_data(self, data: int, strobe: int, user: int = 0, trace: int = 0):
        if self.item.is_write():
            self.data.append(data)
            self.strobe.append(strobe)
            self.data_user.append(user)
            self.data_trace.append(trace)

    def store_response(self, response: int, data: int, user: int = 0, trace: int = 0):
        self.response.append(response)
        self.response_user.append(user)
        self.response_trace.append(trace)
        if self.item.is_read():
            self.data.append(data)

    def pack_write_data(self):
        self.item.data = list(self.data)
        self.item.strobe = list(self.strobe)
        self.item.data_user = list(self.data_user)
        self.item.data_trace = list(self.data_trace)

    def pack_response(self):
        self.item.response = [AxiResponse(code & 0x3) for code in self.response]
        self.item.response_raw = list(self.response)
        self.item.response_user = list(self.response_user)
        self.item.response_trace = list(self.response_trace)
        if self.item.is_read():
            self.item.data = list(self.data)

    def get_stored_write_data_count(self) -> int:
        return len(self.data) if self.item.is_write() else 0

    def get_stored_response_count(self) -> int:
        return len(self.response)
