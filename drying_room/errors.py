"""风干保护流程中可预期的错误。

准入失败的业务结论由 Ruling 携带（不抛异常）；只有输入本身违反锁版/凭据
约束时才抛出这些异常，便于柜务员和专业台定位问题。
"""


class DryingError(Exception):
    """风干域错误基类。"""

    code = "drying_error"


class PlateNotLocked(DryingError):
    """画布上的笔迹没有对应的已锁入字模版修订。"""

    code = "plate_not_locked"

    def __init__(self, sheet_id: str, plate_id: str | None):
        self.sheet_id = sheet_id
        self.plate_id = plate_id
        super().__init__(
            f"纸面 {sheet_id!r} 引用的字模 {plate_id!r} 没有已锁版修订，未锁笔迹不计"
        )


class SafetySpacingViolation(DryingError):
    """两处锁版湿印之间的实测安全间距低于材质表约定。"""

    code = "safety_spacing_violation"

    def __init__(self, sheet_id: str, pair: tuple[str, str], gap: int, required: int):
        self.sheet_id = sheet_id
        self.pair = pair
        self.gap = gap
        self.required = required
        super().__init__(
            f"纸面 {sheet_id!r} 湿印 {pair[0]} 与 {pair[1]} 间距 {gap} 格，"
            f"低于安全间距 {required} 格"
        )


class VolatilityAboveItemCap(DryingError):
    """单件挥发等级超过当前台对任何一件的最大支持。"""

    code = "volatility_above_item_cap"

    def __init__(self, sheet_id: str, level: int, item_cap: int):
        self.sheet_id = sheet_id
        self.level = level
        self.item_cap = item_cap
        super().__init__(
            f"纸面 {sheet_id!r} 单件挥发等级 {level} 超过台位单件上限 {item_cap}"
        )


class UnconnectedDuct(DryingError):
    """分配到的换气区没有接通风道，不能承担挥发。"""

    code = "unconnected_duct"

    def __init__(self, zone_id: str):
        self.zone_id = zone_id
        super().__init__(f"换气区 {zone_id!r} 风道未连通，不能排入湿印")


class EvidenceIncomplete(DryingError):
    """部分干燥凭据缺失，达不到获准干燥量，不能签放展示位。"""

    code = "evidence_incomplete"

    def __init__(self, sheet_id: str, measured: int, required: int):
        self.sheet_id = sheet_id
        self.measured = measured
        self.required = required
        super().__init__(
            f"纸面 {sheet_id!r} 实测干燥量 {measured} 拍，不足获准干燥量 {required} 拍"
        )
