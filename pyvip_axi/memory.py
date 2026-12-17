"""
字节粒度的后备存储（对应 tvip_axi_memory + slave data monitor 的用途）.

slave agent 用它记录 master 写过的数据，默认 slave 读序列从这里取数。
"""

from .types import AxiBurstType, beat_address


class AxiMemory:
    """以字节为粒度的稀疏存储."""

    def __init__(self, byte_width: int = 4):
        self.byte_width = byte_width
        self._mem = {}

    def clear(self):
        self._mem.clear()

    def __len__(self):
        return len(self._mem)

    # ------------------------------------------------------------------
    def _beat_address(self, burst_size, address, index, burst_type, burst_length):
        if burst_type is None:
            burst_type = AxiBurstType.INCREMENTING
        if burst_length is None:
            burst_length = 1
        return beat_address(address, burst_size, burst_length, burst_type, index)

    def put(
        self,
        data: int,
        strobe: int,
        burst_size: int,
        address: int,
        index: int,
        burst_type=AxiBurstType.INCREMENTING,
        burst_length: int = 1,
    ):
        """写入一拍写数据（只写 strobe 使能的字节）."""
        beat = self._beat_address(
            burst_size, address, index, burst_type, burst_length
        )
        word_base = beat & ~(self.byte_width - 1)
        for lane in range(self.byte_width):
            if (strobe >> lane) & 1:
                self._mem[word_base + lane] = (data >> (8 * lane)) & 0xFF

    def get(
        self,
        burst_size: int,
        address: int,
        index: int,
        burst_type=AxiBurstType.INCREMENTING,
        burst_length: int = 1,
    ) -> int:
        """读出一拍数据（未写过的字节为 0）."""
        beat = self._beat_address(
            burst_size, address, index, burst_type, burst_length
        )
        word_base = beat & ~(self.byte_width - 1)
        value = 0
        for lane in range(self.byte_width):
            value |= self._mem.get(word_base + lane, 0) << (8 * lane)
        return value

    def exists(
        self,
        burst_size: int,
        address: int,
        index: int,
        burst_type=AxiBurstType.INCREMENTING,
        burst_length: int = 1,
    ) -> bool:
        """该拍覆盖的字节是否写过（任一字节存在即视为存在）.

        部分 strobe 的写入后回读：写过的字节返回存储值，
        没写过的字节返回 0，保证回读一致性检查可预测。
        """
        beat = self._beat_address(
            burst_size, address, index, burst_type, burst_length
        )
        return any(
            beat + offset in self._mem for offset in range(burst_size)
        )

    def put_item(self, item):
        """按 item 的 data/strobe 列表写入（slave data monitor 用）."""
        for index in range(len(item.data)):
            self.put(
                item.data[index],
                item.get_strobe(index),
                item.get_burst_size(),
                item.address,
                index,
                item.burst_type,
                item.get_burst_length(),
            )

    def get_item(self, item, index: int) -> int:
        """按 item 参数读出第 index 拍."""
        return self.get(
            item.get_burst_size(),
            item.address,
            index,
            item.burst_type,
            item.get_burst_length(),
        )

    def item_exists(self, item, index: int) -> bool:
        return self.exists(
            item.get_burst_size(),
            item.address,
            index,
            item.burst_type,
            item.get_burst_length(),
        )
