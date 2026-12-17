"""
pyvip_axi - 基于 pyuvm + cocotb 的 AXI4/AXI4-Lite/ACE-Lite VIP.

参考 tvip-axi (SystemVerilog UVM VIP) 的架构实现：

* AxiMasterAgent / AxiSlaveAgent
* 支持 AXI4、AXI4-Lite 与 ACE-Lite 主端请求
* 延迟/间隔注入（请求、写数据、响应、各通道 ready）
* in-order / out-of-order 响应、read interleave、outstanding 限制
* slave 端带后备存储（写后读数据一致）
"""

from .agent import AxiMasterAgent, AxiSlaveAgent, AxiSlaveDataMonitor
from .bus import AxiBus, AXI_SIGNALS, read_bool, read_int, write_val
from .checker import AxiProtocolChecker, AxiProtocolViolation
from .config import AxiConfig, DelayConfig
from .item import AxiItem, AxiMasterItem, AxiSlaveItem, PayloadStore
from .master_driver import AxiMasterDriver
from .memory import AxiMemory
from .monitor import AxiMonitor
from .sequences import (
    AxiItemSequence,
    AxiMasterAccessSequence,
    AxiMasterReadSequence,
    AxiMasterWriteSequence,
    AxiSlaveDefaultSequence,
)
from .sequencer import AxiMasterSequencer, AxiSlaveSequencer
from .slave_driver import AxiSlaveDriver
from .types import (
    AxiAccessType,
    AxiBurstType,
    AxiDomain,
    AxiMemoryType,
    AxiOrderingMode,
    AxiProtection,
    AxiProtocol,
    AxiResponse,
    beat_address,
    decode_memory_type,
    encode_memory_type,
)

__version__ = "0.1.0"

__all__ = [
    "AxiAccessType",
    "AxiBurstType",
    "AxiBus",
    "AxiConfig",
    "AxiDomain",
    "AxiItem",
    "AxiItemSequence",
    "AxiMasterAccessSequence",
    "AxiMasterAgent",
    "AxiMasterDriver",
    "AxiMasterItem",
    "AxiMasterReadSequence",
    "AxiMasterSequencer",
    "AxiMasterWriteSequence",
    "AxiMemory",
    "AxiMemoryType",
    "AxiMonitor",
    "AxiOrderingMode",
    "AxiProtection",
    "AxiProtocol",
    "AxiProtocolChecker",
    "AxiProtocolViolation",
    "AxiResponse",
    "AxiSlaveAgent",
    "AxiSlaveDataMonitor",
    "AxiSlaveDefaultSequence",
    "AxiSlaveDriver",
    "AxiSlaveItem",
    "AxiSlaveSequencer",
    "AXI_SIGNALS",
    "DelayConfig",
    "PayloadStore",
    "beat_address",
    "decode_memory_type",
    "encode_memory_type",
    "read_bool",
    "read_int",
    "write_val",
]
