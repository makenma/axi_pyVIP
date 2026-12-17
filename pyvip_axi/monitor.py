"""
AXI monitor（对应 tvip_axi_monitor_base.svh）.

采样模式（与 SV clocking block 等价）::

    await RisingEdge(clk)   # 进入周期 T
    await ReadOnly()        # 采样周期 T 的稳定值
    ...                     # valid/ready 都为 1 时，本拍在 T+1 边沿完成

地址/写数据/响应三个线程，输出 address_item/request_item/response_item/item
四个 analysis 端口。
"""

import cocotb
from cocotb.queue import Queue
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge
from pyuvm import uvm_analysis_port, uvm_monitor

from .bus import ADDRESS_SIDEBANDS, AxiBus, read_bool, read_int
from .config import AxiConfig
from .item import AxiItem, PayloadStore
from .types import (
    AxiAccessType,
    AxiBurstType,
    AxiMemoryType,
    AxiProtocol,
    decode_memory_type,
    unpack_burst_length,
    unpack_burst_size,
)


class AxiMonitor(uvm_monitor):
    """写/读通道监视器.

    :param write_component: True 监视写通道（AW/W/B），False 监视读通道（AR/R）
    :param item_type: 生成的 item 类型（AxiMasterItem / AxiSlaveItem）
    """

    def __init__(self, name, parent, write_component=True, item_type=AxiItem):
        super().__init__(name, parent)
        self.write_component = write_component
        self.item_type = item_type
        self.cfg: AxiConfig = None
        self.bus: AxiBus = None

    def build_phase(self):
        self.address_item_port = uvm_analysis_port("address_item_port", self)
        self.request_item_port = uvm_analysis_port("request_item_port", self)
        self.response_item_port = uvm_analysis_port("response_item_port", self)
        self.item_port = uvm_analysis_port("item_port", self)
        # 地址通道 valid 出现时（握手完成前）发出的 reactive 请求端口，
        # 对应 SV slave monitor 在 begin_address 里的 write_request
        self.request_begin_item_port = uvm_analysis_port(
            "request_begin_item_port", self
        )
        # 地址已到但写数据未到/写数据先于地址到达的两种 store 队列
        self._write_data_stores = [[], []]
        self._response_stores = {}

    # ------------------------------------------------------------------
    async def run_phase(self):
        while True:
            # 复位期间保持空闲，复位释放后启动采样线程
            if not read_bool(self.bus.areset_n):
                await RisingEdge(self.bus.areset_n)
            tasks = [
                cocotb.start_soon(self._address_thread()),
                cocotb.start_soon(self._write_data_thread()),
                cocotb.start_soon(self._response_thread()),
            ]
            await FallingEdge(self.bus.areset_n)
            for task in tasks:
                task.cancel()
            self._clear_stores()

    def _clear_stores(self):
        self._write_data_stores = [[], []]
        self._response_stores = {}

    # ------------------------------------------------------------------
    # 地址通道
    # ------------------------------------------------------------------
    async def _address_thread(self):
        await RisingEdge(self.bus.aclk)
        item = None
        while True:
            await ReadOnly()
            if read_bool(self.bus.awvalid if self.write_component else self.bus.arvalid):
                if item is None:
                    item = self._sample_address()
                    self.begin_address(item)
                ready = self.bus.awready if self.write_component else self.bus.arready
                if read_bool(ready):
                    await RisingEdge(self.bus.aclk)  # 本拍完成边沿
                    self._finish_address(item)
                    item = None
                    continue
            await RisingEdge(self.bus.aclk)

    def _sample_address(self) -> AxiItem:
        bus, cfg = self.bus, self.cfg
        # 写数据先于地址到达：复用已创建的 store
        if self.write_component and len(self._write_data_stores[1]) > 0:
            store = self._write_data_stores[1].pop(0)
            item = store.item
        else:
            item = self.item_type("axi_item", cfg)
            store = PayloadStore(item)
            if self.write_component:
                self._write_data_stores[0].append(store)

        item.access_type = (
            AxiAccessType.WRITE if self.write_component else AxiAccessType.READ
        )
        if cfg.id_width > 0:
            item.id = read_int(bus.awid if self.write_component else bus.arid)
        else:
            item.id = 0
        item.address = read_int(bus.awaddr if self.write_component else bus.araddr)
        if cfg.protocol != AxiProtocol.AXI4LITE:
            packed_length = read_int(bus.awlen if self.write_component else bus.arlen)
            item.burst_length = unpack_burst_length(packed_length)
            packed_size = read_int(bus.awsize if self.write_component else bus.arsize)
            item.burst_size = unpack_burst_size(packed_size)
            item.burst_type = AxiBurstType(
                read_int(bus.awburst if self.write_component else bus.arburst) & 0x3
            )
            cache = read_int(bus.awcache if self.write_component else bus.arcache)
            item.memory_type = decode_memory_type(cache, item.is_read())
        else:
            item.burst_length = 1
            item.burst_size = None
            item.burst_type = AxiBurstType.FIXED
            item.memory_type = AxiMemoryType.DEVICE_NON_BUFFERABLE
        item.protection.from_value(
            read_int(bus.awprot if self.write_component else bus.arprot) & 0x7
        )
        item.qos = read_int(bus.awqos if self.write_component else bus.arqos) & 0xF
        channel = "aw" if self.write_component else "ar"
        for field, suffix in ADDRESS_SIDEBANDS.items():
            if bus.has(channel + suffix):
                setattr(item, field, bus.read(channel + suffix))
        # 按 id 注册响应 store（对应 response_stores[item.id].push_back）
        self._response_stores.setdefault(item.id, []).append(store)
        return item

    def _finish_address(self, item: AxiItem):
        item.end_address()
        self.address_item_port.write(item)
        if item.request_ended():
            self.request_item_port.write(item)

    # ------------------------------------------------------------------
    # 写数据通道
    # ------------------------------------------------------------------
    async def _write_data_thread(self):
        if not self.write_component:
            return
        await RisingEdge(self.bus.aclk)
        store = None
        while True:
            await ReadOnly()
            if read_bool(self.bus.wvalid):
                if store is None:
                    store = self._get_write_data_store()
                    self.begin_write_data(store.item)
                if read_bool(self.bus.wready):
                    data = read_int(self.bus.wdata)
                    strobe = read_int(self.bus.wstrb)
                    user = self.bus.read("wuser")
                    trace = self.bus.read("wtrace")
                    if self.cfg.protocol != AxiProtocol.AXI4LITE and self.bus.wlast is not None:
                        last = read_bool(self.bus.wlast)
                    else:
                        last = True
                    await RisingEdge(self.bus.aclk)  # 本拍完成边沿
                    store.store_write_data(data, strobe, user, trace)
                    if last:
                        store.pack_write_data()
                        self._finish_write_data(store.item)
                        store = None
                    continue
            await RisingEdge(self.bus.aclk)

    def _get_write_data_store(self) -> PayloadStore:
        if len(self._write_data_stores[0]) > 0:
            return self._write_data_stores[0].pop(0)
        item = self.item_type("axi_item", self.cfg)
        item.access_type = AxiAccessType.WRITE
        store = PayloadStore(item)
        self._write_data_stores[1].append(store)
        return store

    def _finish_write_data(self, item: AxiItem):
        item.end_write_data()
        if item.request_ended():
            self.request_item_port.write(item)

    # ------------------------------------------------------------------
    # 响应通道
    # ------------------------------------------------------------------
    async def _response_thread(self):
        await RisingEdge(self.bus.aclk)
        busy = False
        current_id = 0
        while True:
            await ReadOnly()
            if read_bool(self.bus.bvalid if self.write_component else self.bus.rvalid):
                response_id = self._get_response_id()
                if (not busy) or (response_id != current_id):
                    if self._is_valid_response(response_id):
                        busy = True
                        current_id = response_id
                        store = self._response_stores[current_id][0]
                        if not store.item.response_began():
                            self.begin_response(store.item)
                    else:
                        busy = False
                        self.logger.warning(
                            "unexpected response: id 0x%x", response_id
                        )
                        await RisingEdge(self.bus.aclk)
                        continue
                ready = self.bus.bready if self.write_component else self.bus.rready
                if read_bool(ready):
                    # 采样必须在本拍完成边沿之前（ReadOnly 区）
                    response = read_int(
                        self.bus.bresp if self.write_component else self.bus.rresp
                    )
                    data = (
                        0
                        if self.write_component
                        else read_int(self.bus.rdata)
                    )
                    channel = "b" if self.write_component else "r"
                    user = self.bus.read(channel + "user")
                    trace = self.bus.read(channel + "trace")
                    last = self._get_response_last()
                    await RisingEdge(self.bus.aclk)  # 本拍完成边沿
                    self._sample_response(current_id, response, data, last, user, trace)
                    busy = False if last else busy
                    continue
            await RisingEdge(self.bus.aclk)

    def _get_response_id(self) -> int:
        if self.cfg.id_width > 0:
            return read_int(self.bus.bid if self.write_component else self.bus.rid)
        return 0

    def _get_response_last(self) -> bool:
        if self.cfg.protocol != AxiProtocol.AXI4LITE:
            if self.write_component:
                return True
            return read_bool(self.bus.rlast)
        return True

    def _is_valid_response(self, response_id: int) -> bool:
        return bool(self._response_stores.get(response_id))

    def _sample_response(self, response_id, response, data, last, user, trace):
        store = self._response_stores[response_id][0]
        store.store_response(response, data, user, trace)
        if last:
            store.pack_response()
            self.end_response(store.item)
            self._response_stores[response_id].pop(0)
            if not self._response_stores[response_id]:
                del self._response_stores[response_id]

    # ------------------------------------------------------------------
    # begin/end 钩子（slave monitor 把地址请求直接转给 sequencer）
    # ------------------------------------------------------------------
    def begin_address(self, item: AxiItem):
        item.begin_address()
        self.request_begin_item_port.write(item)

    def end_address(self, item: AxiItem):
        item.end_address()

    def begin_write_data(self, item: AxiItem):
        item.begin_write_data()

    def end_write_data(self, item: AxiItem):
        item.end_write_data()

    def begin_response(self, item: AxiItem):
        item.begin_response()

    def end_response(self, item: AxiItem):
        item.end_response()
        self.item_port.write(item)
        self.response_item_port.write(item)


class AxiMasterWriteMonitor(AxiMonitor):
    def __init__(self, name, parent, **kwargs):
        kwargs.setdefault("item_type", AxiItem)
        super().__init__(name, parent, write_component=True, **kwargs)


class AxiMasterReadMonitor(AxiMonitor):
    def __init__(self, name, parent, **kwargs):
        kwargs.setdefault("item_type", AxiItem)
        super().__init__(name, parent, write_component=False, **kwargs)
