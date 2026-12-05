"""提成单合同封顶、主协分配与取整尾差处理核心纯函数（S6-COMM-006）。"""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal, ROUND_HALF_UP

from .config import CommissionFinalizeConfig
from .models import (
    FinalizeResult,
    FinalizeSteps,
    Participant,
    ParticipantAllocation,
    ParticipantRole,
    ParticipantStep,
    SplitRule,
    ensure_strict_int,
)

_CENT_QUANTUM = Decimal("1")


def _validate_participants(
    participants: Sequence[Participant],
    max_assistants: int,
) -> tuple[Participant, tuple[Participant, ...], tuple[Participant, ...]]:
    """校验参与人：恰好 1 名主签人、0–max_assistants 名协助人、业务员 ID 不重复。"""
    if not isinstance(participants, Sequence) or isinstance(participants, (str, bytes)):
        raise TypeError("participants 必须为 Participant 序列")
    if len(participants) == 0:
        raise ValueError("participants 不能为空，必须包含 1 名主签人")

    ordered: list[Participant] = []
    seen_ids: set[str] = set()
    owners: list[Participant] = []
    assistants: list[Participant] = []

    for item in participants:
        if not isinstance(item, Participant):
            raise TypeError(f"participants 元素必须为 Participant，收到 {type(item).__name__}")
        if item.salesperson_id in seen_ids:
            raise ValueError(f"participants 中存在重复业务员 ID: {item.salesperson_id}")
        seen_ids.add(item.salesperson_id)
        ordered.append(item)
        if item.role is ParticipantRole.OWNER:
            owners.append(item)
        else:
            assistants.append(item)

    if len(owners) != 1:
        raise ValueError(f"participants 必须恰好包含 1 名主签人，当前主签人数: {len(owners)}")
    if len(assistants) > max_assistants:
        raise ValueError(
            f"协助人数量不能超过 {max_assistants} 名，当前协助人数: {len(assistants)}"
        )

    return owners[0], tuple(assistants), tuple(ordered)


def _compute_effective_bp_map(
    owner: Participant,
    assistants: tuple[Participant, ...],
    split: SplitRule,
    bp_total: int,
) -> tuple[dict[str, int], int]:
    """计算每位参与人的生效基点，并返回协助人平分时的余数基点。"""
    if split.owner_bp + split.assist_bp != bp_total:
        raise ValueError(
            f"split.owner_bp + split.assist_bp 必须等于 {bp_total}，"
            f"当前为 {split.owner_bp} + {split.assist_bp} = {split.owner_bp + split.assist_bp}"
        )

    if len(assistants) == 0:
        # 规则②：没有协助人时，主签人获得 100%（bp_total）
        return {owner.salesperson_id: bp_total}, 0

    bp_map: dict[str, int] = {owner.salesperson_id: split.owner_bp}
    base_share, bp_remainder = divmod(split.assist_bp, len(assistants))
    for index, assistant in enumerate(assistants):
        # 规则②：多名协助人平分 assist_bp，不能整除的基点归第一位协助人
        extra = bp_remainder if index == 0 else 0
        bp_map[assistant.salesperson_id] = base_share + extra

    return bp_map, bp_remainder


def finalize(
    gross_cents: int,
    contract_accrued_cents: int,
    contract_cap_cents: int | None,
    split: SplitRule,
    participants: Sequence[Participant],
    *,
    config: CommissionFinalizeConfig | None = None,
) -> FinalizeResult:
    """执行提成单合同封顶、主协比例分配、ROUND_HALF_UP 取整与尾差归主签处理。

    本函数为无副作用纯函数，金额全程采用整数「分」与 Decimal 运算，杜绝浮点误差。

    参数：
        gross_cents: 前置计算引擎得出的本笔毛提成（分）；负数表示退款/扣回场景。
        contract_accrued_cents: 该合同此前累计已计提金额（分）。
        contract_cap_cents: 单合同封顶金额（分），为 None 表示不设封顶。
        split: 主签/协助分配基点规则（SplitRule）。
        participants: 参与分配的业务员序列（1 名主签人与 0–2 名协助人）。
        config: 可选配置对象；默认从环境变量读取。

    返回：
        FinalizeResult，包含每位业务员的 amount_cents（allocations）与完整审计轨迹（steps）。
    """
    cfg = config if config is not None else CommissionFinalizeConfig.from_env()
    bp_total = cfg.basis_points_total
    bp_total_dec = Decimal(bp_total)

    ensure_strict_int(gross_cents, "gross_cents")
    ensure_strict_int(contract_accrued_cents, "contract_accrued_cents")
    if contract_cap_cents is not None:
        ensure_strict_int(contract_cap_cents, "contract_cap_cents")
        if contract_cap_cents < 0:
            raise ValueError(f"contract_cap_cents 不能为负数: {contract_cap_cents}")

    if not isinstance(split, SplitRule):
        raise TypeError(f"split 必须为 SplitRule，收到 {type(split).__name__}")

    owner, assistants, ordered_participants = _validate_participants(
        participants, max_assistants=cfg.max_assistants
    )
    effective_bp_map, assistant_bp_remainder = _compute_effective_bp_map(
        owner=owner,
        assistants=assistants,
        split=split,
        bp_total=bp_total,
    )

    # 规则① & 规则④：单合同封顶（仅对非负毛提成生效；负数扣回不触发正向封顶）
    is_clawback = gross_cents < 0
    if contract_cap_cents is not None and not is_clawback:
        cap_applied = True
        remaining_cap_cents = max(0, contract_cap_cents - contract_accrued_cents)
        eligible_cents = min(gross_cents, remaining_cap_cents)
        cap_reduced_cents = gross_cents - eligible_cents
    else:
        cap_applied = False
        remaining_cap_cents = None
        eligible_cents = gross_cents
        cap_reduced_cents = 0

    # 规则③ & 规则④：按每人比例使用 Decimal ROUND_HALF_UP 取整到分
    eligible_dec = Decimal(eligible_cents)
    preliminary: list[tuple[Participant, int, Decimal, Decimal, int]] = []
    for participant in ordered_participants:
        eff_bp = effective_bp_map[participant.salesperson_id]
        share_ratio = Decimal(eff_bp) / bp_total_dec
        exact_cents = eligible_dec * share_ratio
        rounded_cents = int(exact_cents.quantize(_CENT_QUANTUM, rounding=ROUND_HALF_UP))
        preliminary.append((participant, eff_bp, share_ratio, exact_cents, rounded_cents))

    sum_rounded_cents = sum(item[4] for item in preliminary)
    remainder_cents = eligible_cents - sum_rounded_cents

    # 尾差全部计入主签人，保证 sum(amount_cents) == eligible_cents 严格守恒
    allocations: list[ParticipantAllocation] = []
    participant_steps: list[ParticipantStep] = []
    for participant, eff_bp, share_ratio, exact_cents, rounded_cents in preliminary:
        adjustment = remainder_cents if participant.role is ParticipantRole.OWNER else 0
        final_amount = rounded_cents + adjustment
        allocations.append(
            ParticipantAllocation(
                salesperson_id=participant.salesperson_id,
                role=participant.role,
                effective_bp=eff_bp,
                amount_cents=final_amount,
            )
        )
        participant_steps.append(
            ParticipantStep(
                salesperson_id=participant.salesperson_id,
                role=participant.role,
                effective_bp=eff_bp,
                share_ratio=share_ratio,
                exact_cents=exact_cents,
                rounded_cents=rounded_cents,
                remainder_adjustment_cents=adjustment,
                final_amount_cents=final_amount,
            )
        )

    final_total_cents = sum(item.amount_cents for item in allocations)
    assert final_total_cents == eligible_cents, "分配守恒校验失败"

    steps = FinalizeSteps(
        gross_cents=gross_cents,
        contract_accrued_cents=contract_accrued_cents,
        contract_cap_cents=contract_cap_cents,
        is_clawback=is_clawback,
        cap_applied=cap_applied,
        remaining_cap_cents=remaining_cap_cents,
        eligible_cents=eligible_cents,
        cap_reduced_cents=cap_reduced_cents,
        basis_points_total=bp_total,
        original_owner_bp=split.owner_bp,
        original_assist_bp=split.assist_bp,
        assistant_count=len(assistants),
        assistant_bp_remainder=assistant_bp_remainder,
        rounding_mode="ROUND_HALF_UP",
        participant_steps=tuple(participant_steps),
        sum_rounded_cents=sum_rounded_cents,
        remainder_cents=remainder_cents,
        remainder_recipient_id=owner.salesperson_id,
        remainder_recipient_role=ParticipantRole.OWNER,
        final_total_cents=final_total_cents,
    )
    return FinalizeResult(allocations=tuple(allocations), steps=steps)
