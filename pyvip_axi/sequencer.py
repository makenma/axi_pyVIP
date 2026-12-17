"""
sequencer（对应 tvip_axi_master_sequencer / tvip_axi_slave_sequencer）.

master sequencer 直接使用 pyuvm 的 uvm_sequencer；
slave sequencer 额外提供 reactive 的 get_request()——
从 monitor 的"地址开始"端口接收请求 item。
"""

from cocotb.queue import Queue
from pyuvm import uvm_sequencer, uvm_subscriber

from .config import AxiConfig
from .item import AxiItem
from .memory import AxiMemory
from .types import AxiAccessType


class AxiMasterSequencer(uvm_sequencer):
    """master sequencer；agent 会把 cfg 挂到本组件上."""

    def __init__(self, name, parent=None, cfg: AxiConfig = None):
        super().__init__(name, parent)
        self.cfg = cfg


class AxiRequestSubscriber(uvm_subscriber):
    """把 monitor 发来的请求按读写类型分发到两个队列."""

    def __init__(self, name, parent):
        super().__init__(name, parent)
        self.write_q = Queue()
        self.read_q = Queue()

    def write(self, item: AxiItem):
        if item.is_write():
            self.write_q.put_nowait(item)
        else:
            self.read_q.put_nowait(item)


class AxiSlaveSequencer(uvm_sequencer):
    """slave sequencer：driver 拉取 item 的同时支持序列获取总线请求."""

    def __init__(self, name, parent=None, cfg: AxiConfig = None):
        super().__init__(name, parent)
        self.cfg = cfg
        self.memory: AxiMemory = None
        self.request_subscriber = None

    def build_phase(self):
        super().build_phase()
        self.request_subscriber = AxiRequestSubscriber("request_subscriber", self)

    async def get_request(self, access_type: AxiAccessType) -> AxiItem:
        """阻塞获取一条总线请求（slave 默认序列使用）."""
        queue = (
            self.request_subscriber.write_q
            if access_type == AxiAccessType.WRITE
            else self.request_subscriber.read_q
        )
        return await queue.get()
