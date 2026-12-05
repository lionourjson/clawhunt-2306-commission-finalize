"""提成收尾分配不可变数据模型（金额全程整数「分」，比例全程整数基点 bp）。"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import Enum
from typing import Any


def ensure_strict_int(value: Any, field_name: str) -> int:
    """校验字段必须为严格整数（显式拒绝 bool、float、Decimal、str）。"""
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{field_name} 必须为整数（分或基点），收到 {type(value).__name__}: {value!r}")
    return value


class ParticipantRole(str, Enum):
    """参与人角色：主签人或协助人。"""

    OWNER = "owner"
    ASSIST = "assist"


@dataclass(frozen=True, slots=True)
class SplitRule:
    """主协分配基点规则（默认总和为 10000 bp = 100%）。"""

    owner_bp: int
    assist_bp: int

    def __post_init__(self) -> None:
        ensure_strict_int(self.owner_bp, "split.owner_bp")
        ensure_strict_int(self.assist_bp, "split.assist_bp")
        if self.owner_bp < 0 or self.assist_bp < 0:
            raise ValueError(
                f"split.owner_bp 与 split.assist_bp 不能为负数: owner_bp={self.owner_bp}, assist_bp={self.assist_bp}"
            )

    def to_dict(self) -> dict[str, int]:
        return {
            "owner_bp": self.owner_bp,
            "assist_bp": self.assist_bp,
        }


@dataclass(frozen=True, slots=True)
class Participant:
    """提成参与人（1 名主签人与 0–2 名协助人）。"""

    salesperson_id: str
    role: ParticipantRole | str

    def __post_init__(self) -> None:
        if not isinstance(self.salesperson_id, str) or not self.salesperson_id.strip():
            raise ValueError("participants.salesperson_id 必须为非空字符串")
        object.__setattr__(self, "salesperson_id", self.salesperson_id.strip())
        if isinstance(self.role, ParticipantRole):
            normalized = self.role
        elif isinstance(self.role, str):
            try:
                normalized = ParticipantRole(self.role.strip().lower())
            except ValueError as exc:
                raise ValueError(
                    f"participants.role 仅支持 'owner' 或 'assist'，收到: {self.role!r}"
                ) from exc
        else:
            raise TypeError(f"participants.role 类型无效: {type(self.role).__name__}")
        object.__setattr__(self, "role", normalized)


@dataclass(frozen=True, slots=True)
class ParticipantAllocation:
    """单个业务员的最终提成结果。"""

    salesperson_id: str
    role: ParticipantRole
    effective_bp: int
    amount_cents: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "salesperson_id": self.salesperson_id,
            "role": self.role.value,
            "effective_bp": self.effective_bp,
            "amount_cents": self.amount_cents,
        }


@dataclass(frozen=True, slots=True)
class ParticipantStep:
    """单个业务员在分配与取整过程中的可追溯轨迹。"""

    salesperson_id: str
    role: ParticipantRole
    effective_bp: int
    share_ratio: Decimal
    exact_cents: Decimal
    rounded_cents: int
    remainder_adjustment_cents: int
    final_amount_cents: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "salesperson_id": self.salesperson_id,
            "role": self.role.value,
            "effective_bp": self.effective_bp,
            "share_ratio": str(self.share_ratio),
            "exact_cents": str(self.exact_cents),
            "rounded_cents": self.rounded_cents,
            "remainder_adjustment_cents": self.remainder_adjustment_cents,
            "final_amount_cents": self.final_amount_cents,
        }


@dataclass(frozen=True, slots=True)
class FinalizeSteps:
    """封顶、主协分配、取整与尾差归属的完整审计轨迹。"""

    gross_cents: int
    contract_accrued_cents: int
    contract_cap_cents: int | None
    is_clawback: bool
    cap_applied: bool
    remaining_cap_cents: int | None
    eligible_cents: int
    cap_reduced_cents: int
    basis_points_total: int
    original_owner_bp: int
    original_assist_bp: int
    assistant_count: int
    assistant_bp_remainder: int
    rounding_mode: str
    participant_steps: tuple[ParticipantStep, ...]
    sum_rounded_cents: int
    remainder_cents: int
    remainder_recipient_id: str
    remainder_recipient_role: ParticipantRole
    final_total_cents: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "gross_cents": self.gross_cents,
            "contract_accrued_cents": self.contract_accrued_cents,
            "contract_cap_cents": self.contract_cap_cents,
            "is_clawback": self.is_clawback,
            "cap_applied": self.cap_applied,
            "remaining_cap_cents": self.remaining_cap_cents,
            "eligible_cents": self.eligible_cents,
            "cap_reduced_cents": self.cap_reduced_cents,
            "basis_points_total": self.basis_points_total,
            "original_owner_bp": self.original_owner_bp,
            "original_assist_bp": self.original_assist_bp,
            "assistant_count": self.assistant_count,
            "assistant_bp_remainder": self.assistant_bp_remainder,
            "rounding_mode": self.rounding_mode,
            "participant_steps": [step.to_dict() for step in self.participant_steps],
            "sum_rounded_cents": self.sum_rounded_cents,
            "remainder_cents": self.remainder_cents,
            "remainder_recipient_id": self.remainder_recipient_id,
            "remainder_recipient_role": self.remainder_recipient_role.value,
            "final_total_cents": self.final_total_cents,
        }


@dataclass(frozen=True, slots=True)
class FinalizeResult:
    """finalize 纯函数的标准返回值，包含每人分配结果与完整审计轨迹。"""

    allocations: tuple[ParticipantAllocation, ...]
    steps: FinalizeSteps

    @property
    def eligible_cents(self) -> int:
        return self.steps.eligible_cents

    @property
    def cap_reduced_cents(self) -> int:
        return self.steps.cap_reduced_cents

    @property
    def total_amount_cents(self) -> int:
        return self.steps.final_total_cents

    @property
    def amount_by_salesperson(self) -> dict[str, int]:
        return {item.salesperson_id: item.amount_cents for item in self.allocations}

    def to_dict(self) -> dict[str, Any]:
        return {
            "allocations": [item.to_dict() for item in self.allocations],
            "steps": self.steps.to_dict(),
        }
