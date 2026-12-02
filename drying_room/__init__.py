"""印务档库离线风干件保护：锁版溯源、挥发核算与柜位排期。

本包只做**数字模型模拟清水挥发**，不接触任何现场药品：

- 只认真正锁入字模版的画布笔迹，隐藏层与改后未锁笔迹一律不计；
- 每张纸的挥发等级由锁版湿印与版主签样材质表合成，可按实图重算；
- 同一换气区的危险墨位挥发等级合算，区上限与单件上限同时生效；
- 隔断整纸盘（独立风道）与开放架错峰二选一，预约不能替代实测干燥凭据。
"""

from .errors import (
    DryingError,
    EvidenceIncomplete,
    PlateNotLocked,
    SafetySpacingViolation,
    UnconnectedDuct,
    VolatilityAboveItemCap,
)
from .office import DryingOffice
from .provenance import (
    LockedPlate,
    Mark,
    MaterialTable,
    SheetEvaluation,
    WetImpression,
    evaluate_sheet,
)

__all__ = [
    "DryingOffice",
    "LockedPlate",
    "Mark",
    "MaterialTable",
    "WetImpression",
    "SheetEvaluation",
    "evaluate_sheet",
    "DryingError",
    "PlateNotLocked",
    "SafetySpacingViolation",
    "VolatilityAboveItemCap",
    "UnconnectedDuct",
    "EvidenceIncomplete",
]

__version__ = "1.0.0"
