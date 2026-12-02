"""锁版字模、画布读出与材质表合成。

溯源规则（对应题意）：

- 只有 ``locked=True`` 且属于某一已锁入字模修订（``plate_revision``）的
  画布笔迹才会被读出；隐藏层、以及改后未重新锁版的笔迹只登记在
  ``ignored_marks`` 里，**不参与**挥发与间距核算。
- 每张纸的挥发等级 = 锁版湿印按版主签样材质表贡献之和（整数）。
- 已盖安全间距按湿印格位的曼哈顿距离逐对核算，任一低于材质表约定即拒收。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .errors import PlateNotLocked, SafetySpacingViolation
from .simulation import canonical_hash


@dataclass
class Mark:
    """画布上的一处笔迹。

    ``locked`` 为 False 表示改后未曾锁入；``hidden`` 表示隐藏层。
    两者都不会进入挥发核算，只留在忽略清单里供旧阅样人核对。
    """

    mark_id: str
    x: int
    y: int
    material_id: str
    wet: bool = True
    locked: bool = True
    hidden: bool = False
    layer: str = "locked"
    plate_revision: str | None = None
    note: str = ""

    @property
    def is_counted(self) -> bool:
        return bool(self.wet and self.locked and not self.hidden and self.plate_revision)

    def ignore_reason(self) -> str | None:
        if self.hidden:
            return "hidden_layer"
        if not self.locked or not self.plate_revision:
            return "not_locked_into_plate"
        if not self.wet:
            return "dry_mark"
        return None

    def to_dict(self) -> dict[str, Any]:
        return {
            "mark_id": self.mark_id,
            "x": self.x,
            "y": self.y,
            "material_id": self.material_id,
            "wet": self.wet,
            "locked": self.locked,
            "hidden": self.hidden,
            "layer": self.layer,
            "plate_revision": self.plate_revision,
            "note": self.note,
            "counted": self.is_counted,
            "ignore_reason": self.ignore_reason(),
        }


@dataclass
class LockedPlate:
    """真正锁入的字模版修订。

    画布是只读快照：版一锁，修订哈希就固定；之后在同一版上改笔迹，
    新笔迹的 ``plate_revision`` 对不上当前哈希，按未锁笔迹处理。
    """

    plate_id: str
    revision: str
    width: int
    height: int
    locked: bool = True

    @classmethod
    def seal(cls, plate_id: str, width: int, height: int, payload: dict[str, Any]) -> "LockedPlate":
        revision = canonical_hash({"plate_id": plate_id, "payload": payload})[:16]
        return cls(plate_id=plate_id, revision=revision, width=width, height=height, locked=True)

    def contains(self, mark: Mark) -> bool:
        if not self.locked or mark.plate_revision != self.revision:
            return False
        return 0 <= mark.x < self.width and 0 <= mark.y < self.height

    def to_dict(self) -> dict[str, Any]:
        return {
            "plate_id": self.plate_id,
            "revision": self.revision,
            "width": self.width,
            "height": self.height,
            "locked": self.locked,
        }


@dataclass
class WetImpression:
    """通过锁版核验、确切盖过湿印的一格。"""

    mark_id: str
    x: int
    y: int
    material_id: str
    contribution: int
    plate_revision: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "mark_id": self.mark_id,
            "x": self.x,
            "y": self.y,
            "cell": [self.x, self.y],
            "material_id": self.material_id,
            "contribution": self.contribution,
            "plate_revision": self.plate_revision,
        }


@dataclass
class MaterialEntry:
    """版主签样登记中的一种材质：挥发贡献与该材质要求的安全间距（格）。"""

    material_id: str
    contribution: int
    min_spacing: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "material_id": self.material_id,
            "contribution": self.contribution,
            "min_spacing": self.min_spacing,
        }


class MaterialTable:
    """版主签样登记的材质表（只读）。"""

    def __init__(self, entries: dict[str, MaterialEntry] | list[MaterialEntry] | None = None):
        if entries is None:
            self._entries: dict[str, MaterialEntry] = {}
        elif isinstance(entries, dict):
            self._entries = dict(entries)
        else:
            self._entries = {e.material_id: e for e in entries}

    @classmethod
    def from_contributions(
        cls,
        contributions: dict[str, int],
        *,
        default_spacing: int = 1,
        spacing_overrides: dict[str, int] | None = None,
    ) -> "MaterialTable":
        spacing_overrides = spacing_overrides or {}
        return cls(
            [
                MaterialEntry(
                    material_id=mid,
                    contribution=level,
                    min_spacing=spacing_overrides.get(mid, default_spacing),
                )
                for mid, level in contributions.items()
            ]
        )

    def get(self, material_id: str) -> MaterialEntry:
        if material_id not in self._entries:
            raise KeyError(f"材质表未登记材质 {material_id!r}")
        return self._entries[material_id]

    def required_spacing(self, left: str, right: str) -> int:
        # 相邻两湿印都要满足各自材质的安全要求，取更严的一档。
        return max(self.get(left).min_spacing, self.get(right).min_spacing)

    def to_dict(self) -> dict[str, Any]:
        return {mid: entry.to_dict() for mid, entry in sorted(self._entries.items())}


@dataclass
class SpacingRecord:
    left: str
    right: str
    gap: int
    required: int
    ok: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "left": self.left,
            "right": self.right,
            "manhattan_gap": self.gap,
            "required": self.required,
            "ok": self.ok,
        }


@dataclass
class SheetEvaluation:
    """一张纸按真锁版画布读出的核算结论。"""

    sheet_id: str
    plate: dict[str, Any]
    volatility_level: int
    wet_impressions: list[WetImpression]
    covered_cells: list[list[int]]
    spacing: list[SpacingRecord]
    ignored_marks: list[dict[str, Any]]
    canvas_matrix: list[list[int]]

    def to_dict(self) -> dict[str, Any]:
        return {
            "sheet_id": self.sheet_id,
            "plate": self.plate,
            "volatility_level": self.volatility_level,
            "wet_impressions": [w.to_dict() for w in self.wet_impressions],
            "covered_cells": self.covered_cells,
            "spacing": [s.to_dict() for s in self.spacing],
            "ignored_marks": self.ignored_marks,
            "canvas_matrix": self.canvas_matrix,
        }


def _manhattan(left: Mark, right: Mark) -> int:
    return abs(left.x - right.x) + abs(left.y - right.y)


def evaluate_sheet(
    sheet_id: str,
    plate: LockedPlate,
    marks: list[Mark],
    materials: MaterialTable,
    *,
    enforce_spacing: bool = True,
) -> SheetEvaluation:
    """沿真正锁版画布读出湿印，并与材质表合成挥发等级与安全间距。

    旧阅样人可在任何班次拿实际图纸重跑本函数；结论只由锁版修订、
    画布笔迹和材质表决定，不含任何现场状态。
    """

    if not plate.locked:
        raise PlateNotLocked(sheet_id, plate.plate_id)

    counted: list[Mark] = []
    ignored: list[dict[str, Any]] = []
    for mark in marks:
        if mark.is_counted and plate.contains(mark):
            counted.append(mark)
        else:
            reason = mark.ignore_reason()
            if reason is None:
                reason = "outside_locked_canvas_or_revision"
            ignored.append({**mark.to_dict(), "ignore_reason": reason})

    impressions = [
        WetImpression(
            mark_id=m.mark_id,
            x=m.x,
            y=m.y,
            material_id=m.material_id,
            contribution=materials.get(m.material_id).contribution,
            plate_revision=plate.revision,
        )
        for m in counted
    ]
    level = sum(i.contribution for i in impressions)

    spacing: list[SpacingRecord] = []
    for i in range(len(counted)):
        for j in range(i + 1, len(counted)):
            a, b = counted[i], counted[j]
            gap = _manhattan(a, b)
            required = materials.required_spacing(a.material_id, b.material_id)
            record = SpacingRecord(a.mark_id, b.mark_id, gap, required, gap >= required)
            spacing.append(record)
            if enforce_spacing and not record.ok:
                raise SafetySpacingViolation(sheet_id, (a.mark_id, b.mark_id), gap, required)

    matrix = [[0 for _ in range(plate.width)] for _ in range(plate.height)]
    for m in counted:
        matrix[m.y][m.x] = 1

    return SheetEvaluation(
        sheet_id=sheet_id,
        plate=plate.to_dict(),
        volatility_level=level,
        wet_impressions=impressions,
        covered_cells=[[m.x, m.y] for m in counted],
        spacing=spacing,
        ignored_marks=ignored,
        canvas_matrix=matrix,
    )
