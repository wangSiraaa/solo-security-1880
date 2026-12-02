"""题面四组情形的可重放场景与内置验收叙事。

场景与题面一一对应：

- ``case_a_two_level_two``：纸甲、纸乙各一处等级二湿印，两条独立风道、
  每区限三，隔盘与错峰材料工时齐备——**可交**；
- ``case_b_resealed_level_four``：换一份确曾锁版的乙、新增两处印记，
  乙单件等级达四，超过台位单件上限三——**不能交**；
- ``case_c_reservation_moved_earlier``：恢复原实图，仅把乙的展示预约前移到
  约定干燥拍之前——**不得提前出库**；
- ``case_d_unconnected_and_missing_evidence``：不连通风道 + 部分干燥凭据
  遗漏——**拒收**。

另含两个排期边界场景，说明 tier2 错峰与 tier3 同时干燥何时能签、占哪处。
"""

from __future__ import annotations

import tempfile
from typing import Any

from .cabinet import Cabinet, Reservation, Slot, VentilationZone
from .ledger import DryEvidence
from .office import BatchRequest, DryingOffice, SheetIntake
from .provenance import LockedPlate, Mark, MaterialTable
from .simulation import DryingPolicy


# ---- 材质表：清水墨 A/B/C，贡献分别为 2/1/1，安全间距 1 格起 ----

def build_materials() -> MaterialTable:
    return MaterialTable.from_contributions(
        {"ink_a": 2, "ink_b": 1, "ink_c": 1},
        default_spacing=1,
        spacing_overrides={"ink_a": 2},
    )


def build_cabinet(
    *,
    zones: int = 4,
    slots_per_zone: int = 4,
    disconnected: set[str] | None = None,
    reservations: list[Reservation] | None = None,
    policy: DryingPolicy | None = None,
) -> Cabinet:
    disconnected = disconnected or set()
    zone_list = [
        VentilationZone(
            zone_id=f"Z{i}",
            vent_power=3,
            connected=f"Z{i}" not in disconnected,
        )
        for i in range(zones)
    ]
    slot_list = [
        Slot(slot_id=f"{z.zone_id}-S{j}", zone_id=z.zone_id, position=j)
        for z in zone_list
        for j in range(slots_per_zone)
    ]
    return Cabinet(zone_list, slot_list, reservations=reservations, policy=policy or DryingPolicy())


def seal_plate(plate_id: str, payload: dict[str, Any], *, width: int = 8, height: int = 6) -> LockedPlate:
    return LockedPlate.seal(plate_id, width, height, payload)


def full_evidence(sheet_ids: list[str], required: int = 3, measured: int = 3) -> dict[str, DryEvidence]:
    return {
        sid: DryEvidence(sheet_id=sid, measured_dry=measured, required_dry=required)
        for sid in sheet_ids
    }


# ---- 各场景的锁版画布 ----

def case_a(materials: MaterialTable) -> tuple[DryingOffice, BatchRequest, dict[str, DryEvidence]]:
    cabinet = build_cabinet()
    office = DryingOffice(cabinet, materials)

    plate_jia = seal_plate("plate-jia", {"sheet": "jia", "marks": ["m1"]})
    plate_yi = seal_plate("plate-yi", {"sheet": "yi", "marks": ["m1"]})

    intakes = [
        SheetIntake(
            sheet_id="纸甲",
            plate=plate_jia,
            marks=[
                Mark("m1", x=1, y=1, material_id="ink_a", plate_revision=plate_jia.revision),
                # 隐藏层 + 改后未锁：必须被忽略，不进等级。
                Mark("m-hidden", x=3, y=3, material_id="ink_a", hidden=True,
                     layer="hidden", plate_revision=plate_jia.revision),
                Mark("m-dirty", x=4, y=4, material_id="ink_a", locked=False,
                     layer="working", plate_revision="uncommitted-revision", note="改后未锁"),
            ],
        ),
        SheetIntake(
            sheet_id="纸乙",
            plate=plate_yi,
            marks=[
                Mark("m1", x=2, y=2, material_id="ink_a", plate_revision=plate_yi.revision),
            ],
        ),
    ]
    request = BatchRequest(
        batch_id="case-a", shift_id="shift-1", intakes=intakes, labor_available=4
    )
    return office, request, full_evidence(["纸甲", "纸乙"])


def case_b(materials: MaterialTable) -> tuple[DryingOffice, BatchRequest, dict[str, DryEvidence]]:
    cabinet = build_cabinet()
    office = DryingOffice(cabinet, materials)

    # 另一份确曾锁版的乙：新增两处印记后重新锁版，单件等级 2+1+1=4。
    plate_yi_v2 = seal_plate(
        "plate-yi", {"sheet": "yi", "marks": ["m1", "m2", "m3"], "resealed": True}
    )
    plate_jia = seal_plate("plate-jia", {"sheet": "jia", "marks": ["m1"]})

    intakes = [
        SheetIntake(
            sheet_id="纸甲",
            plate=plate_jia,
            marks=[Mark("m1", 1, 1, "ink_a", plate_revision=plate_jia.revision)],
        ),
        SheetIntake(
            sheet_id="纸乙",
            plate=plate_yi_v2,
            marks=[
                Mark("m1", 1, 1, "ink_a", plate_revision=plate_yi_v2.revision),
                Mark("m2", 4, 1, "ink_b", plate_revision=plate_yi_v2.revision),
                Mark("m3", 6, 1, "ink_c", plate_revision=plate_yi_v2.revision),
            ],
        ),
    ]
    request = BatchRequest(batch_id="case-b", shift_id="shift-2", intakes=intakes, labor_available=4)
    return office, request, full_evidence(["纸甲", "纸乙"])


def case_c(materials: MaterialTable) -> tuple[DryingOffice, BatchRequest, dict[str, DryEvidence]]:
    cabinet = build_cabinet()
    office = DryingOffice(cabinet, materials)

    plate_jia = seal_plate("plate-jia", {"sheet": "jia", "marks": ["m1"]})
    plate_yi = seal_plate("plate-yi", {"sheet": "yi", "marks": ["m1"]})

    intakes = [
        SheetIntake(
            sheet_id="纸甲",
            plate=plate_jia,
            marks=[Mark("m1", 1, 1, "ink_a", plate_revision=plate_jia.revision)],
        ),
        SheetIntake(
            sheet_id="纸乙",
            plate=plate_yi,
            marks=[Mark("m1", 2, 2, "ink_a", plate_revision=plate_yi.revision)],
            # 预约前移到约定干燥拍（3 拍）之前：第 1 拍就要展示。
            display_reservation_beat=1,
        ),
    ]
    request = BatchRequest(batch_id="case-c", shift_id="shift-3", intakes=intakes, labor_available=4)
    return office, request, full_evidence(["纸甲", "纸乙"])


def case_d(materials: MaterialTable) -> tuple[DryingOffice, BatchRequest, dict[str, DryEvidence]]:
    # 风道不连通 + 部分干燥凭据遗漏。
    cabinet = build_cabinet(zones=2, disconnected={"Z0", "Z1"})
    office = DryingOffice(cabinet, materials)

    plate_jia = seal_plate("plate-jia", {"sheet": "jia", "marks": ["m1"]})
    plate_yi = seal_plate("plate-yi", {"sheet": "yi", "marks": ["m1"]})
    intakes = [
        SheetIntake(
            sheet_id="纸甲",
            plate=plate_jia,
            marks=[Mark("m1", 1, 1, "ink_a", plate_revision=plate_jia.revision)],
        ),
        SheetIntake(
            sheet_id="纸乙",
            plate=plate_yi,
            marks=[Mark("m1", 2, 2, "ink_a", plate_revision=plate_yi.revision)],
        ),
    ]
    request = BatchRequest(batch_id="case-d", shift_id="shift-4", intakes=intakes, labor_available=4)
    # 甲凭据缺失，乙只有部分干燥量（2 < 3）。
    evidence = {
        "纸乙": DryEvidence(sheet_id="纸乙", measured_dry=2, required_dry=3, complete=True),
    }
    return office, request, evidence


def case_e_simultaneous(
    materials: MaterialTable,
) -> tuple[DryingOffice, BatchRequest, dict[str, DryEvidence]]:
    """必须同时干燥才赶得上实约：只能隔断整纸盘，同拍起停。"""

    cabinet = build_cabinet()
    office = DryingOffice(cabinet, materials)
    plate_jia = seal_plate("plate-jia", {"sheet": "jia"})
    plate_yi = seal_plate("plate-yi", {"sheet": "yi"})
    intakes = [
        SheetIntake("纸甲", plate_jia, [Mark("m1", 1, 1, "ink_a", plate_revision=plate_jia.revision)]),
        SheetIntake("纸乙", plate_yi, [Mark("m1", 2, 2, "ink_a", plate_revision=plate_yi.revision)]),
    ]
    request = BatchRequest(
        batch_id="case-e",
        shift_id="shift-5",
        intakes=intakes,
        require_simultaneous=True,
        labor_available=4,
    )
    return office, request, full_evidence(["纸甲", "纸乙"])


def case_f_stagger_only(
    materials: MaterialTable,
) -> tuple[DryingOffice, BatchRequest, dict[str, DryEvidence]]:
    """隔断材料受限（工时只够 0 只盘）但时间充足：开放架错峰 tier2。

    柜里只有一个连通换气区、三个隔层：隔盘工时为 0 无法走隔断盘，
    两件只能在同区相邻隔层上错峰，相邻墨区不同时挥发。
    """

    cabinet = build_cabinet(zones=1, slots_per_zone=3)
    office = DryingOffice(cabinet, materials)
    plate_jia = seal_plate("plate-jia", {"sheet": "jia"})
    plate_yi = seal_plate("plate-yi", {"sheet": "yi"})
    intakes = [
        SheetIntake("纸甲", plate_jia, [Mark("m1", 1, 1, "ink_a", plate_revision=plate_jia.revision)]),
        SheetIntake("纸乙", plate_yi, [Mark("m1", 2, 2, "ink_a", plate_revision=plate_yi.revision)]),
    ]
    request = BatchRequest(
        batch_id="case-f",
        shift_id="shift-6",
        intakes=intakes,
        labor_available=0,  # 隔盘工时不足，强制走错峰
        labor_per_tray=1,
    )
    return office, request, full_evidence(["纸甲", "纸乙"])


CASES = {
    "case_a": case_a,
    "case_b": case_b,
    "case_c": case_c,
    "case_d": case_d,
    "case_e": case_e_simultaneous,
    "case_f": case_f_stagger_only,
}


def run_drying_acceptance(verbose: bool = True) -> dict[str, Any]:
    checks: list[dict[str, Any]] = []

    def say(msg: str) -> None:
        if verbose:
            print(msg)

    with tempfile.TemporaryDirectory(prefix="drying-acceptance-") as tmp:
        materials = build_materials()

        # 情形 A：两件等级二，可交；隐藏层与未锁笔迹不计。
        office_a, req_a, ev_a = case_a(materials)
        office_a.ledger = office_a.ledger.__class__(tmp)
        ruling_a = office_a.admit_batch(req_a, ev_a)
        assert ruling_a.admitted, ruling_a.reason_codes
        assert ruling_a.tier in {"tier1_ready"}
        evals_a = ruling_a.evaluations
        assert evals_a["纸甲"]["volatility_level"] == 2
        assert evals_a["纸乙"]["volatility_level"] == 2
        ignored_jia = {m["mark_id"]: m["ignore_reason"] for m in evals_a["纸甲"]["ignored_marks"]}
        assert ignored_jia == {"m-hidden": "hidden_layer", "m-dirty": "not_locked_into_plate"}
        assert all(p["mode"] == "partition_tray" for p in ruling_a.placements)
        assert len({p["zone_id"] for p in ruling_a.placements}) == 2  # 两条独立风道
        say(f"[ok] 情形A 可交：{ruling_a.tier}，独立风道={sorted({p['zone_id'] for p in ruling_a.placements})}")
        checks.append({"case": "a", "ok": True, "tier": ruling_a.tier, "mode": ruling_a.mode})

        # 旧阅样人按实图重算，结论一致。
        recheck = office_a.revalidate("纸甲", req_a.intakes[0].plate, req_a.intakes[0].marks)
        assert recheck.volatility_level == 2
        assert office_a.shift_sheets("shift-1")[0]["volatility_level"] == 2
        checks.append({"case": "a-revalidate", "ok": True, "level": recheck.volatility_level})

        # 情形 B：乙重新锁版后等级四，超单件上限三，整批拒收。
        office_b, req_b, ev_b = case_b(materials)
        office_b.ledger = office_b.ledger.__class__(tmp)
        ruling_b = office_b.admit_batch(req_b, ev_b)
        assert not ruling_b.admitted
        assert "item_cap_exceeded:纸乙" in ruling_b.reason_codes
        assert ruling_b.evaluations["纸乙"]["volatility_level"] == 4
        say(f"[ok] 情形B 拒收：{ruling_b.reason_codes}")
        checks.append({"case": "b", "ok": True, "rejected": ruling_b.reason_codes})

        # 情形 C：预约前移到干燥拍之前，不得提前出库。
        office_c, req_c, ev_c = case_c(materials)
        office_c.ledger = office_c.ledger.__class__(tmp)
        ruling_c = office_c.admit_batch(req_c, ev_c)
        assert not ruling_c.admitted
        assert "display_before_dry_quota:纸乙" in ruling_c.reason_codes
        assert ruling_c.release["sheets"]["纸乙"]["display_release_allowed"] is False
        say(f"[ok] 情形C 拒绝提前出库：{ruling_c.reason_codes}")
        checks.append({"case": "c", "ok": True, "rejected": ruling_c.reason_codes})

        # 情形 D：风道全断 + 凭据不全。
        office_d, req_d, ev_d = case_d(materials)
        office_d.ledger = office_d.ledger.__class__(tmp)
        ruling_d = office_d.admit_batch(req_d, ev_d)
        assert not ruling_d.admitted
        assert "unconnected_duct" in ruling_d.reason_codes
        assert "evidence_incomplete" in ruling_d.reason_codes
        say(f"[ok] 情形D 拒收：{ruling_d.reason_codes}")
        checks.append({"case": "d", "ok": True, "rejected": ruling_d.reason_codes})

        # 情形 E：必须同时干燥 -> 隔断整纸盘，同拍起停、独立记录。
        office_e, req_e, ev_e = case_e_simultaneous(materials)
        office_e.ledger = office_e.ledger.__class__(tmp)
        ruling_e = office_e.admit_batch(req_e, ev_e)
        assert ruling_e.admitted
        assert ruling_e.tier == "tier3_simultaneous"
        assert all(p["mode"] == "partition_tray" for p in ruling_e.placements)
        starts = {p["start_beat"] for p in ruling_e.placements}
        assert starts == {0}
        assert all(p["independent_record"] for p in ruling_e.placements)
        say(f"[ok] 情形E 同时干燥：{ruling_e.tier}，占 {[p['slots'] for p in ruling_e.placements]}")
        checks.append({"case": "e", "ok": True, "tier": ruling_e.tier})

        # 情形 F：隔盘工时不足 -> 开放架错峰，相邻墨区不同时挥发。
        office_f, req_f, ev_f = case_f_stagger_only(materials)
        office_f.ledger = office_f.ledger.__class__(tmp)
        ruling_f = office_f.admit_batch(req_f, ev_f)
        assert ruling_f.admitted
        assert ruling_f.mode == "open_stagger"
        assert ruling_f.tier in {"tier1_ready", "tier2_stagger"}
        # 错峰下两件的占用拍不重叠。
        intervals = [(p["start_beat"], p["end_beat"]) for p in ruling_f.placements]
        assert not (intervals[0][0] < intervals[1][1] and intervals[1][0] < intervals[0][1])
        say(f"[ok] 情形F 错峰：{ruling_f.tier}，拍位 {intervals}")
        checks.append({"case": "f", "ok": True, "tier": ruling_f.tier, "intervals": intervals})

        # 专业台展示前重查：合格凭据放行，缺凭据不放。
        last_receipt = office_e.ledger.list_receipts()[-1]
        custody_ok = office_e.verify_display_custody(last_receipt, ev_e)
        assert custody_ok["display_release_allowed"]
        custody_bad = office_e.verify_display_custody(
            last_receipt,
            {"纸甲": DryEvidence("纸甲", measured_dry=1, required_dry=3)},
        )
        assert not custody_bad["display_release_allowed"]
        checks.append({"case": "custody", "ok": True})
        say("[ok] 专业台保管状态重查：合格放行、缺量拦截")

    return {"ok": True, "checks": checks}


if __name__ == "__main__":
    result = run_drying_acceptance()
    print(f"PASS: {len(result['checks'])} drying acceptance checks")
