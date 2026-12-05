"""提成单合同封顶、主协分配与取整尾差处理单元测试（S6-COMM-006）。"""

from __future__ import annotations

import json
import random
from decimal import Decimal

import pytest

from commission import (
    CommissionFinalizeConfig,
    Participant,
    ParticipantRole,
    SplitRule,
    finalize,
)


def _three_members() -> list[Participant]:
    return [
        Participant("sales_owner_01", ParticipantRole.OWNER),
        Participant("sales_assist_01", ParticipantRole.ASSIST),
        Participant("sales_assist_02", ParticipantRole.ASSIST),
    ]


# ------------------------------------------------------------------ 验收标准逐条
def test_acceptance_1_1003_split_remainder_to_owner() -> None:
    """验收标准 1：可计提 1003 分、主签 7000 bp、两名协助平分 3000 bp 时，三人金额为 703、150、150。"""
    result = finalize(
        gross_cents=1003,
        contract_accrued_cents=0,
        contract_cap_cents=None,
        split=SplitRule(owner_bp=7000, assist_bp=3000),
        participants=_three_members(),
    )

    assert [a.amount_cents for a in result.allocations] == [703, 150, 150]
    assert [a.effective_bp for a in result.allocations] == [7000, 1500, 1500]
    assert result.eligible_cents == 1003
    assert result.cap_reduced_cents == 0
    assert result.total_amount_cents == 1003

    steps = result.steps
    assert steps.gross_cents == 1003
    assert steps.eligible_cents == 1003
    assert steps.cap_applied is False
    assert steps.sum_rounded_cents == 1002
    assert steps.remainder_cents == 1
    assert steps.remainder_recipient_id == "sales_owner_01"
    assert steps.remainder_recipient_role is ParticipantRole.OWNER

    owner_step, a1_step, a2_step = steps.participant_steps
    assert owner_step.exact_cents == Decimal("702.1")
    assert owner_step.rounded_cents == 702
    assert owner_step.remainder_adjustment_cents == 1
    assert owner_step.final_amount_cents == 703
    assert a1_step.exact_cents == Decimal("150.45")
    assert a1_step.rounded_cents == 150
    assert a1_step.remainder_adjustment_cents == 0
    assert a2_step.exact_cents == Decimal("150.45")
    assert a2_step.rounded_cents == 150


def test_acceptance_2_cap_reached_zero_and_reduced_equals_gross() -> None:
    """验收标准 2：合同已计提达到封顶后再回款，本笔金额为 0 且 cap_reduced_cents 等于 gross。"""
    result = finalize(
        gross_cents=12000,
        contract_accrued_cents=50000,
        contract_cap_cents=50000,
        split=SplitRule(owner_bp=7000, assist_bp=3000),
        participants=_three_members(),
    )

    assert [a.amount_cents for a in result.allocations] == [0, 0, 0]
    assert result.eligible_cents == 0
    assert result.cap_reduced_cents == 12000
    assert result.steps.cap_applied is True
    assert result.steps.remaining_cap_cents == 0
    assert result.steps.final_total_cents == 0


@pytest.mark.parametrize(
    ("gross", "split", "expected_amounts"),
    [
        (-1003, SplitRule(7000, 3000), [-703, -150, -150]),
        (-1, SplitRule(7000, 3000), [-1, 0, 0]),
        (-1, SplitRule(4000, 6000), [-1, 0, 0]),
        (-333, SplitRule(6000, 4000), [-199, -67, -67]),
        (-10, SplitRule(5000, 5000), [-4, -3, -3]),
        (-10000, SplitRule(7000, 3000), [-7000, -1500, -1500]),
    ],
)
def test_acceptance_3_negative_clawback_strict_conservation(
    gross: int,
    split: SplitRule,
    expected_amounts: list[int],
) -> None:
    """验收标准 3：负数扣回金额分配后合计与输入严格相等，尾差同样归主签人。"""
    result = finalize(
        gross_cents=gross,
        contract_accrued_cents=50000,
        contract_cap_cents=50000,
        split=split,
        participants=_three_members(),
    )

    amounts = [a.amount_cents for a in result.allocations]
    assert amounts == expected_amounts
    assert sum(amounts) == gross
    assert result.steps.is_clawback is True
    assert result.steps.cap_applied is False
    assert result.cap_reduced_cents == 0
    assert result.steps.remainder_recipient_id == "sales_owner_01"
    assert result.steps.final_total_cents == gross


# ------------------------------------------------------------------ 封顶边界
def test_cap_partial_reduction() -> None:
    """部分触顶：剩余封顶 3000 分，毛提成 8000 分，削减 5000 分，按 3000 分分配。"""
    result = finalize(
        gross_cents=8000,
        contract_accrued_cents=47000,
        contract_cap_cents=50000,
        split=SplitRule(7000, 3000),
        participants=_three_members(),
    )
    assert result.eligible_cents == 3000
    assert result.cap_reduced_cents == 5000
    assert [a.amount_cents for a in result.allocations] == [2100, 450, 450]
    assert result.steps.remaining_cap_cents == 3000


def test_cap_exceeded_accrued_greater_than_cap() -> None:
    """已计提超过封顶时，剩余封顶按 0 处理，不得出现负可计提额。"""
    result = finalize(
        gross_cents=9500,
        contract_accrued_cents=55000,
        contract_cap_cents=50000,
        split=SplitRule(8000, 2000),
        participants=_three_members(),
    )
    assert result.eligible_cents == 0
    assert result.cap_reduced_cents == 9500
    assert [a.amount_cents for a in result.allocations] == [0, 0, 0]


def test_cap_zero_cuts_entire_positive_gross() -> None:
    """单合同封顶为 0 分时，正向毛提成全额削减。"""
    result = finalize(
        gross_cents=500,
        contract_accrued_cents=0,
        contract_cap_cents=0,
        split=SplitRule(10000, 0),
        participants=[Participant("sales_owner_01", "owner")],
    )
    assert result.eligible_cents == 0
    assert result.cap_reduced_cents == 500
    assert result.allocations[0].amount_cents == 0


def test_cap_not_reached_no_reduction() -> None:
    """未触顶时全额计提且 cap_reduced_cents 为 0。"""
    result = finalize(
        gross_cents=4000,
        contract_accrued_cents=10000,
        contract_cap_cents=50000,
        split=SplitRule(7000, 3000),
        participants=_three_members(),
    )
    assert result.eligible_cents == 4000
    assert result.cap_reduced_cents == 0
    assert result.steps.remaining_cap_cents == 40000


def test_zero_gross_cents() -> None:
    """毛提成为 0 分时全员分得 0，不触发削减。"""
    result = finalize(
        gross_cents=0,
        contract_accrued_cents=1000,
        contract_cap_cents=5000,
        split=SplitRule(7000, 3000),
        participants=_three_members(),
    )
    assert [a.amount_cents for a in result.allocations] == [0, 0, 0]
    assert result.cap_reduced_cents == 0
    assert result.steps.remainder_cents == 0


# ------------------------------------------------------------------ 主协分配边界
def test_split_no_assistant_owner_gets_100_percent() -> None:
    """没有协助人时，即使 split.assist_bp > 0，主签人仍获得 100%（10000 bp）。"""
    result = finalize(
        gross_cents=1003,
        contract_accrued_cents=0,
        contract_cap_cents=None,
        split=SplitRule(owner_bp=7000, assist_bp=3000),
        participants=[Participant("sales_owner_01", "owner")],
    )
    assert len(result.allocations) == 1
    assert result.allocations[0].effective_bp == 10000
    assert result.allocations[0].amount_cents == 1003
    assert result.steps.assistant_count == 0
    assert result.steps.original_owner_bp == 7000
    assert result.steps.original_assist_bp == 3000


def test_split_single_assistant() -> None:
    """仅 1 名协助人时，协助人独享全部 assist_bp。"""
    result = finalize(
        gross_cents=1001,
        contract_accrued_cents=0,
        contract_cap_cents=None,
        split=SplitRule(owner_bp=7000, assist_bp=3000),
        participants=[
            Participant("sales_owner_01", "owner"),
            Participant("sales_assist_01", "assist"),
        ],
    )
    assert [a.effective_bp for a in result.allocations] == [7000, 3000]
    # 700.7 -> 701, 300.3 -> 300, sum=1001, remainder=0
    assert [a.amount_cents for a in result.allocations] == [701, 300]
    assert result.steps.assistant_bp_remainder == 0


def test_split_two_assistants_odd_bp_remainder_to_first_assistant() -> None:
    """两名协助人平分奇数 assist_bp（3001 bp）时，余数 1 bp 归第一位协助人（1501 / 1500）。"""
    result = finalize(
        gross_cents=10000,
        contract_accrued_cents=0,
        contract_cap_cents=None,
        split=SplitRule(owner_bp=6999, assist_bp=3001),
        participants=_three_members(),
    )
    assert [a.effective_bp for a in result.allocations] == [6999, 1501, 1500]
    assert [a.amount_cents for a in result.allocations] == [6999, 1501, 1500]
    assert result.steps.assistant_bp_remainder == 1


def test_split_participants_order_preserved_even_if_owner_not_first() -> None:
    """主签人不在列表首位时，尾差仍准确归主签人，首位协助人仍获得基点余数。"""
    participants = [
        Participant("sales_assist_first", "assist"),
        Participant("sales_owner_mid", "owner"),
        Participant("sales_assist_second", "assist"),
    ]
    result = finalize(
        gross_cents=1003,
        contract_accrued_cents=0,
        contract_cap_cents=None,
        split=SplitRule(owner_bp=6999, assist_bp=3001),
        participants=participants,
    )
    assert [a.salesperson_id for a in result.allocations] == [
        "sales_assist_first",
        "sales_owner_mid",
        "sales_assist_second",
    ]
    assert [a.effective_bp for a in result.allocations] == [1501, 6999, 1500]
    assert result.total_amount_cents == 1003
    assert result.steps.remainder_recipient_id == "sales_owner_mid"


# ------------------------------------------------------------------ 取整与尾差边界
def test_rounding_negative_remainder_when_round_half_up_overshoots() -> None:
    """当各人 ROUND_HALF_UP 向上进位导致合计超出可计提额时，负尾差同样扣减主签人。"""
    # eligible=10, 5000/2500/2500 -> exact 5.0, 2.5->3, 2.5->3; sum=11; remainder=-1 -> owner 4
    result = finalize(
        gross_cents=10,
        contract_accrued_cents=0,
        contract_cap_cents=None,
        split=SplitRule(owner_bp=5000, assist_bp=5000),
        participants=_three_members(),
    )
    assert [a.amount_cents for a in result.allocations] == [4, 3, 3]
    assert result.steps.sum_rounded_cents == 11
    assert result.steps.remainder_cents == -1
    assert result.total_amount_cents == 10


def test_rounding_one_cent_split_among_three() -> None:
    """极小金额 1 分分给 3 人，尾差兜底至主签人，严格守恒。"""
    result = finalize(
        gross_cents=1,
        contract_accrued_cents=0,
        contract_cap_cents=None,
        split=SplitRule(owner_bp=4000, assist_bp=6000),
        participants=_three_members(),
    )
    # exact: 0.4 -> 0, 0.3 -> 0, 0.3 -> 0; remainder +1 -> owner 1
    assert [a.amount_cents for a in result.allocations] == [1, 0, 0]
    assert result.steps.remainder_cents == 1


def test_large_amount_no_floating_point_drift() -> None:
    """超大金额（接近百亿分）使用 Decimal 计算无浮点精度漂移。"""
    gross = 9_999_999_997
    result = finalize(
        gross_cents=gross,
        contract_accrued_cents=0,
        contract_cap_cents=None,
        split=SplitRule(owner_bp=6667, assist_bp=3333),
        participants=_three_members(),
    )
    assert sum(a.amount_cents for a in result.allocations) == gross
    assert result.amount_by_salesperson["sales_owner_01"] == result.allocations[0].amount_cents


def test_randomized_500_cases_strict_conservation_and_idempotency() -> None:
    """500 组确定性随机组合（覆盖正/负/0 金额、0–2 协助人、任意合法基点与封顶）全部守恒且幂等。"""
    rng = random.Random(20261205)
    for idx in range(500):
        gross = rng.randint(-500_000, 500_000)
        accrued = rng.randint(0, 300_000)
        cap = None if idx % 4 == 0 else rng.randint(0, 400_000)
        owner_bp = rng.randint(0, 10000)
        assist_bp = 10000 - owner_bp
        assist_cnt = rng.choice([0, 1, 2])
        participants = [Participant("owner_rand", "owner")] + [
            Participant(f"assist_rand_{i}", "assist") for i in range(assist_cnt)
        ]

        res1 = finalize(gross, accrued, cap, SplitRule(owner_bp, assist_bp), participants)
        res2 = finalize(gross, accrued, cap, SplitRule(owner_bp, assist_bp), participants)
        assert res1 == res2

        assert sum(a.amount_cents for a in res1.allocations) == res1.eligible_cents
        assert sum(a.effective_bp for a in res1.allocations) == 10000
        if gross < 0:
            assert res1.eligible_cents == gross
            assert res1.cap_reduced_cents == 0
        elif cap is not None:
            expected_eligible = max(0, min(gross, cap - accrued))
            assert res1.eligible_cents == expected_eligible
            assert res1.cap_reduced_cents == gross - expected_eligible


# ------------------------------------------------------------------ 序列化与配置
def test_steps_to_dict_json_serializable() -> None:
    """FinalizeResult.to_dict() 可直接 JSON 序列化供上游入库审计。"""
    result = finalize(
        gross_cents=1003,
        contract_accrued_cents=100,
        contract_cap_cents=5000,
        split=SplitRule(7000, 3000),
        participants=_three_members(),
    )
    payload = result.to_dict()
    encoded = json.dumps(payload, ensure_ascii=False)
    decoded = json.loads(encoded)
    assert decoded["steps"]["eligible_cents"] == 1003
    assert decoded["steps"]["remainder_recipient_id"] == "sales_owner_01"
    assert len(decoded["allocations"]) == 3


def test_config_reads_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """配置从环境变量读取，非法配置抛出 ValueError。"""
    monkeypatch.setenv("COMMISSION_BASIS_POINTS_TOTAL", "10000")
    monkeypatch.setenv("COMMISSION_MAX_ASSISTANTS", "2")
    cfg = CommissionFinalizeConfig.from_env()
    assert cfg.basis_points_total == 10000
    assert cfg.max_assistants == 2

    monkeypatch.setenv("COMMISSION_MAX_ASSISTANTS", "0")
    with pytest.raises(ValueError, match="必须大于 0"):
        CommissionFinalizeConfig.from_env()


# ------------------------------------------------------------------ 非法输入边界
def test_invalid_types_rejected() -> None:
    with pytest.raises(TypeError):
        finalize(100.5, 0, None, SplitRule(7000, 3000), _three_members())  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        finalize(True, 0, None, SplitRule(7000, 3000), _three_members())
    with pytest.raises(TypeError):
        finalize(1000, 0, "5000", SplitRule(7000, 3000), _three_members())  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        SplitRule(owner_bp=True, assist_bp=9999)
    with pytest.raises(TypeError):
        finalize(1000, 0, None, {"owner_bp": 7000, "assist_bp": 3000}, _three_members())  # type: ignore[arg-type]


def test_invalid_business_values_rejected() -> None:
    with pytest.raises(ValueError, match="contract_cap_cents"):
        finalize(1000, 0, -1, SplitRule(7000, 3000), _three_members())
    with pytest.raises(ValueError, match="必须等于 10000"):
        finalize(1000, 0, None, SplitRule(7000, 2000), _three_members())
    with pytest.raises(ValueError, match="不能为负数"):
        SplitRule(owner_bp=-100, assist_bp=10100)
    with pytest.raises(ValueError, match="不能为空"):
        finalize(1000, 0, None, SplitRule(7000, 3000), [])
    with pytest.raises(ValueError, match="恰好包含 1 名主签人"):
        finalize(1000, 0, None, SplitRule(7000, 3000), [Participant("a1", "assist")])
    with pytest.raises(ValueError, match="恰好包含 1 名主签人"):
        finalize(
            1000,
            0,
            None,
            SplitRule(7000, 3000),
            [Participant("o1", "owner"), Participant("o2", "owner")],
        )
    with pytest.raises(ValueError, match="协助人数量不能超过 2"):
        finalize(
            1000,
            0,
            None,
            SplitRule(7000, 3000),
            [
                Participant("o1", "owner"),
                Participant("a1", "assist"),
                Participant("a2", "assist"),
                Participant("a3", "assist"),
            ],
        )
    with pytest.raises(ValueError, match="重复业务员"):
        finalize(
            1000,
            0,
            None,
            SplitRule(7000, 3000),
            [Participant("dup_01", "owner"), Participant("dup_01", "assist")],
        )
    with pytest.raises(ValueError, match="仅支持"):
        Participant("x1", "manager")
