"""Directed pin faults through the passive AXI agent, with no VIP response driver."""

import cocotb
import pyuvm
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge
from pyuvm import ConfigDB, uvm_active_passive_enum, uvm_subscriber, uvm_test

from pyvip_axi import AxiBus, AxiConfig, AxiMasterAgent


class ViolationSink(uvm_subscriber):
    def __init__(self, name, parent):
        super().__init__(name, parent)
        self.events = []

    def write(self, event):
        self.events.append(event)


@pyuvm.test(timeout_time=10, timeout_unit="us")
class AxiProtocolFaultTest(uvm_test):
    def build_phase(self):
        ConfigDB().set(self, "port", "is_active", uvm_active_passive_enum.UVM_PASSIVE)
        self.port = AxiMasterAgent(
            "port", self, cfg=AxiConfig.ace_lite(data_width=64),
            bus=AxiBus.from_entity(cocotb.top, "m_axi_"),
        )
        self.sink = ViolationSink("violations", self)

    def connect_phase(self):
        self.port.checker.violation_port.connect(self.sink.analysis_export)

    async def run_phase(self):
        self.raise_objection()
        top = cocotb.top
        top.reg_slice_en.value = 1  # bypass the slice so injected faults reach the monitored port
        top.areset_n.value = 0
        for name in self.port.bus.signal_names():
            source = "s_axi_" if name.startswith(("r", "b")) else "m_axi_"
            if name.endswith("ready"):
                source = "m_axi_" if source == "s_axi_" else "s_axi_"
            getattr(top, source + name).value = int(name.endswith("ready"))
        Clock(top.aclk, 10, unit="ns").start()

        async def cycle(**signals):
            await FallingEdge(top.aclk)
            for name, value in signals.items():
                getattr(top, name).value = value
            await RisingEdge(top.aclk)
            await ReadOnly()

        async def reset():
            await cycle(areset_n=0, m_axi_awvalid=0, m_axi_wvalid=0, m_axi_arvalid=0,
                        s_axi_bvalid=0, s_axi_rvalid=0, m_axi_bready=1, m_axi_rready=1)
            await cycle(areset_n=1)

        def observed(*expected):
            actual = [(event.rule, event.channel) for event in self.sink.events[observed.cursor:]]
            assert actual == list(expected), actual
            observed.cursor = len(self.sink.events)

        observed.cursor = 0
        await reset()
        # Legal W-before-AW, different IDs outstanding and legal error codes.
        await cycle(m_axi_wvalid=1, m_axi_wlast=1)
        await cycle(m_axi_wvalid=0, m_axi_awvalid=1, m_axi_awid=3,
                    m_axi_arvalid=1, m_axi_arid=2, m_axi_arlen=0)
        await cycle(m_axi_awvalid=0, m_axi_arvalid=1, m_axi_arid=4,
                    s_axi_bvalid=1, s_axi_bid=3, s_axi_bresp=2)
        try:
            self.port.checker.assert_clean(require_idle=True)
        except AssertionError as exc:
            assert "AXI incomplete" in str(exc)
        else:
            raise AssertionError("outstanding read did not fail the idle check")
        await cycle(m_axi_arvalid=0, s_axi_bvalid=0, s_axi_rvalid=1,
                    s_axi_rid=4, s_axi_rlast=1, s_axi_rresp=3)
        await cycle(s_axi_rid=2, s_axi_rresp=0)
        await cycle(s_axi_rvalid=0)
        self.port.checker.assert_clean(require_idle=True)
        observed()

        # The second request reuses the ID while the first R beat is stalled.
        await cycle(m_axi_arvalid=1, m_axi_arid=1, m_axi_arlen=1)
        await cycle(m_axi_arlen=0, m_axi_rready=0, s_axi_rvalid=1,
                    s_axi_rid=1, s_axi_rlast=0)
        await cycle(m_axi_arvalid=0, m_axi_rready=1)
        await cycle(s_axi_rlast=1)  # Complete the two-beat request.
        await cycle()  # Complete the single-beat request with the same ID.
        await cycle(s_axi_rvalid=0)
        self.port.checker.assert_clean(require_idle=True)
        observed()

        # An address accepted on the current edge does not justify RVALID.
        # READY is low to show that the dependency is checked before handshake.
        await cycle(m_axi_arvalid=1, m_axi_arid=1, m_axi_rready=0,
                    s_axi_rvalid=1, s_axi_rid=1, s_axi_rlast=1)
        await cycle(m_axi_arvalid=0)
        await cycle(s_axi_rvalid=0)
        observed(("RESPONSE_WITHOUT_REQUEST", "r"), ("VALID_DROPPED", "r"))

        # A response offered too early stays unmatched while it is stalled,
        # even if AR or WLAST handshakes before the response is accepted.
        await reset()
        await cycle(m_axi_awvalid=1, m_axi_awid=3, m_axi_awlen=0)
        await cycle(m_axi_awvalid=0, m_axi_bready=0, m_axi_rready=0,
                    s_axi_bvalid=1, s_axi_bid=3, s_axi_bresp=0,
                    s_axi_rvalid=1, s_axi_rid=1, s_axi_rlast=1, s_axi_rdata=0x100)
        await cycle(m_axi_arvalid=1, m_axi_arid=1, m_axi_arlen=0, m_axi_arsize=0,
                    m_axi_wvalid=1, m_axi_wlast=1)
        await cycle(m_axi_arvalid=0, m_axi_wvalid=0, m_axi_bready=1, m_axi_rready=1)
        await cycle(s_axi_bvalid=0, s_axi_rvalid=0)
        await cycle(s_axi_bvalid=1, s_axi_rvalid=1, s_axi_rdata=1)
        observed(("B_BEFORE_WLAST", "b"), ("RESPONSE_WITHOUT_REQUEST", "r"))
        await cycle()
        observed(("RESPONSE_WITHOUT_REQUEST", "b"), ("RESPONSE_WITHOUT_REQUEST", "r"))

        await reset()
        await cycle(m_axi_arvalid=1, m_axi_arid=1, m_axi_arlen=1)
        await cycle(m_axi_arvalid=0, s_axi_rvalid=1, s_axi_rid=6)
        await cycle(s_axi_rid=1, s_axi_rlast=1)
        await cycle(s_axi_rvalid=0)
        observed(("RESPONSE_WITHOUT_REQUEST", "r"), ("RLAST", "r"))

        await reset()
        await cycle(m_axi_arvalid=1, m_axi_arid=1, m_axi_arlen=0)
        await cycle(m_axi_arvalid=0, s_axi_rvalid=1, s_axi_rid=1, s_axi_rlast=0)
        await cycle(s_axi_rvalid=0)
        observed(("RLAST", "r"))

        await reset()
        await cycle(m_axi_awvalid=1, m_axi_awid=2, m_axi_awlen=1)
        await cycle(m_axi_awvalid=0, m_axi_wvalid=1, m_axi_wlast=0)
        await cycle(m_axi_wlast=1, s_axi_bvalid=1, s_axi_bid=2, s_axi_bresp=0)
        await cycle(m_axi_wvalid=0, s_axi_bvalid=0)
        observed(("B_BEFORE_WLAST", "b"))

        await reset()
        await cycle(s_axi_bvalid=1, s_axi_bid=7)
        await cycle(s_axi_bvalid=0, m_axi_awvalid=1, m_axi_awid=3, m_axi_awlen=1)
        await cycle(m_axi_awvalid=0, m_axi_wvalid=1, m_axi_wlast=1)
        await cycle(m_axi_wvalid=0)
        observed(("RESPONSE_WITHOUT_REQUEST", "b"), ("WLAST", "w"))

        await reset()
        await cycle(m_axi_awvalid=1, m_axi_awid=3, m_axi_awlen=0,
                    m_axi_wvalid=1, m_axi_wlast=1)
        await cycle(m_axi_awvalid=0, m_axi_wvalid=0, m_axi_bready=0,
                    s_axi_bvalid=1, s_axi_bid=3, s_axi_bresp=0)
        await cycle(s_axi_bresp=1, m_axi_bready=1)
        await cycle(s_axi_bvalid=0)
        observed(("PAYLOAD_CHANGED", "b"), ("EXOKAY_WITHOUT_LOCK", "b"))

        await reset()
        await cycle(m_axi_arvalid=1, m_axi_arid=1, m_axi_arlen=0, m_axi_arsize=0)
        await cycle(m_axi_arvalid=0, m_axi_rready=0, s_axi_rvalid=1,
                    s_axi_rid=1, s_axi_rlast=1, s_axi_rdata=0x0100)
        await cycle(s_axi_rdata=0x0200)  # Inactive byte lane.
        await cycle(s_axi_rdata=0x0201, m_axi_rready=1)
        await cycle(s_axi_rvalid=0)
        observed(("PAYLOAD_CHANGED", "r"))

        await reset()
        await cycle(m_axi_awvalid=1, m_axi_awlen=0, m_axi_awsize=0, m_axi_awaddr=0,
                    m_axi_wvalid=1, m_axi_wlast=1, m_axi_wstrb=2)
        await cycle(m_axi_awvalid=0, m_axi_wvalid=0)
        observed(("WSTRB", "w"))

        await reset()
        await cycle(m_axi_arvalid=1, m_axi_arid=1, m_axi_arlen=0)
        await cycle(m_axi_arvalid=0, s_axi_rvalid=1, s_axi_rid=1, s_axi_rlast=1, s_axi_rresp=4)
        await cycle(m_axi_arvalid=1, s_axi_rvalid=0)
        await cycle(m_axi_arvalid=0, s_axi_rvalid=1, s_axi_rresp=5)
        await cycle(s_axi_rvalid=0)
        observed(("RESPONSE_ENCODING", "r"))

        if "verilator" not in cocotb.SIM_NAME.lower():
            await reset()
            await cycle(m_axi_arvalid=1, m_axi_arid=1, m_axi_arlen=0)
            await cycle(m_axi_arvalid=0, s_axi_rvalid=1, s_axi_rid=1, s_axi_rlast=1,
                        s_axi_rresp="00X")
            await cycle(s_axi_rvalid=0)
            observed(("UNKNOWN", "r"))

        assert self.port.checker.violations == self.sink.events
        assert all(event.cycle > 0 and event.time_ns > 0 for event in self.sink.events)
        try:
            self.port.checker.assert_clean()
        except AssertionError as exc:
            assert "AXI violations" in str(exc)
        else:
            raise AssertionError("assert_clean accepted injected protocol violations")
        self.drop_objection()
