"""
AXI master driver（对应 tvip_axi_master_driver.svh）.

结构：AxiMasterDriver 从 sequencer 取 item，按读写分发到内部的
write/read sub-driver。每个 sub-driver 有三个并发线程：

* address_thread     - 驱动 AW/AR
* write_data_thread  - 驱动 W（仅写）
* response_thread    - 采样 B/R，控制 ready 延迟，回填响应数据

时序约定与 monitor 相同：RisingEdge 后驱动，ReadOnly 区采样；
valid 与 ready 在周期 T 同时为 1 时，本拍在 T+1 边沿完成。
"""

import cocotb
from cocotb.queue import Queue
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge
from pyuvm import uvm_component, uvm_driver

from .bus import ADDRESS_SIDEBANDS, AxiBus, read_bool, read_int, write_val
from .config import AxiConfig
from .item import AxiItem, PayloadStore
from .types import AxiProtocol


class AxiMasterSubDriver(uvm_component):
    """内部组件：单个方向（写或读）的 master 驱动器."""

    def __init__(self, name, parent, cfg: AxiConfig, bus: AxiBus, write_component: bool):
        super().__init__(name, parent)
        self.cfg = cfg
        self.bus = bus
        self.write_component = write_component
        self.default_response_ready = (
            cfg.default_bready if write_component else cfg.default_rready
        )

    def build_phase(self):
        self._address_q = Queue()
        self._write_data_q = Queue() if self.write_component else None
        self._response_stores = {}

    # ------------------------------------------------------------------
    async def run_phase(self):
        while True:
            self._drive_idle()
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
            self._clear_state()

    def _clear_state(self):
        self._address_q = Queue()
        if self.write_component:
            self._write_data_q = Queue()
        self._response_stores = {}

    def put_request(self, item: AxiItem):
        """root driver 分发请求."""
        if item.cfg is None:
            item.cfg = self.cfg
        channel = "aw" if self.write_component else "ar"
        for field, suffix in ADDRESS_SIDEBANDS.items():
            value = item.get_domain() if field == "domain" else getattr(item, field)
            self.bus.validate_sideband(channel + suffix, value)
        if self.write_component:
            for name, values in (("wuser", item.data_user), ("wtrace", item.data_trace)):
                if len(values) > item.get_burst_length():
                    raise ValueError(f"{name} has more entries than the write burst")
                for value in values:
                    self.bus.validate_sideband(name, value)
        self._address_q.put_nowait(item)
        if self._write_data_q is not None:
            self._write_data_q.put_nowait(item)
        self._response_stores.setdefault(item.id, []).append(PayloadStore(item))

    # ------------------------------------------------------------------
    # 地址通道
    # ------------------------------------------------------------------
    async def _address_thread(self):
        while True:
            item = await self._address_q.get()
            delay = item.start_delay
            if delay > 0:
                self._drive_address_valid(False)
                await self._consume(delay)
            self._drive_address(item)
            await self._wait_ready_and_edge(
                self.bus.awready if self.write_component else self.bus.arready
            )
            self._drive_address_valid(False)
            item.end_address()

    async def _write_data_thread(self):
        if not self.write_component:
            return
        while True:
            item = await self._write_data_q.get()
            length = item.get_burst_length()
            for index in range(length):
                delay = item.get_write_data_delay(index)
                if delay > 0:
                    write_val(self.bus.wvalid, 0)
                    await self._consume(delay)
                self._drive_write_data(item, index)
                await self._wait_ready_and_edge(self.bus.wready)
            write_val(self.bus.wvalid, 0)
            item.end_write_data()

    # ------------------------------------------------------------------
    # 响应通道
    # ------------------------------------------------------------------
    async def _response_thread(self):
        busy = False
        current_id = 0
        valid_sig = self.bus.bvalid if self.write_component else self.bus.rvalid
        ready_sig = self.bus.bready if self.write_component else self.bus.rready
        while True:
            # 等待响应 valid 出现（返回时处于 ReadOnly 区，payload 稳定）
            while True:
                await ReadOnly()
                if read_bool(valid_sig):
                    break
                await RisingEdge(self.bus.aclk)

            response_id = self._get_response_id()
            if (not busy) or (response_id != current_id):
                stores = self._response_stores.get(response_id)
                if stores:
                    busy = True
                    current_id = response_id
                    if not stores[0].item.response_began():
                        stores[0].item.begin_response()
                else:
                    busy = False
                    self.logger.warning(
                        "unexpected response: id 0x%x", response_id
                    )
                    await RisingEdge(self.bus.aclk)
                    continue

            store = self._response_stores[current_id][0]
            index = store.get_stored_response_count()
            delay = store.item.get_response_ready_delay(index)

            if self.default_response_ready:
                # ready 默认为 1：本拍立即完成，delay 施加到下一拍之前
                while True:
                    if read_bool(ready_sig):
                        break
                    await RisingEdge(self.bus.aclk)
                    await ReadOnly()
                    if not read_bool(valid_sig):
                        break  # 响应被撤回，重新等待
                if not read_bool(valid_sig):
                    await RisingEdge(self.bus.aclk)  # 跳出 ReadOnly 区
                    continue
                payload = self._capture_response()
                await RisingEdge(self.bus.aclk)  # 本拍完成边沿
                self._store_response(store, payload)
                if delay > 0:
                    write_val(ready_sig, 0)
                    await self._consume(delay)
                    write_val(ready_sig, 1)
            else:
                # ready 默认为 0：延迟后拉高一拍完成握手
                if delay > 0:
                    await self._consume(delay)  # 首个 RisingEdge 同时跳出 RO 区
                else:
                    await RisingEdge(self.bus.aclk)
                write_val(ready_sig, 1)
                while True:
                    await ReadOnly()
                    if read_bool(valid_sig) and read_bool(ready_sig):
                        break
                    await RisingEdge(self.bus.aclk)
                payload = self._capture_response()
                await RisingEdge(self.bus.aclk)  # 本拍完成边沿
                write_val(ready_sig, 0)
                self._store_response(store, payload)

            if store.item.response_ended():
                # 最后一拍已被采样并结束响应
                self._pop_response_store(current_id)
                busy = False

    def _get_response_id(self) -> int:
        if self.cfg.id_width > 0:
            return read_int(
                self.bus.bid if self.write_component else self.bus.rid
            )
        return 0

    def _capture_response(self):
        """在 ReadOnly 区采样响应 payload（必须在完成边沿之前调用）."""
        response = read_int(
            self.bus.bresp if self.write_component else self.bus.rresp
        )
        data = 0 if self.write_component else read_int(self.bus.rdata)
        last = self._get_response_last()
        channel = "b" if self.write_component else "r"
        return response, data, last, self.bus.read(channel + "user"), self.bus.read(channel + "trace")

    def _store_response(self, store: PayloadStore, payload) -> bool:
        """存一拍响应；最后一拍时打包并结束响应."""
        response, data, last, user, trace = payload
        store.store_response(response, data, user, trace)
        if last:
            store.pack_response()
            self._end_response(store.item)
        return last

    def _get_response_last(self) -> bool:
        if self.cfg.protocol != AxiProtocol.AXI4LITE and not self.write_component:
            return read_bool(self.bus.rlast)
        return True

    def _end_response(self, item: AxiItem):
        item.end_response()
        if item.need_response:
            # 通过 root driver 的 seq_item_port 送回 sequencer
            root = self.get_parent()
            root.seq_item_port.put_response(item)

    def _pop_response_store(self, response_id: int):
        stores = self._response_stores.get(response_id)
        if stores:
            stores.pop(0)
            if not stores:
                del self._response_stores[response_id]

    # ------------------------------------------------------------------
    # 驱动原语
    # ------------------------------------------------------------------
    def _drive_address(self, item: AxiItem):
        bus = self.bus
        channel = "aw" if self.write_component else "ar"
        bus.write(channel + "addr", item.address)
        if self.cfg.id_width > 0:
            bus.write(channel + "id", item.id)
        if self.cfg.protocol != AxiProtocol.AXI4LITE:
            bus.write(channel + "len", item.get_packed_burst_length())
            bus.write(channel + "size", item.get_packed_burst_size())
            bus.write(channel + "burst", int(item.burst_type))
            bus.write(channel + "cache", item.get_cache())
            bus.write(channel + "qos", item.qos)
        for field, suffix in ADDRESS_SIDEBANDS.items():
            value = item.get_domain() if field == "domain" else getattr(item, field)
            bus.write(channel + suffix, value)
        bus.write(channel + "prot", item.protection.value)
        bus.write(channel + "valid", 1)

    def _drive_address_valid(self, valid: bool):
        if self.write_component:
            write_val(self.bus.awvalid, int(valid))
        else:
            write_val(self.bus.arvalid, int(valid))

    def _drive_write_data(self, item: AxiItem, index: int):
        bus = self.bus
        write_val(bus.wdata, item.get_data(index))
        write_val(bus.wstrb, item.get_strobe(index))
        bus.write("wuser", item.data_user[index] if index < len(item.data_user) else 0)
        bus.write("wtrace", item.data_trace[index] if index < len(item.data_trace) else 0)
        if self.cfg.protocol != AxiProtocol.AXI4LITE and bus.wlast is not None:
            write_val(bus.wlast, int(index == item.get_burst_length() - 1))
        write_val(bus.wvalid, 1)

    def _drive_idle(self):
        bus = self.bus
        if self.write_component:
            write_val(bus.awvalid, 0)
            write_val(bus.wvalid, 0)
            write_val(bus.bready, int(self.cfg.default_bready))
        else:
            write_val(bus.arvalid, 0)
            write_val(bus.rready, int(self.cfg.default_rready))

    # ------------------------------------------------------------------
    # 时序原语
    # ------------------------------------------------------------------
    async def _consume(self, cycles: int):
        for _ in range(cycles):
            await RisingEdge(self.bus.aclk)

    async def _wait_ready_and_edge(self, ready_sig):
        """等待 ready（ReadOnly 采样），返回前推进到完成边沿（纯驱动侧使用）."""
        while True:
            await ReadOnly()
            if read_bool(ready_sig):
                break
            await RisingEdge(self.bus.aclk)
        await RisingEdge(self.bus.aclk)


class AxiMasterWriteSubDriver(AxiMasterSubDriver):
    def __init__(self, name, parent, cfg, bus):
        super().__init__(name, parent, cfg, bus, write_component=True)


class AxiMasterReadSubDriver(AxiMasterSubDriver):
    def __init__(self, name, parent, cfg, bus):
        super().__init__(name, parent, cfg, bus, write_component=False)


class AxiMasterDriver(uvm_driver):
    """master agent 的 driver：分发 item 到写/读 sub-driver."""

    def __init__(self, name, parent, cfg: AxiConfig = None, bus: AxiBus = None):
        super().__init__(name, parent)
        self.cfg = cfg
        self.bus = bus

    def build_phase(self):
        self.write_driver = AxiMasterWriteSubDriver(
            "write_driver", self, self.cfg, self.bus
        )
        self.read_driver = AxiMasterReadSubDriver(
            "read_driver", self, self.cfg, self.bus
        )

    async def run_phase(self):
        while True:
            item = await self.seq_item_port.get_next_item()
            if item.is_write():
                self.write_driver.put_request(item)
            else:
                self.read_driver.put_request(item)
            self.seq_item_port.item_done()
