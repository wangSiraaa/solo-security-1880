"""风干柜：换气区、隔层空位、开放预约与两种排期方式。

两种方式**择其一**（题面要求）：

1. ``partition_tray`` 带隔断的整纸盘——每件独立风道、独立记录、搬动少；
   一只盘占同一区内两个相邻隔层位。
2. ``open_stagger`` 开放架错峰——材料占位少，靠排期让相邻墨区不同时挥发；
   已有开场预约必须保留，不得让纸面空等。

区安全上限按**同一拍同区合算挥发等级**校验；单件另有单件上限。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .simulation import (
    DryingPolicy,
    canonical_hash,
)


@dataclass
class VentilationZone:
    """一排抽屉共用的一个换气区。"""

    zone_id: str
    vent_power: int
    connected: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "zone_id": self.zone_id,
            "vent_power": self.vent_power,
            "connected": self.connected,
        }


@dataclass
class Slot:
    """抽屉隔层中的一个实际空位。"""

    slot_id: str
    zone_id: str
    position: int
    occupied: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "slot_id": self.slot_id,
            "zone_id": self.zone_id,
            "position": self.position,
            "occupied": self.occupied,
        }


@dataclass
class Reservation:
    """下轮开放预约（开场约）。预约只占位，不产生干燥量。"""

    reservation_id: str
    zone_id: str
    slot_id: str
    start_beat: int
    end_beat: int
    display: bool = False

    def covers(self, beat: int) -> bool:
        return self.start_beat <= beat < self.end_beat

    def overlaps(self, start: int, end: int) -> bool:
        return start < self.end_beat and end > self.start_beat

    def to_dict(self) -> dict[str, Any]:
        return {
            "reservation_id": self.reservation_id,
            "zone_id": self.zone_id,
            "slot_id": self.slot_id,
            "start_beat": self.start_beat,
            "end_beat": self.end_beat,
            "display": self.display,
        }


@dataclass
class Placement:
    """一件纸在柜中的具体占用。"""

    sheet_id: str
    mode: str
    zone_id: str
    slots: list[str]
    start_beat: int
    end_beat: int
    independent_record: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "sheet_id": self.sheet_id,
            "mode": self.mode,
            "zone_id": self.zone_id,
            "slots": self.slots,
            "start_beat": self.start_beat,
            "end_beat": self.end_beat,
            "independent_record": self.independent_record,
        }


class Cabinet:
    """持有实际空位、通风能力和开放预约的风干柜。"""

    def __init__(
        self,
        zones: list[VentilationZone],
        slots: list[Slot],
        reservations: list[Reservation] | None = None,
        policy: DryingPolicy | None = None,
    ):
        self.zones = {z.zone_id: z for z in zones}
        self.slots = {s.slot_id: s for s in slots}
        self.reservations = list(reservations or [])
        self.policy = policy or DryingPolicy()

    # ---- 基础查询 ----

    def zone_slots(self, zone_id: str) -> list[Slot]:
        return sorted(
            (s for s in self.slots.values() if s.zone_id == zone_id),
            key=lambda s: s.position,
        )

    def is_adjacent(self, left_slot: str, right_slot: str) -> bool:
        a, b = self.slots[left_slot], self.slots[right_slot]
        # 只有同一换气区内的相邻隔层才叫“相邻墨区”；跨区各有独立气流。
        return a.zone_id == b.zone_id and abs(a.position - b.position) == 1

    def slot_free(self, slot_id: str, start: int, end: int) -> bool:
        slot = self.slots[slot_id]
        if slot.occupied:
            return False
        for res in self.reservations:
            if res.slot_id == slot_id and res.overlaps(start, end):
                return False
        return True

    def zone_connected(self, zone_id: str) -> bool:
        zone = self.zones.get(zone_id)
        return zone is not None and zone.connected

    # ---- 方式一：带隔断整纸盘（独立风道，占两个邻位） ----

    def plan_trays(
        self,
        sheet_ids: list[str],
        volatility: dict[str, int],
        *,
        start_beat: int = 0,
        required_dry: dict[str, int] | None = None,
    ) -> tuple[list[Placement] | None, list[str]]:
        required_dry = required_dry or {}
        placements: list[Placement] = []
        reasons: list[str] = []
        used_zones: set[str] = set()
        used_slots: set[str] = set()

        for sid in sheet_ids:
            beats = required_dry.get(sid, self.policy.required_dry)
            end = start_beat + beats
            chosen: Placement | None = None
            for zone_id, zone in self.zones.items():
                if zone_id in used_zones or not zone.connected:
                    continue
                # 独立风道：单件独占一区，等级本身不得超过区上限。
                if volatility[sid] > self.policy.zone_cap:
                    reasons.append(
                        f"{sid}: 等级 {volatility[sid]} 超过区上限 {self.policy.zone_cap}，独立风道也无法承接"
                    )
                    break
                slots = self.zone_slots(zone_id)
                for i in range(len(slots) - 1):
                    a, b = slots[i], slots[i + 1]
                    if a.slot_id in used_slots or b.slot_id in used_slots:
                        continue
                    if not (
                        self.slot_free(a.slot_id, start_beat, end)
                        and self.slot_free(b.slot_id, start_beat, end)
                    ):
                        continue
                    chosen = Placement(
                        sheet_id=sid,
                        mode="partition_tray",
                        zone_id=zone_id,
                        slots=[a.slot_id, b.slot_id],
                        start_beat=start_beat,
                        end_beat=end,
                        independent_record=True,
                    )
                    break
                if chosen is not None:
                    break
            if chosen is None:
                reasons.append(f"{sid}: 找不到带两个空闲邻位的连通独立风道（隔断盘需占两个邻位）")
                return None, reasons
            placements.append(chosen)
            used_zones.add(chosen.zone_id)
            used_slots.update(chosen.slots)
        return placements, reasons

    # ---- 方式二：开放架错峰（相邻墨区不同时挥发） ----

    def _zone_level_ok(
        self,
        zone_id: str,
        level: int,
        beat: int,
        occupancy: dict[int, dict[str, list[str]]],
        volatility: dict[str, int],
    ) -> bool:
        current = occupancy.get(beat, {}).get(zone_id, [])
        return sum(volatility[s] for s in current) + level <= self.policy.zone_cap

    def _adjacent_conflict(
        self,
        slot_id: str,
        beat: int,
        occupancy: dict[int, dict[str, list[str]]],
        slot_of: dict[str, str],
    ) -> bool:
        """该拍是否有任何纸面占着相邻隔层（开放架相邻墨区不得同时挥发）。"""

        for other, other_slot in slot_of.items():
            if other_slot == slot_id or not self.is_adjacent(slot_id, other_slot):
                continue
            for occupants in occupancy.get(beat, {}).values():
                if other in occupants:
                    return True
        return False

    def plan_stagger(
        self,
        sheet_ids: list[str],
        volatility: dict[str, int],
        *,
        max_beat: int = 64,
        required_dry: dict[str, int] | None = None,
    ) -> tuple[list[Placement] | None, list[str]]:
        required_dry = required_dry or {}
        occupancy: dict[int, dict[str, list[str]]] = {}
        slot_of: dict[str, str] = {}
        placements: list[Placement] = []
        reasons: list[str] = []

        for sid in sheet_ids:
            if not self.zone_connected_for(sid, volatility):
                reasons.append(f"{sid}: 所有可放区均未接通风道")
                return None, reasons
            beats = required_dry.get(sid, self.policy.required_dry)
            chosen: Placement | None = None

            for start in range(0, max_beat - beats + 1):
                end = start + beats
                for zone_id, zone in self.zones.items():
                    if not zone.connected:
                        continue
                    for slot in self.zone_slots(zone_id):
                        if slot.slot_id in slot_of.values():
                            continue
                        if not self.slot_free(slot.slot_id, start, end):
                            continue
                        ok = True
                        for beat in range(start, end):
                            if not self._zone_level_ok(zone_id, volatility[sid], beat, occupancy, volatility):
                                ok = False
                                break
                            if self._adjacent_conflict(slot.slot_id, beat, occupancy, slot_of):
                                ok = False
                                break
                        if ok:
                            chosen = Placement(
                                sheet_id=sid,
                                mode="open_stagger",
                                zone_id=zone_id,
                                slots=[slot.slot_id],
                                start_beat=start,
                                end_beat=end,
                                independent_record=False,
                            )
                            break
                    if chosen is not None:
                        break
                if chosen is not None:
                    break

            if chosen is None:
                reasons.append(f"{sid}: 错峰窗口内排不进（区上限或相邻墨区冲突无法避开）")
                return None, reasons

            for beat in range(chosen.start_beat, chosen.end_beat):
                occupancy.setdefault(beat, {}).setdefault(chosen.zone_id, []).append(sid)
            slot_of[sid] = chosen.slots[0]
            placements.append(chosen)
        return placements, reasons

    def zone_connected_for(self, sheet_id: str, volatility: dict[str, int]) -> bool:
        return any(z.connected for z in self.zones.values())

    # ---- 排期转模拟器占用表 ----

    @staticmethod
    def occupancy_from(placements: list[Placement]) -> dict[int, dict[str, list[str]]]:
        occupancy: dict[int, dict[str, list[str]]] = {}
        for p in placements:
            for beat in range(p.start_beat, p.end_beat):
                occupancy.setdefault(beat, {}).setdefault(p.zone_id, []).append(p.sheet_id)
        return occupancy

    def snapshot(self) -> dict[str, Any]:
        return {
            "zones": [z.to_dict() for z in sorted(self.zones.values(), key=lambda z: z.zone_id)],
            "slots": [s.to_dict() for s in sorted(self.slots.values(), key=lambda s: s.slot_id)],
            "reservations": [r.to_dict() for r in self.reservations],
            "policy": self.policy.to_dict(),
        }

    def fingerprint(self) -> str:
        return canonical_hash(self.snapshot())[:16]
