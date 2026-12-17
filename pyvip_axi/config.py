"""
配置对象（对应 tvip_axi_configuration.svh 和 tvip_delay_configuration）.

Python 没有 constraint solver，随机化的部分通过 :class:`DelayConfig`
的权重抽取和 :mod:`random` 实现。
"""

import random

from .types import AxiOrderingMode, AxiProtocol


class DelayConfig:
    """延迟/间隔的随机配置（对应 tvip_delay_configuration）.

    每次调用 :meth:`next` 按权重抽取一个延迟值：

    * ``no_delay_weight``  -> 0
    * ``min_delay_weight`` -> min_delay
    * ``max_delay_weight`` -> max_delay
    * ``mid_delay_weight`` -> [min_delay, max_delay] 均匀分布
    """

    def __init__(
        self,
        min_delay: int = 0,
        max_delay: int = 0,
        no_delay_weight: int = 1,
        min_delay_weight: int = 0,
        mid_delay_weight: int = 0,
        max_delay_weight: int = 0,
    ):
        self.min_delay = int(min_delay)
        self.max_delay = int(max_delay)
        self.no_delay_weight = int(no_delay_weight)
        self.min_delay_weight = int(min_delay_weight)
        self.mid_delay_weight = int(mid_delay_weight)
        self.max_delay_weight = int(max_delay_weight)

    def next(self, rng: random.Random = None) -> int:
        """抽取一个延迟值."""
        rng = rng or random
        choices = []
        weights = []
        if self.no_delay_weight > 0:
            choices.append(0)
            weights.append(self.no_delay_weight)
        if self.min_delay > 0 and self.min_delay_weight > 0:
            choices.append(self.min_delay)
            weights.append(self.min_delay_weight)
        if (
            self.max_delay > self.min_delay
            and self.mid_delay_weight > 0
        ):
            choices.append(rng.randint(self.min_delay, self.max_delay))
            weights.append(self.mid_delay_weight)
        if (
            self.max_delay > 0
            and self.max_delay_weight > 0
            and self.max_delay > self.min_delay
        ):
            choices.append(self.max_delay)
            weights.append(self.max_delay_weight)
        if not choices:
            return 0
        return rng.choices(choices, weights=weights, k=1)[0]

    def __repr__(self):
        return (
            f"DelayConfig(min={self.min_delay}, max={self.max_delay}, "
            f"no_w={self.no_delay_weight}, min_w={self.min_delay_weight}, "
            f"mid_w={self.mid_delay_weight}, max_w={self.max_delay_weight})"
        )


class AxiConfig:
    """agent 配置（对应 tvip_axi_configuration）."""

    def __init__(self, **overrides):
        # 基本宽度/协议
        self.protocol: AxiProtocol = AxiProtocol.AXI4
        self.id_width: int = 4
        self.address_width: int = 32
        self.data_width: int = 32
        self.max_burst_length: int = 16
        self.qos_range: tuple = (0, 0)

        # 引脚级协议检查。默认报告错误并继续采样，便于负向测试。
        self.protocol_checks_enable: bool = True
        self.protocol_checks_fail: bool = False

        # slave 响应行为
        self.response_ordering: AxiOrderingMode = AxiOrderingMode.OUT_OF_ORDER
        self.outstanding_responses: int = 0  # 0 = 不限制
        self.enable_response_interleaving: bool = False
        self.min_interleave_size: int = 0
        self.max_interleave_size: int = 0

        # 响应码权重（-1 表示未设置，finalize 时按默认处理）
        self.response_weight_okay: int = -1
        self.response_weight_exokay: int = -1
        self.response_weight_slave_error: int = -1
        self.response_weight_decode_error: int = -1

        # 各类延迟
        self.request_start_delay = DelayConfig()
        self.write_data_delay = DelayConfig()
        self.response_start_delay = DelayConfig()
        self.response_delay = DelayConfig()
        self.awready_delay = DelayConfig()
        self.wready_delay = DelayConfig()
        self.bready_delay = DelayConfig()
        self.arready_delay = DelayConfig()
        self.rready_delay = DelayConfig()

        # 各通道 ready 默认电平
        self.default_awready: bool = True
        self.default_wready: bool = True
        self.default_bready: bool = True
        self.default_arready: bool = True
        self.default_rready: bool = True

        for key, value in overrides.items():
            if not hasattr(self, key):
                raise TypeError(f"unknown config field: {key}")
            setattr(self, key, value)
        self.finalize()

    # ------------------------------------------------------------------
    @property
    def strobe_width(self) -> int:
        return self.data_width // 8

    @property
    def byte_width(self) -> int:
        return self.data_width // 8

    def finalize(self):
        """对应 SV 的 post_randomize：填充默认值."""
        if self.protocol == AxiProtocol.AXI4LITE:
            self.id_width = 0
            self.max_burst_length = 1
            self.qos_range = (0, 0)
            self.response_ordering = AxiOrderingMode.IN_ORDER
        defaults = {
            "response_weight_okay": 1,
            "response_weight_exokay": 0,
            "response_weight_slave_error": 0,
            "response_weight_decode_error": 0,
        }
        for key, value in defaults.items():
            if getattr(self, key) < 0:
                setattr(self, key, value)
        if self.qos_range[0] < 0:
            self.qos_range = (0, self.qos_range[1])
        if self.qos_range[1] < 0:
            self.qos_range = (self.qos_range[0], 0)

    # ------------------------------------------------------------------
    @classmethod
    def axi4(
        cls,
        id_width: int = 4,
        address_width: int = 32,
        data_width: int = 32,
        max_burst_length: int = 16,
        **overrides,
    ) -> "AxiConfig":
        return cls(
            protocol=AxiProtocol.AXI4,
            id_width=id_width,
            address_width=address_width,
            data_width=data_width,
            max_burst_length=max_burst_length,
            **overrides,
        )

    @classmethod
    def ace_lite(cls, **overrides) -> "AxiConfig":
        return cls(protocol=AxiProtocol.ACE_LITE, **overrides)

    @classmethod
    def axi4lite(
        cls,
        address_width: int = 32,
        data_width: int = 32,
        **overrides,
    ) -> "AxiConfig":
        return cls(
            protocol=AxiProtocol.AXI4LITE,
            id_width=0,
            address_width=address_width,
            data_width=data_width,
            max_burst_length=1,
            **overrides,
        )

    # ------------------------------------------------------------------
    def summary(self) -> str:
        lines = [
            f"protocol={self.protocol.value}",
            f"id_width={self.id_width}",
            f"address_width={self.address_width}",
            f"data_width={self.data_width}",
            f"max_burst_length={self.max_burst_length}",
            f"response_ordering={self.response_ordering.value}",
            f"outstanding_responses={self.outstanding_responses}",
            f"response_interleaving={self.enable_response_interleaving}",
            "ready defaults: "
            f"aw={int(self.default_awready)} w={int(self.default_wready)} "
            f"b={int(self.default_bready)} ar={int(self.default_arready)} "
            f"r={int(self.default_rready)}",
            "delays: "
            f"req_start={self.request_start_delay} "
            f"wdata={self.write_data_delay} "
            f"resp_start={self.response_start_delay} "
            f"resp={self.response_delay}",
        ]
        return "\n  ".join(lines)

    def __repr__(self):
        return f"AxiConfig({self.summary()})"
