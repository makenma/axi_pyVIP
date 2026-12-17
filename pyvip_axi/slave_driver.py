"""
AXI slave driver（对应 tvip_axi_slave_driver.svh）.

三个并发线程（读 sub-driver 只有地址 ready + 响应两个）：

* drive_ready_thread x2 - AW/AR ready 与 W ready，延迟来自 item 队列或配置随机
* response_thread      - 从响应队列取 item，按 in-order/out-of-order 策略和
                          read interleave 尺寸驱动 B/R

响应只有在请求握手完成（+ start_delay）后才进入响应队列，
由 _SlaveStartDelayConsumer 管理。
"""

import random

import cocotb
from cocotb.queue import Queue
from cocotb.triggers import Event, FallingEdge, ReadOnly, RisingEdge
from pyuvm import uvm_component, uvm_driver

from .bus import AxiBus, read_bool, read_int, write_val
from .config import AxiConfig
from .item import AxiItem
from .types import AxiOrderingMode, AxiProtocol


class _SlaveStartDelayConsumer:
    """请求完成后再延迟 start_delay 个周期，把 item 送入响应队列."""

    def __init__(self, parent):
        self.parent = parent
        self.bus = parent.bus
        self.notifier = Event()
        self._delay_qs = {}
        self._tasks = {}

    def consume_start_delay(self, item: AxiItem, queue_id: int, response_q: Queue):
        if queue_id not in self._delay_qs:
            self._delay_qs[queue_id] = Queue()
            self._tasks[queue_id] = cocotb.start_soon(
                self._delay_thread(queue_id, self._delay_qs[queue_id], response_q)
            )
        self._delay_qs[queue_id].put_nowait(item)

    async def _delay_thread(self, queue_id: int, delay_q: Queue, response_q: Queue):
        while True:
            item = await delay_q.get()
            await item.wait_for_request_done()
            for _ in range(item.start_delay):
                await RisingEdge(self.bus.aclk)
            await response_q.put(item)
            self.notifier.set()
            self.notifier.clear()

    async def wait_for_active_response(self):
        await self.notifier.wait()

    def do_reset(self):
        for task in self._tasks.values():
            task.cancel()
        self._delay_qs = {}
        self._tasks = {}


class _ResponseItem:
    """正在发送中的响应及其进度."""

    def __init__(self, item: AxiItem):
        self.item = item
        self.index = 0

    def get_id(self) -> int:
        return self.item.id

    def get_response_status(self) -> int:
        return int(self.item.get_response_code(self.index))

    def get_data(self) -> int:
        if self.item.is_read():
            return self.item.get_data(self.index)
        return 0

    def get_last(self) -> bool:
        if self.item.is_read():
            return (self.index + 1) == self.item.get_burst_length()
        return True

    def get_delay(self) -> int:
        return self.item.get_response_delay(self.index)

    def is_last_response_done(self) -> bool:
        return self.item.is_write() or (self.index == self.item.get_burst_length())

    def next(self):
        self.index += 1


class AxiSlaveSubDriver(uvm_component):
    """内部组件：单个方向（写或读）的 slave 驱动器."""

    def __init__(self, name, parent, cfg: AxiConfig, bus: AxiBus, write_component: bool):
        super().__init__(name, parent)
        self.cfg = cfg
        self.bus = bus
        self.write_component = write_component

    def build_phase(self):
        # 0: 地址通道（AW/AR），1: 写数据通道（W）
        self._ready_delay_queues = ([], [])
        self._preceded_ready_count = [0, 0]
        self.start_delay_consumer = _SlaveStartDelayConsumer(self)
        self._response_qs = {}
        self._active_responses = []
        self._active_ids = []
        self._current_index = 0

    # ------------------------------------------------------------------
    async def run_phase(self):
        while True:
            self._drive_idle()
            self._clear_state()
            if not read_bool(self.bus.areset_n):
                await RisingEdge(self.bus.areset_n)
            tasks = [
                cocotb.start_soon(self._drive_ready_thread(0)),
                cocotb.start_soon(self._drive_ready_thread(1)),
                cocotb.start_soon(self._response_thread()),
            ]
            await FallingEdge(self.bus.areset_n)
            for task in tasks:
                task.cancel()
            self._clear_state()

    def _clear_state(self):
        self.start_delay_consumer.do_reset()
        self._ready_delay_queues = ([], [])
        self._preceded_ready_count = [0, 0]
        self._response_qs = {}
        self._active_responses = []
        self._active_ids = []

    # ------------------------------------------------------------------
    def put_request(self, item: AxiItem):
        """root driver 分发请求：登记 ready 延迟并启动响应延迟流程."""
        self._ready_delay_queues[0].append(item.address_ready_delay)
        if self.write_component:
            for index in range(item.get_burst_length()):
                self._ready_delay_queues[1].append(
                    item.get_write_data_ready_delay(index)
                )

        if self.cfg.response_ordering == AxiOrderingMode.OUT_OF_ORDER:
            queue_id = item.id
        else:
            queue_id = 0

        if queue_id not in self._response_qs:
            self._response_qs[queue_id] = Queue()
        self.start_delay_consumer.consume_start_delay(
            item, queue_id, self._response_qs[queue_id]
        )

    # ------------------------------------------------------------------
    # ready 控制
    # ------------------------------------------------------------------
    async def _drive_ready_thread(self, channel: int):
        """channel: 0=地址(AW/AR), 1=写数据(W，仅写 sub-driver)."""
        if channel == 1 and not self.write_component:
            return
        if channel == 1:
            default_ready = self.cfg.default_wready
            delay_cfg = self.cfg.wready_delay
            valid_sig, ready_sig = self.bus.wvalid, self.bus.wready
        elif self.write_component:
            default_ready = self.cfg.default_awready
            delay_cfg = self.cfg.awready_delay
            valid_sig, ready_sig = self.bus.awvalid, self.bus.awready
        else:
            default_ready = self.cfg.default_arready
            delay_cfg = self.cfg.arready_delay
            valid_sig, ready_sig = self.bus.arvalid, self.bus.arready

        await RisingEdge(self.bus.aclk)
        while True:
            # 等待请求 valid（ReadOnly 区采样）
            while True:
                await ReadOnly()
                if read_bool(valid_sig):
                    break
                await RisingEdge(self.bus.aclk)

            delay = self._get_ready_delay(channel, delay_cfg)
            if default_ready:
                # ready 一直为 1，本拍在下一个边沿完成
                await RisingEdge(self.bus.aclk)
                if delay > 0:
                    # 随后把 ready 拉低 delay 个周期再拉高
                    write_val(ready_sig, 0)
                    await self._consume(delay)
                    write_val(ready_sig, 1)
            else:
                # ready 平时为 0：延迟后拉高一拍完成握手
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
                await RisingEdge(self.bus.aclk)  # 本拍完成边沿
                write_val(ready_sig, 0)

    def _get_ready_delay(self, channel: int, delay_cfg) -> int:
        """优先使用 item 提供的延迟；没有 item 时按配置随机."""
        queue = self._ready_delay_queues[channel]
        if len(queue) > self._preceded_ready_count[channel]:
            # 跳过已经用随机延迟处理过的拍对应的登记
            for _ in range(self._preceded_ready_count[channel]):
                queue.pop(0)
            self._preceded_ready_count[channel] = 0
            return queue.pop(0)
        # 没有可用的 item 延迟（或计数失衡），按配置随机
        self._preceded_ready_count[channel] += 1
        return delay_cfg.next()

    # ------------------------------------------------------------------
    # 响应
    # ------------------------------------------------------------------
    async def _response_thread(self):
        while True:
            wrap = await self._get_next_response_item()
            if wrap is None:
                continue
            if not wrap.item.response_began():
                wrap.item.begin_response()
            size = self._get_response_size(wrap)
            for _ in range(size):
                await self._execute_response_item(wrap)
            if wrap.is_last_response_done():
                self._active_responses.pop(self._current_index)
                self._active_ids.pop(self._current_index)

    async def _get_next_response_item(self):
        if self._no_response():
            await self.start_delay_consumer.wait_for_active_response()
            if not read_bool(self.bus.areset_n):
                return None
        for queue_id, response_q in list(self._response_qs.items()):
            if response_q.qsize() == 0:
                continue
            if not self._is_acceptable_response(queue_id):
                continue
            item = await response_q.get()
            self._active_responses.append(_ResponseItem(item))
            self._active_ids.append(queue_id)

        if not self._active_responses:
            return None
        self._current_index = self._select_response()
        return self._active_responses[self._current_index]

    def _no_response(self) -> bool:
        if self._active_responses:
            return False
        for response_q in self._response_qs.values():
            if response_q.qsize() > 0:
                return False
        return True

    def _is_acceptable_response(self, queue_id: int) -> bool:
        if queue_id in self._active_ids:
            return False
        if self.cfg.outstanding_responses > 0:
            return (
                len(self._active_responses) < self.cfg.outstanding_responses
            )
        return True

    def _select_response(self) -> int:
        if (
            self.cfg.response_ordering == AxiOrderingMode.OUT_OF_ORDER
            and len(self._active_responses) > 1
        ):
            return random.randrange(len(self._active_responses))
        return 0

    def _get_response_size(self, wrap: _ResponseItem) -> int:
        if self.write_component:
            return 1
        if not self.cfg.enable_response_interleaving:
            return wrap.item.get_burst_length()
        return self._randomize_response_size(wrap)

    def _randomize_response_size(self, wrap: _ResponseItem) -> int:
        remaining = wrap.item.get_burst_length() - wrap.index
        minimum = self.cfg.min_interleave_size
        maximum = self.cfg.max_interleave_size
        low = 1
        high = remaining
        if minimum > 0 and remaining >= minimum:
            low = minimum
        if maximum > 0:
            high = min(high, maximum)
        return random.randint(low, high)

    async def _execute_response_item(self, wrap: _ResponseItem):
        delay = wrap.get_delay()
        if delay > 0:
            self._drive_response(False, None)
            await self._consume(delay)
        self._drive_response(True, wrap)
        ready_sig = self.bus.bready if self.write_component else self.bus.rready
        while True:
            await ReadOnly()
            if read_bool(ready_sig):
                break
            await RisingEdge(self.bus.aclk)
        await RisingEdge(self.bus.aclk)  # 本拍完成边沿
        self._drive_response(False, None)

        wrap.next()
        if wrap.is_last_response_done():
            self._end_response(wrap.item)

    def _end_response(self, item: AxiItem):
        item.end_response()

    # ------------------------------------------------------------------
    # 驱动原语
    # ------------------------------------------------------------------
    def _drive_response(self, valid: bool, wrap: _ResponseItem):
        bus = self.bus
        if self.write_component:
            if valid:
                if self.cfg.id_width > 0 and bus.bid is not None:
                    write_val(bus.bid, wrap.get_id())
                write_val(bus.bresp, wrap.get_response_status())
            write_val(bus.bvalid, int(valid))
        else:
            if valid:
                if self.cfg.id_width > 0 and bus.rid is not None:
                    write_val(bus.rid, wrap.get_id())
                write_val(bus.rresp, wrap.get_response_status())
                write_val(bus.rdata, wrap.get_data())
                if self.cfg.protocol != AxiProtocol.AXI4LITE and bus.rlast is not None:
                    write_val(bus.rlast, int(wrap.get_last()))
            write_val(bus.rvalid, int(valid))

    def _drive_idle(self):
        bus = self.bus
        if self.write_component:
            write_val(bus.awready, int(self.cfg.default_awready))
            write_val(bus.wready, int(self.cfg.default_wready))
            write_val(bus.bvalid, 0)
        else:
            write_val(bus.arready, int(self.cfg.default_arready))
            write_val(bus.rvalid, 0)

    async def _consume(self, cycles: int):
        for _ in range(cycles):
            await RisingEdge(self.bus.aclk)


class AxiSlaveWriteSubDriver(AxiSlaveSubDriver):
    def __init__(self, name, parent, cfg, bus):
        super().__init__(name, parent, cfg, bus, write_component=True)


class AxiSlaveReadSubDriver(AxiSlaveSubDriver):
    def __init__(self, name, parent, cfg, bus):
        super().__init__(name, parent, cfg, bus, write_component=False)


class AxiSlaveDriver(uvm_driver):
    """slave agent 的 driver：分发 item 到写/读 sub-driver."""

    def __init__(self, name, parent, cfg: AxiConfig = None, bus: AxiBus = None):
        super().__init__(name, parent)
        self.cfg = cfg
        self.bus = bus

    def build_phase(self):
        self.write_driver = AxiSlaveWriteSubDriver(
            "write_driver", self, self.cfg, self.bus
        )
        self.read_driver = AxiSlaveReadSubDriver(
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
