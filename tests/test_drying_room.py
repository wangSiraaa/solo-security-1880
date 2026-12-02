from __future__ import annotations

from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from drying_room.cabinet import Cabinet, Reservation, Slot, VentilationZone  # noqa: E402
from drying_room.errors import (  # noqa: E402
    EvidenceIncomplete,
    SafetySpacingViolation,
)
from drying_room.ledger import DryEvidence, ShiftLedger  # noqa: E402
from drying_room.office import DryingOffice  # noqa: E402
from drying_room.provenance import LockedPlate, Mark, MaterialTable  # noqa: E402
from drying_room.scenarios import (  # noqa: E402
    build_materials,
    case_a,
    case_b,
    case_c,
    case_d,
    case_e_simultaneous,
    case_f_stagger_only,
    run_drying_acceptance,
)
from drying_room.simulation import CleanWaterSimulator, DryingPolicy  # noqa: E402


class ScenarioTests(unittest.TestCase):
    def setUp(self) -> None:
        self.materials = build_materials()

    def test_built_in_acceptance_narrative(self) -> None:
        result = run_drying_acceptance(verbose=False)
        self.assertTrue(result["ok"])
        self.assertGreaterEqual(len(result["checks"]), 7)

    def test_case_a_admitted_with_two_independent_ducts(self) -> None:
        office, request, evidence = case_a(self.materials)
        ruling = office.admit_batch(request, evidence, record=False)
        self.assertTrue(ruling.admitted, ruling.reason_codes)
        self.assertEqual(ruling.tier, "tier1_ready")
        self.assertEqual(ruling.mode, "partition_tray")
        zones = {p["zone_id"] for p in ruling.placements}
        self.assertEqual(len(zones), 2)
        for placement in ruling.placements:
            self.assertEqual(len(placement["slots"]), 2)  # 隔断占两个邻位
            self.assertTrue(placement["independent_record"])

    def test_case_a_ignores_hidden_and_unlocked_marks(self) -> None:
        office, request, evidence = case_a(self.materials)
        ruling = office.admit_batch(request, evidence, record=False)
        jia = ruling.evaluations["纸甲"]
        self.assertEqual(jia["volatility_level"], 2)
        self.assertEqual(jia["covered_cells"], [[1, 1]])
        reasons = {m["mark_id"]: m["ignore_reason"] for m in jia["ignored_marks"]}
        self.assertEqual(reasons["m-hidden"], "hidden_layer")
        self.assertEqual(reasons["m-dirty"], "not_locked_into_plate")

    def test_case_b_level_four_rejected_by_item_cap(self) -> None:
        office, request, evidence = case_b(self.materials)
        ruling = office.admit_batch(request, evidence, record=False)
        self.assertFalse(ruling.admitted)
        self.assertEqual(ruling.evaluations["纸乙"]["volatility_level"], 4)
        self.assertIn("item_cap_exceeded:纸乙", ruling.reason_codes)
        self.assertEqual(ruling.placements, [])

    def test_case_c_early_reservation_cannot_release_early(self) -> None:
        office, request, evidence = case_c(self.materials)
        ruling = office.admit_batch(request, evidence, record=False)
        self.assertFalse(ruling.admitted)
        self.assertIn("display_before_dry_quota:纸乙", ruling.reason_codes)
        self.assertFalse(ruling.release["sheets"]["纸乙"]["display_release_allowed"])

    def test_case_d_unconnected_duct_and_missing_evidence(self) -> None:
        office, request, evidence = case_d(self.materials)
        ruling = office.admit_batch(request, evidence, record=False)
        self.assertFalse(ruling.admitted)
        self.assertIn("unconnected_duct", ruling.reason_codes)
        self.assertIn("evidence_incomplete", ruling.reason_codes)

    def test_case_e_simultaneous_uses_partition_trays(self) -> None:
        office, request, evidence = case_e_simultaneous(self.materials)
        ruling = office.admit_batch(request, evidence, record=False)
        self.assertTrue(ruling.admitted)
        self.assertEqual(ruling.tier, "tier3_simultaneous")
        self.assertTrue(all(p["mode"] == "partition_tray" for p in ruling.placements))
        self.assertEqual({p["start_beat"] for p in ruling.placements}, {0})

    def test_case_f_stagger_never_overlaps_adjacent_wet_zones(self) -> None:
        office, request, evidence = case_f_stagger_only(self.materials)
        ruling = office.admit_batch(request, evidence, record=False)
        self.assertTrue(ruling.admitted)
        self.assertEqual(ruling.mode, "open_stagger")
        intervals = sorted((p["start_beat"], p["end_beat"]) for p in ruling.placements)
        self.assertLessEqual(intervals[0][1], intervals[1][0])


class ProvenanceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.materials = build_materials()
        self.plate = LockedPlate.seal("p1", 6, 4, {"v": 1})

    def test_revalidate_matches_actual_drawing(self) -> None:
        marks = [Mark("m1", 1, 1, "ink_a", plate_revision=self.plate.revision)]
        office = DryingOffice(
            Cabinet(
                [VentilationZone("Z0", 3)],
                [Slot("Z0-S0", "Z0", 0), Slot("Z0-S1", "Z0", 1)],
            ),
            self.materials,
        )
        recheck = office.revalidate("纸甲", self.plate, marks)
        self.assertEqual(recheck.volatility_level, 2)
        self.assertEqual(recheck.covered_cells, [[1, 1]])

    def test_safety_spacing_violation_raises(self) -> None:
        strict = MaterialTable.from_contributions({"ink_a": 2}, default_spacing=3)
        marks = [
            Mark("m1", 0, 0, "ink_a", plate_revision=self.plate.revision),
            Mark("m2", 1, 0, "ink_a", plate_revision=self.plate.revision),
        ]
        with self.assertRaises(SafetySpacingViolation):
            from drying_room.provenance import evaluate_sheet

            evaluate_sheet("纸甲", self.plate, marks, strict)

    def test_stale_revision_mark_is_not_counted(self) -> None:
        from drying_room.provenance import evaluate_sheet

        marks = [
            Mark("m1", 0, 0, "ink_a", plate_revision=self.plate.revision),
            Mark("m2", 1, 0, "ink_a", locked=False, plate_revision="older"),
        ]
        result = evaluate_sheet("纸甲", self.plate, marks, self.materials)
        self.assertEqual(result.volatility_level, 2)
        self.assertEqual(len(result.wet_impressions), 1)


class CabinetAndSimulationTests(unittest.TestCase):
    def test_zone_volatility_sums_against_cap(self) -> None:
        sim = CleanWaterSimulator(
            {"a": 2, "b": 2},
            {"Z0": 3},
            policy=DryingPolicy(zone_cap=3, item_cap=3, required_dry=2),
        )
        result = sim.run({0: {"Z0": ["a", "b"]}, 1: {"Z0": ["a", "b"]}})
        self.assertTrue(result["overflow"])  # 2+2=4 > 3
        self.assertEqual(result["loads"][0]["summed_volatility"], 4)

    def test_reservation_blocks_slot_but_does_not_dry(self) -> None:
        reservation = Reservation("r1", "Z0", "Z0-S0", 0, 2)
        cabinet = Cabinet(
            [VentilationZone("Z0", 3), VentilationZone("Z1", 3)],
            [
                Slot("Z0-S0", "Z0", 0), Slot("Z0-S1", "Z0", 1),
                Slot("Z1-S0", "Z1", 0), Slot("Z1-S1", "Z1", 1),
            ],
            reservations=[reservation],
        )
        self.assertFalse(cabinet.slot_free("Z0-S0", 0, 1))
        self.assertTrue(cabinet.slot_free("Z0-S1", 0, 1))

    def test_tray_needs_two_adjacent_free_slots(self) -> None:
        cabinet = Cabinet(
            [VentilationZone("Z0", 3)],
            [Slot("Z0-S0", "Z0", 0)],  # 只有一个位，放不下隔断盘
        )
        placements, reasons = cabinet.plan_trays(["纸甲"], {"纸甲": 2})
        self.assertIsNone(placements)
        self.assertTrue(reasons)

    def test_open_booking_is_routed_around_without_waiting(self) -> None:
        from drying_room.office import BatchRequest, SheetIntake
        from drying_room.provenance import evaluate_sheet

        materials = build_materials()
        reservation = Reservation("open-booking", "Z0", "Z0-S0", 0, 2)
        cabinet = Cabinet(
            [VentilationZone("Z0", 3), VentilationZone("Z1", 3)],
            [Slot(f"Z0-S{i}", "Z0", i) for i in range(4)]
            + [Slot(f"Z1-S{i}", "Z1", i) for i in range(4)],
            reservations=[reservation],
        )
        office = DryingOffice(cabinet, materials)
        p1 = LockedPlate.seal("p1", 6, 4, {"k": 1})
        p2 = LockedPlate.seal("p2", 6, 4, {"k": 2})
        request = BatchRequest(
            batch_id="booking",
            shift_id="s",
            labor_available=4,
            intakes=[
                SheetIntake("纸甲", p1, [Mark("m1", 1, 1, "ink_a", plate_revision=p1.revision)]),
                SheetIntake("纸乙", p2, [Mark("m1", 2, 2, "ink_a", plate_revision=p2.revision)]),
            ],
        )
        evidence = {
            "纸甲": DryEvidence("纸甲", 3, 3),
            "纸乙": DryEvidence("纸乙", 3, 3),
        }
        ruling = office.admit_batch(request, evidence, record=False)
        self.assertTrue(ruling.admitted)
        used_slots = {s for p in ruling.placements for s in p["slots"]}
        self.assertNotIn("Z0-S0", used_slots)  # 开场约保留
        self.assertTrue(all(p["start_beat"] == 0 for p in ruling.placements))  # 不空等
        # 溯源仍然只认锁版湿印。
        self.assertEqual(
            evaluate_sheet("纸甲", p1, request.intakes[0].marks, materials).volatility_level,
            2,
        )


class LedgerTests(unittest.TestCase):
    def test_persistence_and_custody_recheck(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ledger = ShiftLedger(tmp)
            from drying_room.ledger import ShiftReceipt

            receipt = ShiftReceipt(
                shift_id="s1",
                batch_id="b1",
                sheet_ids=["纸甲"],
                plate_revisions={"纸甲": "rev1"},
                volatility={"纸甲": 2},
                placements=[],
                mode="partition_tray",
                evidence={"纸甲": DryEvidence("纸甲", 3, 3).to_dict()},
                admitted=True,
                ruling={},
            )
            receipt_id = ledger.record(receipt)

            reopened = ShiftLedger(tmp)
            self.assertEqual(reopened.sheets_for_shift("s1")[0]["sheet_id"], "纸甲")
            custody = reopened.verify_custody(
                receipt_id, {"纸甲": DryEvidence("纸甲", 3, 3)}
            )
            self.assertTrue(custody["display_release_allowed"])

    def test_partial_evidence_fails_custody(self) -> None:
        ledger = ShiftLedger(None)
        from drying_room.ledger import ShiftReceipt

        receipt = ShiftReceipt(
            shift_id="s1",
            batch_id="b1",
            sheet_ids=["纸甲"],
            plate_revisions={"纸甲": "rev1"},
            volatility={"纸甲": 2},
            placements=[],
            mode="none",
            evidence={},
            admitted=False,
            ruling={},
        )
        receipt_id = ledger.record(receipt)
        custody = ledger.verify_custody(
            receipt_id, {"纸甲": DryEvidence("纸甲", 1, 3, complete=True)}
        )
        self.assertFalse(custody["display_release_allowed"])
        with self.assertRaises(EvidenceIncomplete):
            ledger.assert_evidence(DryEvidence("纸甲", 1, 3))


if __name__ == "__main__":
    unittest.main()
