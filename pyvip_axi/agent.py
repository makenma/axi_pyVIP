"""
agent（对应 tvip_axi_master_agent / tvip_axi_slave_agent）.

用法（在 uvm_env/uvm_test 的 build_phase 里）::

    self.master_agent = AxiMasterAgent("master_agent", self, cfg=m_cfg,
                                       bus=AxiBus.from_entity(dut, "m_axi_"))
    self.slave_agent = AxiSlaveAgent("slave_agent", self, cfg=s_cfg,
                                     bus=AxiBus.from_entity(dut, "s_axi_"))

is_active 可以通过 ConfigDB 设置（"is_active" 字段，
uvm_active_passive_enum.UVM_PASSIVE），默认 ACTIVE。
"""

from pyuvm import (
    UVMConfigItemNotFound,
    uvm_active_passive_enum,
    uvm_agent,
    uvm_analysis_port,
    uvm_subscriber,
)

from .bus import AxiBus
from .checker import AxiProtocolChecker
from .config import AxiConfig
from .item import AxiItem, AxiMasterItem, AxiSlaveItem
from .master_driver import AxiMasterDriver
from .memory import AxiMemory
from .monitor import AxiMonitor
from .sequencer import AxiMasterSequencer, AxiSlaveSequencer
from .slave_driver import AxiSlaveDriver


class AxiMasterAgent(uvm_agent):
    """master agent：sequencer + driver + 写/读 monitor."""

    def __init__(self, name, parent, cfg: AxiConfig = None, bus: AxiBus = None):
        super().__init__(name, parent)
        self.cfg = cfg
        self.bus = bus

    def build_phase(self):
        super().build_phase()
        if self.cfg is None:
            try:
                self.cfg = self.cdb_get("cfg")
            except UVMConfigItemNotFound:
                raise RuntimeError(
                    f"{self.get_full_name()} needs an AxiConfig "
                    "(pass cfg=... or set ConfigDB 'cfg')"
                ) from None
        if self.bus is None:
            try:
                self.bus = self.cdb_get("bus")
            except UVMConfigItemNotFound:
                raise RuntimeError(
                    f"{self.get_full_name()} needs an AxiBus "
                    "(pass bus=... or set ConfigDB 'bus')"
                ) from None

        self.checker = None
        if self.cfg.protocol_checks_enable:
            self.checker = AxiProtocolChecker("checker", self, self.cfg, self.bus)
        self.item_port = uvm_analysis_port("item_port", self)

        self.write_monitor = AxiMonitor(
            "write_monitor", self, write_component=True, item_type=AxiMasterItem
        )
        self.read_monitor = AxiMonitor(
            "read_monitor", self, write_component=False, item_type=AxiMasterItem
        )

        if self.active():
            self.sequencer = AxiMasterSequencer("sequencer", self, self.cfg)
            self.driver = AxiMasterDriver("driver", self, self.cfg, self.bus)

    def connect_phase(self):
        super().connect_phase()
        self.write_monitor.cfg = self.cfg
        self.read_monitor.cfg = self.cfg
        self.write_monitor.bus = self.bus
        self.read_monitor.bus = self.bus
        self.write_monitor.item_port.connect(self.item_port)
        self.read_monitor.item_port.connect(self.item_port)
        if self.active():
            self.driver.seq_item_port.connect(self.sequencer.seq_item_export)


class AxiSlaveDataMonitor(uvm_subscriber):
    """把写请求的数据写入后备存储（对应 tvip_axi_slave_data_monitor）."""

    def __init__(self, name, parent):
        super().__init__(name, parent)
        self.memory = None

    def write(self, item: AxiItem):
        if item.is_write() and self.memory is not None:
            self.memory.put_item(item)


class AxiSlaveAgent(uvm_agent):
    """slave agent：reactive sequencer + driver + 写/读 monitor + 后备存储."""

    def __init__(self, name, parent, cfg: AxiConfig = None, bus: AxiBus = None):
        super().__init__(name, parent)
        self.cfg = cfg
        self.bus = bus

    def build_phase(self):
        super().build_phase()
        if self.cfg is None:
            try:
                self.cfg = self.cdb_get("cfg")
            except UVMConfigItemNotFound:
                raise RuntimeError(
                    f"{self.get_full_name()} needs an AxiConfig "
                    "(pass cfg=... or set ConfigDB 'cfg')"
                ) from None
        if self.bus is None:
            try:
                self.bus = self.cdb_get("bus")
            except UVMConfigItemNotFound:
                raise RuntimeError(
                    f"{self.get_full_name()} needs an AxiBus "
                    "(pass bus=... or set ConfigDB 'bus')"
                ) from None

        self.checker = None
        if self.cfg.protocol_checks_enable:
            self.checker = AxiProtocolChecker("checker", self, self.cfg, self.bus)
        self.item_port = uvm_analysis_port("item_port", self)
        self.memory = AxiMemory(self.cfg.byte_width)

        self.write_monitor = AxiMonitor(
            "write_monitor", self, write_component=True, item_type=AxiSlaveItem
        )
        self.read_monitor = AxiMonitor(
            "read_monitor", self, write_component=False, item_type=AxiSlaveItem
        )
        self.data_monitor = AxiSlaveDataMonitor("data_monitor", self)
        self.data_monitor.memory = self.memory

        if self.active():
            self.sequencer = AxiSlaveSequencer("sequencer", self, self.cfg)
            self.sequencer.memory = self.memory
            self.driver = AxiSlaveDriver("driver", self, self.cfg, self.bus)

    def connect_phase(self):
        super().connect_phase()
        for monitor in (self.write_monitor, self.read_monitor):
            monitor.cfg = self.cfg
            monitor.bus = self.bus
            monitor.item_port.connect(self.item_port)
            if self.active():
                monitor.request_begin_item_port.connect(
                    self.sequencer.request_subscriber.analysis_export
                )
        self.write_monitor.request_item_port.connect(
            self.data_monitor.analysis_export
        )
        if self.active():
            self.driver.seq_item_port.connect(self.sequencer.seq_item_export)
