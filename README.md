# 会员空间平台 · 提成单合同封顶、主协分配与取整尾差处理（S6-COMM-006）

本仓库交付提成计算引擎之后的收尾分配纯函数 `finalize(gross_cents, contract_accrued_cents, contract_cap_cents, split, participants)`，完成单合同封顶截断、主签/协助基点分配、`Decimal` `ROUND_HALF_UP` 取整到分、尾差归主签人兜底以及完整审计轨迹 `steps` 输出。

## 验收标准逐条对照表

| 序号 | 验收标准原文 | 实现文件 | 对应测试用例 | 结果 |
| --- | --- | --- | --- | --- |
| 1 | 可计提 1003 分、主签 7000 bp、两名协助平分 3000 bp 时，三人金额为 703、150、150（测试通过） | `commission/finalize.py`、`commission/models.py` | `tests/test_finalize.py::test_acceptance_1_1003_split_remainder_to_owner` | 通过 |
| 2 | 合同已计提达到封顶后再回款，本笔金额为 0 且 cap_reduced_cents 等于 gross（测试通过） | `commission/finalize.py` | `tests/test_finalize.py::test_acceptance_2_cap_reached_zero_and_reduced_equals_gross` | 通过 |
| 3 | 负数扣回金额分配后合计与输入严格相等（测试通过） | `commission/finalize.py` | `tests/test_finalize.py::test_acceptance_3_negative_clawback_strict_conservation`（6 组参数化）及 `test_randomized_500_cases_strict_conservation_and_idempotency` | 通过 |

## 本单范围与交付物

- `commission/models.py`：不可变数据模型（`ParticipantRole`、`SplitRule`、`Participant`、`ParticipantAllocation`、`ParticipantStep`、`FinalizeSteps`、`FinalizeResult`），金额统一整数「分」，比例统一整数基点（bp）。
- `commission/finalize.py`：无副作用纯函数 `finalize(...)`，全程采用 `int` + `Decimal` 计算，无浮点误差。
- `commission/config.py`：从环境变量读取配置（`COMMISSION_BASIS_POINTS_TOTAL` 默认 `10000`，`COMMISSION_MAX_ASSISTANTS` 默认 `2`）。
- `tests/test_finalize.py`：25 项 pytest 单元测试（含 3 条验收标准、封顶/主协/取整/扣回/异常边界与 500 组随机守恒校验）。

## 核心业务规则与公式

1. **单合同封顶（仅对非负回款生效）**
   - `contract_cap_cents is None` 或 `gross_cents < 0`（负数扣回）：不触发正向封顶，`eligible_cents = gross_cents`，`cap_reduced_cents = 0`。
   - `contract_cap_cents is not None` 且 `gross_cents >= 0`：
     - `remaining_cap_cents = max(0, contract_cap_cents - contract_accrued_cents)`
     - `eligible_cents = min(gross_cents, remaining_cap_cents)`
     - `cap_reduced_cents = gross_cents - eligible_cents`
2. **主协分配（1 名主签 + 0–2 名协助）**
   - 要求 `split.owner_bp + split.assist_bp == 10000`（支持环境变量覆盖基点总和）。
   - 无协助人（0 名）：主签人获得 `10000 bp`（100%）。
   - 1 名协助人：主签人得 `owner_bp`，协助人得 `assist_bp`。
   - 2 名协助人：平分 `assist_bp`，`base, rem = divmod(assist_bp, 2)`，余数 `rem`（0 或 1 bp）归第一位协助人。
3. **到分取整与尾差归属**
   - 每人精确额 `exact_cents = Decimal(eligible_cents) * Decimal(effective_bp) / Decimal(10000)`。
   - 每人初算额 `rounded_cents = int(exact_cents.quantize(Decimal("1"), rounding=ROUND_HALF_UP))`。
   - 尾差 `remainder_cents = eligible_cents - sum(rounded_cents)` 全部计入主签人，严格满足 `sum(amount_cents) == eligible_cents`。
4. **负数扣回**
   - 负数金额不触发正向封顶；按相同比例与 `ROUND_HALF_UP`（远离零对称取整）计算，尾差同样计入主签人，保证合计与输入严格相等。

## 计算推导样例

### 样例 1：正尾差（验收标准 1）
- 输入：`gross_cents=1003`，`contract_accrued_cents=0`，`contract_cap_cents=None`，`SplitRule(7000, 3000)`，主签 1 名 + 协助 2 名。
- 生效基点：主签 `7000 bp`、协助 1 `1500 bp`、协助 2 `1500 bp`。
- 精确额：`702.1`、`150.45`、`150.45`；`ROUND_HALF_UP` 取整：`702`、`150`、`150`（和 `1002`）。
- 尾差：`1003 - 1002 = +1` 分归主签 → 最终 `[703, 150, 150]`，合计 `1003`。

### 样例 2：已达封顶再回款（验收标准 2）
- 输入：`gross_cents=12000`，`contract_accrued_cents=50000`，`contract_cap_cents=50000`。
- 计算：`remaining_cap_cents = max(0, 50000 - 50000) = 0`，`eligible_cents = 0`，`cap_reduced_cents = 12000`。
- 结果：全员 `[0, 0, 0]`，`cap_reduced_cents == 12000`。

### 样例 3：奇数基点与负数扣回（验收标准 3）
- 奇数 `assist_bp=3001` 分给 2 名协助人 → `1501 bp`（第一位协助人）、`1500 bp`（第二位协助人）。
- 扣回 `-1003` 分（`7000/1500/1500`）→ 精确 `-702.1 / -150.45 / -150.45` → 取整 `-702 / -150 / -150`（和 `-1002`）→ 尾差 `-1` 归主签 → `[-703, -150, -150]`，合计 `-1003`。

## 上游计算引擎对接点

本模块为无外部依赖纯函数，接在提成规则计算引擎之后、提成台账落库服务之前：

```python
from commission import Participant, SplitRule, finalize

result = finalize(
    gross_cents=1003,
    contract_accrued_cents=0,
    contract_cap_cents=50000,
    split=SplitRule(owner_bp=7000, assist_bp=3000),
    participants=[
        Participant("sales_owner_01", "owner"),
        Participant("sales_assist_01", "assist"),
        Participant("sales_assist_02", "assist"),
    ],
)
payload = result.to_dict()  # 可直接写入提成明细表 JSONB 审计字段
```

- 落库时由上游持久化服务补充统一平台审计字段（`id(UUID)`、`org_id`、`site_id`、`created_at`、`created_by`、`updated_at`、`deleted_at`）。
- 环境变量配置：`COMMISSION_BASIS_POINTS_TOTAL`（默认 `10000`）、`COMMISSION_MAX_ASSISTANTS`（默认 `2`）。

## 运行与测试

```bash
pip install -r requirements.txt
python -m pytest -v --tb=short
```

当前测试套件包含 **25 项用例**，实测全部通过（`25 passed`）。
