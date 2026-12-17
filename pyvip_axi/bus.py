"""
AxiBus: AXI 信号集合（对应 tvip_axi_if.sv）.

cocotb 无法直接访问 SystemVerilog interface，因此把逻辑 AXI 信号名映射到
DUT 层次上的 cocotb 信号句柄。用法::

    bus = AxiBus.from_entity(dut, prefix="m_axi_")   # m_axi_awvalid, ...

对于没有的信号（如 AXI4-Lite DUT 没有 awid），返回 None，驱动/监视器会跳过。
"""

ADDRESS_SIDEBANDS = {
    "lock": "lock",
    "domain": "domain",
    "snoop": "snoop",
    "bar": "bar",
    "addr_user": "user",
    "addr_trace": "trace",
}

AXI_SIGNALS = (
    # write address channel
    "awvalid", "awready", "awid", "awaddr", "awlen", "awsize",
    "awburst", "awcache", "awprot", "awqos",
    # write data channel
    "wvalid", "wready", "wdata", "wstrb", "wlast",
    # write response channel
    "bvalid", "bready", "bid", "bresp",
    # read address channel
    "arvalid", "arready", "arid", "araddr", "arlen", "arsize",
    "arburst", "arcache", "arprot", "arqos",
    # read data channel
    "rvalid", "rready", "rid", "rdata", "rresp", "rlast",
    *(channel + suffix for channel in ("aw", "ar") for suffix in ADDRESS_SIDEBANDS.values()),
    "wuser", "wtrace", "buser", "btrace", "ruser", "rtrace",
)


def read_int(handle) -> int:
    """读取 cocotb 信号句柄的值并转成 int（X/Z 当作 0）."""
    if handle is None:
        return 0
    value = handle.value
    if isinstance(value, int):
        return value
    try:
        return int(value.to_unsigned())  # LogicArray
    except (ValueError, AttributeError, TypeError):
        pass
    try:
        return int(value)  # Logic 标量（'0'/'1'）
    except (ValueError, TypeError):
        return 0  # X/Z


def read_bool(handle) -> bool:
    """读取 1bit 信号."""
    if handle is None:
        return False
    value = handle.value
    if isinstance(value, int):
        return value == 1
    return value == 1  # Logic 与 int 可直接比较，X/Z 不等于 1


def write_val(handle, value: int) -> None:
    """向信号写 int 值（自动按信号位宽截断）."""
    if handle is None:
        return
    width = len(handle)
    if width and value >= (1 << width):
        value &= (1 << width) - 1
    handle.value = value


class AxiBus:
    """一个 AXI 总线实例的信号集合."""

    def __init__(self, aclk, areset_n, signals=None, name="axi"):
        self.name = name
        self.aclk = aclk
        self.areset_n = areset_n
        self._signals = dict(signals or {})

    @classmethod
    def from_entity(
        cls,
        entity,
        prefix: str = "",
        *,
        clock_name: str = "aclk",
        reset_name: str = "areset_n",
        name: str = "axi",
    ) -> "AxiBus":
        """从 cocotb 层次对象（通常是 dut）收集 AXI 信号.

        :param entity: cocotb 层次句柄
        :param prefix: 信号前缀，例如 ``m_axi_`` -> ``m_axi_awvalid``
        """
        aclk = getattr(entity, clock_name, None)
        areset_n = getattr(entity, reset_name, None)
        if aclk is None:
            raise ValueError(f"{clock_name} not found on {entity._name}")
        signals = {}
        for logical in AXI_SIGNALS:
            handle = getattr(entity, f"{prefix}{logical}", None)
            if handle is not None:
                signals[logical] = handle
        bus = cls(aclk, areset_n, signals, name=name)
        bus._entity_name = getattr(entity, "_name", "dut")
        bus._prefix = prefix
        return bus

    def __getattr__(self, name):
        # 只在 __init__ 完成后生效；_signals 里的信号直接访问，没有的返回 None
        if name.startswith("_"):
            raise AttributeError(name)
        signals = self.__dict__.get("_signals", {})
        return signals.get(name)

    def __getitem__(self, name: str):
        return self._signals.get(name)

    def has(self, name: str) -> bool:
        return name in self._signals

    def signal_names(self):
        return tuple(self._signals)

    def read(self, name: str) -> int:
        return read_int(self._signals.get(name))

    def read_bool(self, name: str) -> bool:
        return read_bool(self._signals.get(name))

    def write(self, name: str, value: int) -> None:
        write_val(self._signals.get(name), value)

    def validate_sideband(self, name: str, value: int) -> None:
        """Reject a nonzero sideband that the bound interface cannot carry."""
        if value == 0:
            return
        handle = self[name]
        if handle is None:
            raise ValueError(f"{self.name}: missing sideband {name} for value {value:#x}")
        if not 0 <= value < (1 << len(handle)):
            raise ValueError(f"{self.name}: {name} cannot carry {value:#x}")

    def __repr__(self):
        return (
            f"AxiBus(name={self.name!r}, signals={len(self._signals)}, "
            f"prefix={getattr(self, '_prefix', '')!r})"
        )
