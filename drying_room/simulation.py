"""清水挥发数字模型与约定安全参数。

全程只用整数模拟**清水**的挥发拍数，不操作现场药品：

- 每个换气区有一个整数通风能力 ``vent_power``；
- 每拍挥发量 = min(残余量, 区通风能力 // 同时占用件数) 的整数分摊，
  再叠加每件自身的挥发等级修正，保证同区共用时严格合算；
- 一件纸必须累计达到 ``required_dry``（获准干燥量，拍）才能签放展示位，
  且只有实测凭据能记账，预约不产生干燥量。
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any


# ---- 约定安全上限（题面“每区限三、单件最多三”） ----

DEFAULT_ZONE_CAP = 3
DEFAULT_ITEM_CAP = 3
DEFAULT_REQUIRED_DRY = 3
DEFAULT_SAFE_SPACING = 1


def canonical_bytes(value: Any) -> bytes:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


def canonical_hash(value: Any, prefix: str = "") -> str:
    digest = hashlib.sha256(canonical_bytes(value)).hexdigest()
    return f"{prefix}{digest}" if prefix else digest


@dataclass
class DryingPolicy:
    """柜务约定的安全上限与获准干燥量。"""

    zone_cap: int = DEFAULT_ZONE_CAP
    item_cap: int = DEFAULT_ITEM_CAP
    required_dry: int = DEFAULT_REQUIRED_DRY

    def to_dict(self) -> dict[str, int]:
        return {
            "zone_cap": self.zone_cap,
            "item_cap": self.item_cap,
            "required_dry": self.required_dry,
        }


@dataclass
class BeatLoad:
    """某一拍某一换气区合算到的实际负载。"""

    beat: int
    zone_id: str
    occupants: list[str]
    summed_volatility: int
    zone_cap: int
    within_cap: bool
    per_item_share: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "beat": self.beat,
            "zone_id": self.zone_id,
            "occupants": self.occupants,
            "summed_volatility": self.summed_volatility,
            "zone_cap": self.zone_cap,
            "within_cap": self.within_cap,
            "per_item_share": self.per_item_share,
        }


@dataclass
class SheetSimulation:
    """一件纸在给定排期下的清水模拟轨迹。

    ``per_beat`` 是每拍清水挥发的物理量（通风分摊 + 等级加权）；
    ``drying_beats`` 是逐拍累计的整数**干燥拍**，到获准量即封顶，
    实测干燥凭据与展示签放都以后者为准。
    """

    sheet_id: str
    volatility_level: int
    required_dry: int
    per_beat: list[int] = field(default_factory=list)
    drying_beats: list[int] = field(default_factory=list)
    measured_dry: int = 0

    @property
    def reaches_quota(self) -> bool:
        return self.measured_dry >= self.required_dry

    def ready_beat(self) -> int | None:
        """第一笔累计干燥拍达到获准量的拍（达到即可放行），不足返回 None。"""

        total = 0
        for beat, amount in enumerate(self.drying_beats):
            total += 1 if amount > 0 else 0
            if total >= self.required_dry and amount > 0:
                return beat
        return None

    def to_dict(self) -> dict[str, Any]:
        return {
            "sheet_id": self.sheet_id,
            "volatility_level": self.volatility_level,
            "required_dry": self.required_dry,
            "per_beat_evaporation": self.per_beat,
            "drying_beats_cumulative": self.drying_beats,
            "measured_dry": self.measured_dry,
            "reaches_quota": self.reaches_quota,
            "ready_beat": self.ready_beat(),
        }


class CleanWaterSimulator:
    """只做整数清水挥发的模拟器。

    输入是一份逐拍占用表：``occupancy[beat] = {zone_id: [sheet_id, ...]}``
    以及每件的挥发等级和每个区的通风能力。输出每件的逐拍挥发量与区负载，
    并标出是否有任何一拍超过区安全上限。
    """

    def __init__(
        self,
        volatility: dict[str, int],
        zone_vent: dict[str, int],
        policy: DryingPolicy | None = None,
        required_dry: dict[str, int] | None = None,
    ):
        self.volatility = dict(volatility)
        self.zone_vent = dict(zone_vent)
        self.policy = policy or DryingPolicy()
        self.required_dry = required_dry or {}

    def _quota(self, sheet_id: str) -> int:
        return self.required_dry.get(sheet_id, self.policy.required_dry)

    def run(
        self,
        occupancy: dict[int, dict[str, list[str]]],
        *,
        horizon: int | None = None,
    ) -> dict[str, Any]:
        beats = sorted(occupancy)
        last_beat = horizon if horizon is not None else (max(beats) + 1 if beats else 0)

        per_beat: dict[str, list[int]] = {sid: [0] * last_beat for sid in self.volatility}
        loads: list[BeatLoad] = []
        overflow: list[dict[str, Any]] = []

        for beat in range(last_beat):
            zone_map = occupancy.get(beat, {})
            for zone_id, occupants in zone_map.items():
                if not occupants:
                    continue
                summed = sum(self.volatility[sid] for sid in occupants)
                within = summed <= self.policy.zone_cap
                # 整数分摊通风：每拍每人先拿区能力按人数整除的基线（至少 1 拍），
                # 再按挥发等级加权（湿印等级越高，清水表面越大、挥发越快），
                # 最后用基线封顶，保证同区合算时不突破物理通风量。
                vent = self.zone_vent.get(zone_id, 1)
                base_share = max(1, vent // len(occupants))
                weight_total = sum(max(1, self.volatility[sid]) for sid in occupants)
                for sid in occupants:
                    weight = max(1, self.volatility[sid])
                    amount = max(1, min(base_share, (base_share * weight) // weight_total))
                    per_beat.setdefault(sid, [0] * last_beat)
                    per_beat[sid][beat] = amount
                loads.append(
                    BeatLoad(
                        beat=beat,
                        zone_id=zone_id,
                        occupants=list(occupants),
                        summed_volatility=summed,
                        zone_cap=self.policy.zone_cap,
                        within_cap=within,
                        per_item_share=base_share,
                    )
                )
                if not within:
                    overflow.append(loads[-1].to_dict())

        simulations: dict[str, SheetSimulation] = {}
        for sid, level in self.volatility.items():
            evaporation = per_beat.get(sid, [0] * last_beat)
            # 干燥拍：有挥发即累计 1 拍，到获准量封顶，不把预约/空拍计入。
            drying_beats: list[int] = []
            cumulative = 0
            quota = self._quota(sid)
            for amount in evaporation:
                if amount > 0 and cumulative < quota:
                    cumulative += 1
                drying_beats.append(cumulative)
            sim = SheetSimulation(
                sheet_id=sid,
                volatility_level=level,
                required_dry=quota,
                per_beat=evaporation,
                drying_beats=drying_beats,
                measured_dry=cumulative,
            )
            simulations[sid] = sim

        return {
            "horizon": last_beat,
            "loads": [load.to_dict() for load in loads],
            "overflow": overflow,
            "sheets": {sid: sim.to_dict() for sid, sim in simulations.items()},
        }
