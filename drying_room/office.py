"""风干保护总门面：准入判定、排期择一、清水模拟与签放。

准入分级（题面“先办……限邻位……必须同时……”）：

- ``tier1_ready``：风道、空位、工时都充足，本拍即可签、直接给占用；
- ``tier2_stagger``：受邻位限制但时间充足，给错峰开始/结束拍与具体隔层；
- ``tier3_simultaneous``：必须同时干燥才赶得上实约，只能走隔断整纸盘，
  给独立风道与双邻位占用；
- ``rejected``：单件超台位上限、风道未连通、凭据不全或预约想替代实测。

每件达到获准干燥量**之后**才能实移展示位；预约前移不允许提前出库。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .cabinet import Cabinet, Placement
from .errors import (
    DryingError,
    UnconnectedDuct,
)
from .ledger import DryEvidence, ShiftLedger, ShiftReceipt
from .provenance import (
    LockedPlate,
    Mark,
    MaterialTable,
    SheetEvaluation,
    evaluate_sheet,
)
from .simulation import CleanWaterSimulator, DryingPolicy, canonical_hash


@dataclass
class SheetIntake:
    """一件纸进入本班次时携带的锁版画布与预约。"""

    sheet_id: str
    plate: LockedPlate
    marks: list[Mark]
    display_reservation_beat: int | None = None
    required_dry: int | None = None


@dataclass
class BatchRequest:
    """一批风干件的准入请求。"""

    batch_id: str
    shift_id: str
    intakes: list[SheetIntake]
    require_simultaneous: bool = False
    labor_available: int = 1
    labor_per_tray: int = 1
    materials: MaterialTable | None = None


@dataclass
class Ruling:
    """一次准入的完整结论（拒收也给原因码，不抛异常）。"""

    batch_id: str
    admitted: bool
    tier: str
    mode: str | None
    reason_codes: list[str]
    evaluations: dict[str, dict[str, Any]]
    placements: list[dict[str, Any]]
    simulation: dict[str, Any] | None
    release: dict[str, Any]
    cabinet_fingerprint: str
    ruling_id: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "batch_id": self.batch_id,
            "admitted": self.admitted,
            "tier": self.tier,
            "mode": self.mode,
            "reason_codes": self.reason_codes,
            "evaluations": self.evaluations,
            "placements": self.placements,
            "simulation": self.simulation,
            "release": self.release,
            "cabinet_fingerprint": self.cabinet_fingerprint,
            "ruling_id": self.ruling_id,
        }


class DryingOffice:
    """对外唯一门面：登记锁版、判定批次、模拟清水、签放展示。"""

    def __init__(
        self,
        cabinet: Cabinet,
        materials: MaterialTable,
        *,
        store_dir: str | Path | None = None,
        policy: DryingPolicy | None = None,
    ):
        self.cabinet = cabinet
        self.materials = materials
        self.policy = policy or cabinet.policy
        self.ledger = ShiftLedger(store_dir)

    # ---- 单张纸面：沿真锁版读出并按实图重算等级 ----

    def evaluate(self, intake: SheetIntake) -> SheetEvaluation:
        return evaluate_sheet(
            intake.sheet_id,
            intake.plate,
            intake.marks,
            self.materials,
        )

    def revalidate(self, sheet_id: str, plate: LockedPlate, marks: list[Mark]) -> SheetEvaluation:
        """旧阅样人拿实际图纸重新验证等级（只读，不改账本）。"""

        return evaluate_sheet(sheet_id, plate, marks, self.materials)

    @staticmethod
    def _failed_evaluation(intake: SheetIntake) -> SheetEvaluation:
        """锁版/间距拒收时仍保留画布留痕，等级按 0 并不参与后续排期。"""

        return SheetEvaluation(
            sheet_id=intake.sheet_id,
            plate=intake.plate.to_dict(),
            volatility_level=0,
            wet_impressions=[],
            covered_cells=[],
            spacing=[],
            ignored_marks=[m.to_dict() for m in intake.marks],
            canvas_matrix=[],
        )

    # ---- 批次准入 ----

    def admit_batch(
        self,
        request: BatchRequest,
        evidence: dict[str, DryEvidence] | None = None,
        *,
        record: bool = True,
    ) -> Ruling:
        evidence = evidence or {}
        materials = request.materials or self.materials
        reason_codes: list[str] = []

        blocking: list[str] = []

        # 1) 逐件锁版溯源 + 材质表合成。
        evaluations: dict[str, SheetEvaluation] = {}
        for intake in request.intakes:
            try:
                evaluations[intake.sheet_id] = evaluate_sheet(
                    intake.sheet_id, intake.plate, intake.marks, materials
                )
            except DryingError as exc:
                reason_codes.append(exc.code)
                blocking.append(exc.code)
                evaluations[intake.sheet_id] = self._failed_evaluation(intake)

        volatility = {sid: ev.volatility_level for sid, ev in evaluations.items()}

        # 2) 单件台位上限（“当前台对任何一件最多只支持三”）。
        for sid, level in volatility.items():
            if level > self.policy.item_cap:
                code = f"item_cap_exceeded:{sid}"
                reason_codes.append(code)
                blocking.append(code)

        # 3) 风道连通性核验（未连通区不得承接）。
        connected = [z for z in self.cabinet.zones.values() if z.connected]
        if not connected:
            code = UnconnectedDuct("*").code
            reason_codes.append(code)
            blocking.append(code)

        # 4) 实测干燥凭据核验（预约不算）。
        required_dry = {
            intake.sheet_id: intake.required_dry or self.policy.required_dry
            for intake in request.intakes
        }
        evidence_ok = True
        evidence_detail: dict[str, Any] = {}
        for sid in volatility:
            item = evidence.get(sid)
            if item is None:
                evidence_ok = False
                evidence_detail[sid] = {"ok": False, "reason": "missing_dry_evidence"}
            elif not item.complete or item.measured_dry < required_dry[sid]:
                evidence_ok = False
                evidence_detail[sid] = {
                    "ok": False,
                    "reason": "partial_or_below_quota",
                    **item.to_dict(),
                }
            else:
                evidence_detail[sid] = {"ok": True, **item.to_dict()}
        if not evidence_ok:
            reason_codes.append("evidence_incomplete")
            blocking.append("evidence_incomplete")

        # 5) 展示预约不得早于干燥完成拍（预约前移也不得提前出库）。
        reservation_ok = True
        for intake in request.intakes:
            if intake.display_reservation_beat is not None:
                quota = required_dry[intake.sheet_id]
                if intake.display_reservation_beat < quota:
                    reservation_ok = False
                    code = f"display_before_dry_quota:{intake.sheet_id}"
                    reason_codes.append(code)
                    blocking.append(code)

        hard_block = bool(blocking)

        placements: list[Placement] = []
        mode: str | None = None
        tier = "rejected"
        simulation: dict[str, Any] | None = None

        if not hard_block:
            placements, mode, tier, plan_reasons = self._schedule(request, volatility, required_dry)
            reason_codes.extend(plan_reasons)
            if placements is None:
                placements = []
                tier = "rejected"
                mode = None
            else:
                simulation = self._simulate(placements, volatility, required_dry)
                if simulation["overflow"]:
                    reason_codes.append("zone_cap_overflow")
                    blocking.append("zone_cap_overflow")
                    tier = "rejected"
                    mode = None
                    placements = []

        admitted = tier != "rejected" and not blocking

        release = self._release_plan(request, placements, evidence, required_dry, reservation_ok)

        ruling = Ruling(
            batch_id=request.batch_id,
            admitted=admitted,
            tier=tier,
            mode=mode,
            reason_codes=sorted(set(reason_codes)),
            evaluations={sid: ev.to_dict() for sid, ev in evaluations.items()},
            placements=[p.to_dict() for p in placements],
            simulation=simulation,
            release=release,
            cabinet_fingerprint=self.cabinet.fingerprint(),
            ruling_id="",
        )
        ruling.ruling_id = "rul_" + canonical_hash(ruling.to_dict())[:20]

        if record:
            self._record(request, ruling, evaluations, volatility, placements, mode, evidence_detail)
        return ruling

    # ---- 两种方式择一 ----

    def _schedule(
        self,
        request: BatchRequest,
        volatility: dict[str, int],
        required_dry: dict[str, int],
    ) -> tuple[list[Placement] | None, str | None, str, list[str]]:
        ids = [intake.sheet_id for intake in request.intakes]
        reasons: list[str] = []

        # 必须同时干燥才赶得上实约：只能隔断整纸盘（独立风道、同拍起停）。
        if request.require_simultaneous:
            trays, tray_reasons = self.cabinet.plan_trays(
                ids, volatility, start_beat=0, required_dry=required_dry
            )
            if trays is not None and self._labor_ok(request, len(trays)):
                starts = {p.start_beat for p in trays}
                ends = {p.end_beat for p in trays}
                if len(starts) == 1 and len(ends) == 1:
                    return trays, "partition_tray", "tier3_simultaneous", []
            reasons.extend(tray_reasons)
            reasons.append("simultaneous_requires_partition_trays")
            return None, None, "rejected", reasons

        # 优先隔断整纸盘：搬动少、独立记录；本拍能全放下即 tier1。
        trays, tray_reasons = self.cabinet.plan_trays(
            ids, volatility, start_beat=0, required_dry=required_dry
        )
        if trays is not None and self._labor_ok(request, len(trays)):
            return trays, "partition_tray", "tier1_ready", []

        # 隔盘放不下但时间充足：开放架错峰，材料占位少。
        stagger, stagger_reasons = self.cabinet.plan_stagger(
            ids, volatility, required_dry=required_dry
        )
        if stagger is not None:
            tier = "tier1_ready" if all(p.start_beat == 0 for p in stagger) else "tier2_stagger"
            return stagger, "open_stagger", tier, []

        reasons.extend(tray_reasons)
        reasons.extend(stagger_reasons)
        return None, None, "rejected", reasons

    def _labor_ok(self, request: BatchRequest, tray_count: int) -> bool:
        return request.labor_available >= tray_count * request.labor_per_tray

    def _simulate(
        self,
        placements: list[Placement],
        volatility: dict[str, int],
        required_dry: dict[str, int],
    ) -> dict[str, Any]:
        zone_vent = {zid: z.vent_power for zid, z in self.cabinet.zones.items()}
        simulator = CleanWaterSimulator(
            volatility,
            zone_vent,
            policy=self.policy,
            required_dry=required_dry,
        )
        horizon = max((p.end_beat for p in placements), default=0)
        return simulator.run(Cabinet.occupancy_from(placements), horizon=horizon)

    def _release_plan(
        self,
        request: BatchRequest,
        placements: list[Placement],
        evidence: dict[str, DryEvidence],
        required_dry: dict[str, int],
        reservation_ok: bool,
    ) -> dict[str, Any]:
        per_sheet: dict[str, Any] = {}
        for intake in request.intakes:
            sid = intake.sheet_id
            placement = next((p for p in placements if p.sheet_id == sid), None)
            item = evidence.get(sid)
            measured = item.measured_dry if item is not None else 0
            quota = required_dry[sid]
            # 实移展示位的最早拍 = 入柜拍 + 获准干燥量，且必须有实测凭据。
            start = placement.start_beat if placement else 0
            earliest_release = start + quota
            can_release = bool(
                placement is not None
                and item is not None
                and item.complete
                and measured >= quota
            )
            if intake.display_reservation_beat is not None:
                # 预约再早也不能提前出库；实移拍取预约与最早可放行拍的较晚者。
                if intake.display_reservation_beat < earliest_release:
                    can_release = False
                earliest_release = max(earliest_release, intake.display_reservation_beat)
            per_sheet[sid] = {
                "required_dry": quota,
                "measured_dry": measured,
                "earliest_display_beat": earliest_release,
                "display_release_allowed": can_release,
                "reservation_honored": reservation_ok,
            }
        return {
            "rule": "no_release_before_measured_quota",
            "reservation_cannot_replace_measurement": True,
            "sheets": per_sheet,
        }

    def _record(
        self,
        request: BatchRequest,
        ruling: Ruling,
        evaluations: dict[str, SheetEvaluation],
        volatility: dict[str, int],
        placements: list[Placement],
        mode: str | None,
        evidence_detail: dict[str, Any],
    ) -> None:
        receipt = ShiftReceipt(
            shift_id=request.shift_id,
            batch_id=request.batch_id,
            sheet_ids=[intake.sheet_id for intake in request.intakes],
            plate_revisions={
                intake.sheet_id: intake.plate.revision for intake in request.intakes
            },
            volatility=volatility,
            placements=[p.to_dict() for p in placements],
            mode=mode or "none",
            evidence=evidence_detail,
            admitted=ruling.admitted,
            ruling=ruling.to_dict(),
        )
        self.ledger.record(receipt)

    # ---- 对外查询 ----

    def shift_sheets(self, shift_id: str) -> list[dict[str, Any]]:
        return self.ledger.sheets_for_shift(shift_id)

    def verify_display_custody(
        self, receipt_id: str, evidence: dict[str, DryEvidence]
    ) -> dict[str, Any]:
        return self.ledger.verify_custody(receipt_id, evidence)
