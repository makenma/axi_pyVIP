"""Pin-level checks for the five AXI4, AXI4-Lite and ACE-Lite channels."""

from collections import defaultdict, deque
from dataclasses import dataclass

from cocotb.triggers import RisingEdge
from cocotb.utils import get_sim_time
from pyuvm import uvm_analysis_port, uvm_monitor

from .bus import AXI_SIGNALS
from .types import AxiBurstType, AxiProtocol, AxiResponse, beat_address, unpack_burst_size


@dataclass(frozen=True)
class AxiProtocolViolation:
    rule: str
    channel: str
    cycle: int
    time_ns: float
    detail: str

    def __str__(self):
        return f"{self.rule} {self.channel.upper()} cycle={self.cycle} t={self.time_ns}ns: {self.detail}"


@dataclass
class _Request:
    address: int
    length: int
    exclusive: bool
    size: int
    burst: int
    snoop: int
    beats: int = 0
    data_done: bool = False
    dataless: bool = False


# ACE/ACE5-Lite AR maintenance and DVM requests have a single R response
# transfer. ReadOnceCleanInvalid and ReadOnceMakeInvalid carry read data.
_DATALESS_AR = {0x8, 0x9, 0xA, 0xD, 0xE, 0xF}
_CHANNELS = ("aw", "w", "b", "ar", "r")
_ID_SIGNALS = {"awid", "arid", "bid", "rid"}
_LITE_OMIT = _ID_SIGNALS | {
    "awlen", "arlen", "awsize", "arsize",
    "awburst", "arburst", "awlock", "arlock", "wlast", "rlast",
}


def _pin(handle):
    value = handle.value
    if not getattr(value, "is_resolvable", True):
        return str(value)
    return int(value)


def _mask_data(value, lanes):
    """Ignore inactive byte lanes when comparing or checking for X/Z."""
    if isinstance(value, int):
        mask = sum(0xFF << (8 * lane) for lane in range(lanes.bit_length()) if lanes & (1 << lane))
        return value & mask
    bits = "".join(bit if lanes & (1 << (index // 8)) else "0"
                   for index, bit in enumerate(reversed(value)))[::-1]
    return int(bits, 2) if set(bits) <= {"0", "1"} else bits


class AxiProtocolChecker(uvm_monitor):
    """Sample actual transfers independently of the driver and item monitor.

    Violations are logged and published on `violation_port`. The checker
    continues sampling so a test can inspect all violations and pending requests.
    """

    def __init__(self, name, parent, cfg, bus):
        super().__init__(name, parent)
        self.cfg = cfg
        self.bus = bus
        self.violations = []
        self.cycle = 0
        self._lite = cfg.protocol == AxiProtocol.AXI4LITE
        self._ace = cfg.protocol == AxiProtocol.ACE_LITE
        rresp = bus["rresp"]
        self._prefetch = self._ace and rresp is not None and len(rresp) == 3
        self._reset_state()

    def build_phase(self):
        self.violation_port = uvm_analysis_port("violation_port", self)
        self._channels = {}
        omitted = _LITE_OMIT if self._lite else (_ID_SIGNALS if not self.cfg.id_width else set())
        for channel in _CHANNELS:
            valid, ready = self.bus[channel + "valid"], self.bus[channel + "ready"]
            if valid is not None and ready is not None:
                fields = {
                    name: self.bus[name] for name in AXI_SIGNALS
                    if name.startswith(channel) and name not in (channel + "valid", channel + "ready")
                    and self.bus[name] is not None and name not in omitted
                }
                self._channels[channel] = valid, ready, fields

    def _reset_state(self):
        self._stalled = {}
        self._reads = defaultdict(deque)
        self._writes = defaultdict(deque)
        self._write_addresses = deque()
        self._write_beats = deque()

    @property
    def error_count(self):
        return len(self.violations)

    def assert_clean(self, *, require_idle=False):
        """Fail a regression on any violation and optionally check for missing completions."""
        if self.violations:
            raise AssertionError(f"{self.get_full_name()}: {self.error_count} AXI violations; "
                                 f"first: {self.violations[0]}")
        if require_idle and (self._reads or self._writes or self._write_beats or self._stalled):
            reads = {f"{rid:#x}": len(queue) for rid, queue in self._reads.items()}
            writes = {f"{bid:#x}": len(queue) for bid, queue in self._writes.items()}
            raise AssertionError(f"{self.get_full_name()}: AXI incomplete at end of test "
                                 f"AR/R IDs={reads}, AW/B IDs={writes}, "
                                 f"unpaired W beats={len(self._write_beats)}, stalled={list(self._stalled)}")

    def check_phase(self):
        if self.cfg.protocol_checks_fail:
            self.assert_clean()

    def _error(self, rule, channel, detail):
        violation = AxiProtocolViolation(rule, channel, self.cycle, get_sim_time("ns"), detail)
        self.violations.append(violation)
        self.logger.error("%s", violation)
        self.violation_port.write(violation)

    async def run_phase(self):
        while True:
            # Sample at the transfer edge, before the drivers/RTL update outputs.
            await RisingEdge(self.bus.aclk)
            self.cycle += 1
            if self.bus.areset_n is not None and _pin(self.bus.areset_n) != 1:
                self._reset_state()
                continue
            self._sample_cycle()

    def _sample_cycle(self):
        transfers = {}
        for channel, (valid_pin, ready_pin, fields) in self._channels.items():
            valid = _pin(valid_pin)
            previous, match = self._stalled.pop(channel, (None, None))
            if isinstance(valid, str):
                self._error("UNKNOWN", channel, f"{channel.upper()}VALID={valid}")
            if valid != 1:
                if previous is not None:
                    self._error("VALID_DROPPED", channel, "VALID withdrawn before handshake")
                continue

            ready = _pin(ready_pin)
            payload = {name: _pin(handle) for name, handle in fields.items()}
            response_channel = channel in ("b", "r")
            if response_channel and previous is None:
                # Bind the response beat when VALID first presents it. Keep
                # even a failed match until handshake or VALID withdrawal.
                match = self._match_response(channel, payload)
            xid = payload.get(channel + "id", 0)
            request = match[1] if match is not None and match[0] == xid else None
            self._mask_inactive_data(channel, payload, request)
            changed = previous is not None and payload != previous
            if changed:
                differences = [f"{name.upper()} {previous.get(name)} -> {payload.get(name)}"
                               for name in previous.keys() | payload.keys()
                               if previous.get(name) != payload.get(name)]
                self._error("PAYLOAD_CHANGED", channel, ", ".join(sorted(differences)))
            if isinstance(ready, str):
                self._error("UNKNOWN", channel, f"{channel.upper()}READY={ready} with VALID=1")
            if previous is None or changed:
                unknown = [f"{name.upper()}={value}" for name, value in payload.items()
                           if isinstance(value, str)]
                if unknown:
                    self._error("UNKNOWN", channel, ", ".join(unknown))
                if request is not None:
                    self._check_response(channel, payload, xid, request)
            if ready == 1:
                if request is not None:
                    self._retire_response(channel, payload, xid, request)
                elif not response_channel:
                    transfers[channel] = payload
            else:
                self._stalled[channel] = payload, match

        # B/R eligibility uses requests accepted on earlier edges only.
        for channel in ("aw", "ar"):
            if channel in transfers:
                self._accept_address(channel, transfers[channel])
        if "w" in transfers:
            self._write_beats.append((transfers["w"].get("wlast"), transfers["w"].get("wstrb")))
        self._pair_write_beats()

    def _mask_inactive_data(self, channel, payload, request):
        if channel == "w" and "wdata" in payload:
            strobe = payload.get("wstrb")
            if isinstance(strobe, int):
                payload["wdata"] = _mask_data(payload["wdata"], strobe)
        elif channel == "r" and request is not None and "rdata" in payload:
            if request.dataless:
                del payload["rdata"]
            else:
                lanes = self._byte_lanes(request, request.beats)
                if lanes != (1 << self.cfg.byte_width) - 1:
                    payload["rdata"] = _mask_data(payload["rdata"], lanes)

    def _byte_lanes(self, request, index):
        if self._lite:
            return (1 << self.cfg.byte_width) - 1
        size = request.size
        start = request.address
        address = start
        if index and request.burst != AxiBurstType.FIXED:
            aligned = start - start % size
            address = beat_address(aligned, size, request.length, request.burst, index)
        lane = address % self.cfg.byte_width
        return (((1 << (size - address % size)) - 1) << lane) & ((1 << self.cfg.byte_width) - 1)

    def _accept_address(self, channel, payload):
        address = payload.get(channel + "addr", 0)
        xid = payload.get(channel + "id", 0)
        length = payload.get(channel + "len", 0)
        if not all(isinstance(value, int) for value in (address, xid, length)):
            return  # Already reported as an unknown pin.
        length += 1
        snoop = payload.get(channel + "snoop", 0)
        barrier = self._ace and payload.get(channel + "bar") in (1, 3)
        maintenance = self._ace and channel == "ar" and snoop in _DATALESS_AR
        prefetch = self._prefetch and channel == "aw" and snoop == 0xF
        dataless = barrier or maintenance or prefetch
        if not dataless and not self._lite:
            self._check_burst(channel, payload, address, length)
        size_code = payload.get(channel + "size")
        size = unpack_burst_size(size_code) if isinstance(size_code, int) else self.cfg.byte_width
        burst = payload.get(channel + "burst", AxiBurstType.FIXED)
        request = _Request(address, 1 if dataless else length, payload.get(channel + "lock") == 1,
                           size, burst, snoop, dataless=dataless)
        if channel == "ar":
            self._reads[xid].append(request)
        else:
            self._writes[xid].append(request)
            if dataless:
                request.data_done = True
            else:
                self._write_addresses.append((xid, request))

    def _check_burst(self, channel, payload, address, length):
        size_code = payload.get(channel + "size")
        burst = payload.get(channel + "burst")
        if not isinstance(size_code, int) or not isinstance(burst, int):
            return
        size = unpack_burst_size(size_code)
        detail = f"address={address:#x}, beats={length}, bytes/beat={size}"
        if size > self.cfg.byte_width:
            self._error("BURST_SIZE", channel, detail)
        if burst == AxiBurstType.FIXED and length > 16:
            self._error("BURST_LENGTH", channel, f"FIXED burst exceeds 16 beats, {detail}")
        elif burst == AxiBurstType.WRAPPING:
            if length not in (2, 4, 8, 16):
                self._error("BURST_LENGTH", channel, f"invalid WRAP length, {detail}")
            if address % size:
                self._error("WRAP_ALIGNMENT", channel, detail)
        elif burst == AxiBurstType.INCREMENTING:
            last_byte = (address // size + length) * size - 1
            if address >> 12 != last_byte >> 12:
                self._error("BURST_4KB", channel, detail)
        elif burst != AxiBurstType.FIXED:
            self._error("BURST_TYPE", channel, f"reserved AxBURST={burst}, {detail}")

    def _pair_write_beats(self):
        while self._write_addresses and self._write_beats:
            xid, request = self._write_addresses[0]
            last, strobe = self._write_beats.popleft()
            lanes = self._byte_lanes(request, request.beats)
            if isinstance(strobe, int) and strobe & ~lanes:
                self._error("WSTRB", "w", f"ID={xid:#x} AWADDR={request.address:#x}, "
                            f"beat {request.beats + 1}, WSTRB={strobe:#x}, allowed lanes={lanes:#x}")
            request.beats += 1
            expected_last = request.beats == request.length
            if last is None:
                last = expected_last
            if isinstance(last, int) and last != expected_last:
                self._error("WLAST", "w", f"ID={xid:#x} AWADDR={request.address:#x}, "
                            f"beat {request.beats}/{request.length}, WLAST={int(last)}")
            if last == 1:
                request.data_done = True
                self._write_addresses.popleft()

    def _match_response(self, channel, payload):
        xid = payload.get(channel + "id", 0)
        if not isinstance(xid, int):
            return
        queue = (self._writes if channel == "b" else self._reads).get(xid)
        if not queue:
            self._error("RESPONSE_WITHOUT_REQUEST", channel,
                        f"{channel.upper()}ID={xid:#x} has no accepted {'AW' if channel == 'b' else 'AR'}")
            return
        request = queue[0]
        if channel == "b" and not request.data_done:
            self._error("B_BEFORE_WLAST", channel, f"ID={xid:#x}, address={request.address:#x}")
            return
        return xid, request

    def _check_response(self, channel, payload, xid, request):
        context = f"ID={xid:#x}, address={request.address:#x}"
        if channel == "r":
            beat = request.beats + 1
            last = payload.get("rlast")
            if beat > request.length or (isinstance(last, int) and last != (beat == request.length)):
                self._error("RLAST", channel, f"{context}, beat {beat}/{request.length}, RLAST={last}")

        resp = payload.get(channel + "resp")
        if isinstance(resp, int):
            # ACE5-Lite Prefetch_Transaction uses a three-bit RRESP.
            prefetched = (self._prefetch and channel == "r" and resp == 4
                          and request.snoop in (0, 4, 5) and not request.dataless
                          and not request.exclusive)
            if resp > 3 and not prefetched:
                self._error("RESPONSE_ENCODING", channel, f"{context}, RESP={resp:#x}")
            elif resp == AxiResponse.EXOKAY and not request.exclusive:
                self._error("EXOKAY_WITHOUT_LOCK", channel, f"{context}, RESP={resp:#x}")

    def _retire_response(self, channel, payload, xid, request):
        table = self._writes if channel == "b" else self._reads
        if channel == "r":
            request.beats += 1
            if payload.get("rlast", request.beats == request.length) != 1:
                return
        queue = table[xid]
        queue.popleft()
        if not queue:
            del table[xid]
