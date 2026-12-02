"""风干保护命令行：跑验收、查看某个情形的完整裁决。"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

from .errors import DryingError
from .scenarios import CASES, build_materials, run_drying_acceptance


def _print_json(value: Any) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True))


def cmd_selftest(args: argparse.Namespace) -> int:
    result = run_drying_acceptance(verbose=not args.quiet)
    if args.format == "json":
        _print_json(result)
    return 0 if result["ok"] else 1


def cmd_case(args: argparse.Namespace) -> int:
    builder = CASES[args.case_id]
    materials = build_materials()
    office, request, evidence = builder(materials)
    ruling = office.admit_batch(request, evidence, record=False)
    payload = ruling.to_dict()
    if args.format == "json":
        _print_json(payload)
    else:
        status = "可交" if payload["admitted"] else "拒收"
        print(f"情形 {args.case_id}: {status}（{payload['tier']}，方式={payload['mode']}）")
        if payload["reason_codes"]:
            print(f"原因码: {', '.join(payload['reason_codes'])}")
        for sid, detail in payload["evaluations"].items():
            print(f"  {sid}: 挥发等级={detail['volatility_level']}，盖湿格={detail['covered_cells']}")
            for ignored in detail["ignored_marks"]:
                print(f"    忽略 {ignored['mark_id']}: {ignored['ignore_reason']}")
        for placement in payload["placements"]:
            print(
                f"  占用 {placement['sheet_id']}: {placement['zone_id']} {placement['slots']} "
                f"拍 {placement['start_beat']}-{placement['end_beat']}（{placement['mode']}）"
            )
        if payload["simulation"]:
            for sid, sim in payload["simulation"]["sheets"].items():
                print(
                    f"  清水模拟 {sid}: 逐拍={sim['per_beat_evaporation']} "
                    f"实测={sim['measured_dry']}/{sim['required_dry']} 达标={sim['reaches_quota']}"
                )
        for sid, rel in payload["release"]["sheets"].items():
            print(
                f"  签放 {sid}: 最早展示拍={rel['earliest_display_beat']} "
                f"允许={rel['display_release_allowed']}"
            )
    return 0 if payload["admitted"] else 3


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m drying_room",
        description="印务档库离线风干件保护：锁版溯源、清水模拟与柜位排期。",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_test = sub.add_parser("selftest", aliases=["acceptance"], help="运行内置验收叙事")
    p_test.add_argument("--quiet", action="store_true")
    p_test.add_argument("--format", choices=["text", "json"], default="text")
    p_test.set_defaults(func=cmd_selftest)

    p_case = sub.add_parser("case", help="查看单个题面情形的完整裁决")
    p_case.add_argument("case_id", choices=sorted(CASES))
    p_case.add_argument("--format", choices=["text", "json"], default="text")
    p_case.set_defaults(func=cmd_case)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except DryingError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except KeyError as exc:
        print(f"error: 未知标识: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
