"""提成单合同封顶、主协分配与取整尾差处理模块公开导出。"""

from .config import CommissionFinalizeConfig
from .finalize import finalize
from .models import (
    FinalizeResult,
    FinalizeSteps,
    Participant,
    ParticipantAllocation,
    ParticipantRole,
    ParticipantStep,
    SplitRule,
)

__all__ = [
    "CommissionFinalizeConfig",
    "FinalizeResult",
    "FinalizeSteps",
    "Participant",
    "ParticipantAllocation",
    "ParticipantRole",
    "ParticipantStep",
    "SplitRule",
    "finalize",
]
