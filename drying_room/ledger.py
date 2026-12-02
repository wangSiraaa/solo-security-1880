"""班次签收账本与实测干燥凭据。

两条硬规矩：

- **不得用预约替代实测**：预约只登记期望拍位，不产生任何干燥量；
  放行展示位必须核对逐件的实测凭据是否达到获准干燥量。
- **可重查**：旧阅样人按班次 + 纸面编号能查到本班真收的纸面、锁版修订、
  挥发等级、柜位与独立记录；专业台可在展示前重新核对保管状态。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import json
from typing import Any

from .errors import EvidenceIncomplete
from .simulation import canonical_hash


@dataclass
class DryEvidence:
    """一件纸的实测干燥凭据（清水模拟测量值，整数拍）。"""

    sheet_id: str
    measured_dry: int
    required_dry: int
    source: str = "clean_water_measurement"
    complete: bool = True

    def __post_init__(self) -> None:
        if self.measured_dry < 0 or self.required_dry < 0:
            raise ValueError("干燥量必须为非负整数")

    @property
    def reaches_quota(self) -> bool:
        return self.complete and self.measured_dry >= self.required_dry

    def to_dict(self) -> dict[str, Any]:
        return {
            "sheet_id": self.sheet_id,
            "measured_dry": self.measured_dry,
            "required_dry": self.required_dry,
            "source": self.source,
            "complete": self.complete,
            "reaches_quota": self.reaches_quota,
        }


@dataclass
class ShiftReceipt:
    """一个班次真收纸面的不可变签收记录。"""

    shift_id: str
    batch_id: str
    sheet_ids: list[str]
    plate_revisions: dict[str, str]
    volatility: dict[str, int]
    placements: list[dict[str, Any]]
    mode: str
    evidence: dict[str, dict[str, Any]]
    admitted: bool
    ruling: dict[str, Any]
    receipt_id: str = ""

    def seal(self) -> str:
        if not self.receipt_id:
            self.receipt_id = "rcpt_" + canonical_hash(
                {
                    "shift_id": self.shift_id,
                    "batch_id": self.batch_id,
                    "sheet_ids": self.sheet_ids,
                    "plate_revisions": self.plate_revisions,
                    "volatility": self.volatility,
                    "placements": self.placements,
                    "mode": self.mode,
                    "evidence": self.evidence,
                    "admitted": self.admitted,
                }
            )[:20]
        return self.receipt_id

    def to_dict(self) -> dict[str, Any]:
        return {
            "receipt_id": self.receipt_id,
            "shift_id": self.shift_id,
            "batch_id": self.batch_id,
            "sheet_ids": self.sheet_ids,
            "plate_revisions": self.plate_revisions,
            "volatility": self.volatility,
            "placements": self.placements,
            "mode": self.mode,
            "evidence": self.evidence,
            "admitted": self.admitted,
            "ruling": self.ruling,
        }


class ShiftLedger:
    """持久化到 JSON 目录的班次账本。"""

    def __init__(self, store_dir: str | Path | None = None):
        self.store_dir = Path(store_dir) if store_dir is not None else None
        self._receipts: dict[str, ShiftReceipt] = {}
        if self.store_dir is not None:
            (self.store_dir / "shifts").mkdir(parents=True, exist_ok=True)
            self._load()

    def _load(self) -> None:
        assert self.store_dir is not None
        for path in sorted((self.store_dir / "shifts").glob("*.json")):
            raw = json.loads(path.read_text(encoding="utf-8"))
            self._receipts[raw["receipt_id"]] = ShiftReceipt(
                shift_id=raw["shift_id"],
                batch_id=raw["batch_id"],
                sheet_ids=raw["sheet_ids"],
                plate_revisions=raw["plate_revisions"],
                volatility=raw["volatility"],
                placements=raw["placements"],
                mode=raw["mode"],
                evidence=raw["evidence"],
                admitted=raw["admitted"],
                ruling=raw["ruling"],
                receipt_id=raw["receipt_id"],
            )

    def record(self, receipt: ShiftReceipt) -> str:
        receipt.seal()
        self._receipts[receipt.receipt_id] = receipt
        if self.store_dir is not None:
            path = self.store_dir / "shifts" / f"{receipt.receipt_id}.json"
            tmp = path.with_suffix(".json.tmp")
            tmp.write_text(
                json.dumps(receipt.to_dict(), ensure_ascii=False, indent=2, sort_keys=True),
                encoding="utf-8",
            )
            tmp.replace(path)
        return receipt.receipt_id

    def get(self, receipt_id: str) -> dict[str, Any]:
        receipt = self._receipts.get(receipt_id)
        if receipt is None:
            raise KeyError(f"未知签收记录 {receipt_id!r}")
        return receipt.to_dict()

    def sheets_for_shift(self, shift_id: str) -> list[dict[str, Any]]:
        """旧阅样人：查这个班次真收的纸面（被拒收的批次也留痕）。"""

        out: list[dict[str, Any]] = []
        for receipt in self._receipts.values():
            if receipt.shift_id != shift_id:
                continue
            for sid in receipt.sheet_ids:
                out.append(
                    {
                        "sheet_id": sid,
                        "shift_id": shift_id,
                        "batch_id": receipt.batch_id,
                        "plate_revision": receipt.plate_revisions[sid],
                        "volatility_level": receipt.volatility[sid],
                        "admitted": receipt.admitted,
                        "mode": receipt.mode,
                        "receipt_id": receipt.receipt_id,
                    }
                )
        return out

    def verify_custody(self, receipt_id: str, evidence: dict[str, DryEvidence]) -> dict[str, Any]:
        """专业台：展示前重查实际保管状态与实测凭据。"""

        record = self._receipts[receipt_id]
        checks: dict[str, Any] = {}
        for sid in record.sheet_ids:
            item = evidence.get(sid)
            if item is None or not item.complete:
                checks[sid] = {"ok": False, "reason": "missing_or_partial_dry_evidence"}
                continue
            ok = item.measured_dry >= item.required_dry
            checks[sid] = {
                "ok": ok,
                "reason": "" if ok else "below_approved_dry_quota",
                **item.to_dict(),
            }
        all_ok = all(v["ok"] for v in checks.values())
        return {"receipt_id": receipt_id, "display_release_allowed": all_ok, "checks": checks}

    def assert_evidence(self, evidence: DryEvidence) -> None:
        if not evidence.reaches_quota:
            raise EvidenceIncomplete(
                evidence.sheet_id, evidence.measured_dry, evidence.required_dry
            )

    def list_receipts(self) -> list[str]:
        return sorted(self._receipts)
