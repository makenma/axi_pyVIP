"""
AXI 类型定义（对应 tvip_axi_types_pkg.sv）.

所有 AXI 信号编码/解码相关的枚举与工具函数都集中在这里。
"""

from enum import Enum, IntEnum


class AxiProtocol(Enum):
    """AXI 协议类型."""

    AXI4 = "AXI4"
    AXI4LITE = "AXI4LITE"
    ACE_LITE = "ACE_LITE"


class AxiDomain(IntEnum):
    NON_SHAREABLE = 0
    INNER_SHAREABLE = 1
    OUTER_SHAREABLE = 2
    SYSTEM = 3


class AxiAccessType(Enum):
    """访问类型."""

    WRITE = "WRITE"
    READ = "READ"


class AxiBurstType(IntEnum):
    """AXI burst 类型（AxLEN 编码）."""

    FIXED = 0b00
    INCREMENTING = 0b01
    WRAPPING = 0b10


class AxiResponse(IntEnum):
    """AXI 响应码."""

    OKAY = 0b00
    EXOKAY = 0b01
    SLAVE_ERROR = 0b10
    DECODE_ERROR = 0b11


class AxiOrderingMode(Enum):
    """slave 响应排序模式."""

    IN_ORDER = "IN_ORDER"
    OUT_OF_ORDER = "OUT_OF_ORDER"


class AxiMemoryType(Enum):
    """内存类型（对应 AxCACHE 的语义化表示）."""

    DEVICE_NON_BUFFERABLE = 0
    DEVICE_BUFFERABLE = 1
    NORMAL_NON_CACHEABLE_NON_BUFFERABLE = 2
    NORMAL_NON_CACHEABLE_BUFFERABLE = 3
    WRITE_THROUGH_NO_ALLOCATE = 4
    WRITE_THROUGH_READ_ALLOCATE = 5
    WRITE_THROUGH_WRITE_ALLOCATE = 6
    WRITE_THROUGH_READ_WRITE_ALLOCATE = 7
    WRITE_BACK_NO_ALLOCATE = 8
    WRITE_BACK_READ_ALLOCATE = 9
    WRITE_BACK_WRITE_ALLOCATE = 10
    WRITE_BACK_READ_WRITE_ALLOCATE = 11


_MEMORY_TYPE_ENCODINGS = {
    AxiMemoryType.DEVICE_NON_BUFFERABLE: (0b0000, 0b0000),
    AxiMemoryType.DEVICE_BUFFERABLE: (0b0001, 0b0001),
    AxiMemoryType.NORMAL_NON_CACHEABLE_NON_BUFFERABLE: (0b0010, 0b0010),
    AxiMemoryType.NORMAL_NON_CACHEABLE_BUFFERABLE: (0b0011, 0b0011),
    AxiMemoryType.WRITE_THROUGH_NO_ALLOCATE: (0b0110, 0b1010),
    AxiMemoryType.WRITE_THROUGH_READ_ALLOCATE: (0b0110, 0b1110),
    AxiMemoryType.WRITE_THROUGH_WRITE_ALLOCATE: (0b1110, 0b1010),
    AxiMemoryType.WRITE_THROUGH_READ_WRITE_ALLOCATE: (0b1110, 0b1110),
    AxiMemoryType.WRITE_BACK_NO_ALLOCATE: (0b0111, 0b1011),
    AxiMemoryType.WRITE_BACK_READ_ALLOCATE: (0b0111, 0b1111),
    AxiMemoryType.WRITE_BACK_WRITE_ALLOCATE: (0b1111, 0b1011),
    AxiMemoryType.WRITE_BACK_READ_WRITE_ALLOCATE: (0b1111, 0b1111),
}

# (write_encoding, read_encoding) -> memory type（一对多时保留最先定义的）
_MEMORY_TYPE_DECODINGS = {}
for _mt, (_w, _r) in _MEMORY_TYPE_ENCODINGS.items():
    _MEMORY_TYPE_DECODINGS.setdefault((_w, _r), _mt)


def encode_memory_type(memory_type: AxiMemoryType, read_access: bool) -> int:
    """把内存类型编码成 4bit AxCACHE 值."""
    encodings = _MEMORY_TYPE_ENCODINGS[memory_type]
    return encodings[1] if read_access else encodings[0]


def decode_memory_type(cache: int, read_access: bool) -> AxiMemoryType:
    """把 4bit AxCACHE 值解码成内存类型."""
    key = (cache & 0xF, bool(read_access))
    if key not in _MEMORY_TYPE_DECODINGS:
        return AxiMemoryType.DEVICE_NON_BUFFERABLE
    return _MEMORY_TYPE_DECODINGS[key]


class AxiProtection:
    """AxPROT: bit0=privileged, bit1=non-secure, bit2=instruction."""

    def __init__(
        self,
        privileged_access: bool = False,
        non_secure_access: bool = False,
        instruction_access: bool = False,
    ):
        self.privileged_access = bool(privileged_access)
        self.non_secure_access = bool(non_secure_access)
        self.instruction_access = bool(instruction_access)

    @classmethod
    def from_value(cls, value: int) -> "AxiProtection":
        return cls(
            privileged_access=bool(value & 0b001),
            non_secure_access=bool(value & 0b010),
            instruction_access=bool(value & 0b100),
        )

    @property
    def value(self) -> int:
        return (
            (int(self.privileged_access) & 1)
            | ((int(self.non_secure_access) & 1) << 1)
            | ((int(self.instruction_access) & 1) << 2)
        )

    def __eq__(self, other):
        if isinstance(other, AxiProtection):
            return self.value == other.value
        if isinstance(other, int):
            return self.value == other
        return NotImplemented

    def __repr__(self):
        return (
            f"AxiProtection(privileged={self.privileged_access}, "
            f"non_secure={self.non_secure_access}, "
            f"instruction={self.instruction_access})"
        )

    def __str__(self):
        return f"{self.value:03b}"


_BURST_SIZE_BYTES = [1, 2, 4, 8, 16, 32, 64, 128]


def pack_burst_size(burst_size: int) -> int:
    """字节数 -> AxSIZE 编码."""
    try:
        return _BURST_SIZE_BYTES.index(burst_size)
    except ValueError:
        raise ValueError(f"illegal burst size: {burst_size}") from None


def unpack_burst_size(packed_burst_size: int) -> int:
    """AxSIZE 编码 -> 字节数."""
    return _BURST_SIZE_BYTES[packed_burst_size & 0b111]


def pack_burst_length(burst_length: int) -> int:
    """beat 数 -> AxLEN 编码."""
    if not 1 <= burst_length <= 256:
        raise ValueError(f"illegal burst length: {burst_length}")
    return burst_length - 1


def unpack_burst_length(packed_burst_length: int) -> int:
    """AxLEN 编码 -> beat 数."""
    return (packed_burst_length & 0xFF) + 1


def beat_address(
    address: int,
    burst_size: int,
    burst_length: int,
    burst_type: AxiBurstType,
    index: int,
) -> int:
    """计算第 index 个 beat 的字节地址（FIXED/INCR/WRAP）."""
    if burst_type == AxiBurstType.FIXED:
        return address
    if burst_type == AxiBurstType.WRAPPING:
        number_of_bytes = burst_size * burst_length
        lower_mask = number_of_bytes - 1
        if number_of_bytes & lower_mask:
            # WRAP burst 要求 total bytes 是 2 的幂，否则按 INCR 处理
            return address + index * burst_size
        wrap_boundary = address & ~lower_mask
        return wrap_boundary + ((address + index * burst_size) & lower_mask)
    return address + index * burst_size
