"""环境变量配置模块（所有配置均通过环境变量读取，无硬编码密钥）。"""

from __future__ import annotations

import os
from dataclasses import dataclass

DEFAULT_BASIS_POINTS_TOTAL = 10_000
DEFAULT_MAX_ASSISTANTS = 2


def _read_positive_int_env(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        value = int(raw.strip())
    except ValueError as exc:
        raise ValueError(f"环境变量 {name} 必须为正整数，当前值: {raw!r}") from exc
    if value <= 0:
        raise ValueError(f"环境变量 {name} 必须大于 0，当前值: {value}")
    return value


@dataclass(frozen=True, slots=True)
class CommissionFinalizeConfig:
    """提成收尾分配配置，均支持环境变量覆盖。"""

    basis_points_total: int = DEFAULT_BASIS_POINTS_TOTAL
    max_assistants: int = DEFAULT_MAX_ASSISTANTS

    @classmethod
    def from_env(cls) -> "CommissionFinalizeConfig":
        return cls(
            basis_points_total=_read_positive_int_env(
                "COMMISSION_BASIS_POINTS_TOTAL",
                DEFAULT_BASIS_POINTS_TOTAL,
            ),
            max_assistants=_read_positive_int_env(
                "COMMISSION_MAX_ASSISTANTS",
                DEFAULT_MAX_ASSISTANTS,
            ),
        )
