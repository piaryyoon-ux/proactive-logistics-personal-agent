"""Command line entry point.

    python -m miri demo                 # 6 sample events, reproducible records
    python -m miri run examples/events/E4-compensation-over-limit.json
    python -m miri run ... --approve | --reject --note "..."

Set MIRI_MODEL=openai:gpt-4.1-mini to run the same graph with a real LLM.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from .runner import DEFAULT_PROFILE, DEFAULT_RUNS, DEFAULT_WORLD, make_engine, run_demo, run_event

REPO_ROOT = Path(__file__).resolve().parents[2]


def _approver_from_args(args):
    if args.approve:
        return lambda payload, event: {"decision": "approved", "by": args.by, "note": args.note or "CLI 승인"}
    if args.reject:
        return lambda payload, event: {"decision": "rejected", "by": args.by, "note": args.note or "CLI 거절"}

    def interactive(payload: dict, event):
        print("\n=== 승인 요청 ===")
        print(f"이벤트: {event.event_id} / 효과: {payload.get('effects')}")
        print(f"제목: {payload.get('title')}")
        print(f"받는 사람: {payload.get('to')}")
        print("---\n" + str(payload.get("body"))[:1200] + "\n---")
        answer = input("승인하려면 a, 거절하려면 r (사유 입력 가능): ").strip()
        if answer.lower().startswith("a"):
            return {"decision": "approved", "by": args.by, "note": "대화형 승인"}
        note = input("거절 사유(선택): ").strip()
        return {"decision": "rejected", "by": args.by, "note": note or "대화형 거절"}

    return interactive


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="miri", description="미리 — 묻기 전에 알아차리는 물류 영업 에이전트")
    sub = parser.add_subparsers(dest="command", required=True)

    demo = sub.add_parser("demo", help="샘플 6건을 순서대로 실행하고 기록을 만든다")
    demo.add_argument("--plan", default=str(REPO_ROOT / "examples" / "demo_plan.json"))
    demo.add_argument("--events", default=str(REPO_ROOT / "examples" / "events"))
    demo.add_argument("--runs", default=str(DEFAULT_RUNS))
    demo.add_argument("--profile", default=str(DEFAULT_PROFILE))
    demo.add_argument("--world", default=str(DEFAULT_WORLD))
    demo.add_argument("--copy-to", default=None, help="예: examples/runs")
    demo.add_argument("--model", default=os.environ.get("MIRI_MODEL"))

    run = sub.add_parser("run", help="이벤트 하나를 실행한다")
    run.add_argument("event")
    run.add_argument("--runs", default=str(DEFAULT_RUNS))
    run.add_argument("--profile", default=str(DEFAULT_PROFILE))
    run.add_argument("--world", default=str(DEFAULT_WORLD))
    run.add_argument("--model", default=os.environ.get("MIRI_MODEL"))
    run.add_argument("--approve", action="store_true")
    run.add_argument("--reject", action="store_true")
    run.add_argument("--note", default=None)
    run.add_argument("--by", default="김도윤")

    args = parser.parse_args(argv)

    if args.command == "demo":
        engine = make_engine(Path(args.world), Path(args.profile), Path(args.runs),
                             model=args.model, fresh=True)
        records = run_demo(Path(args.plan), Path(args.events), engine,
                           copy_to=Path(args.copy_to) if args.copy_to else None)
        print(f"{len(records)}건 실행 완료 → {args.runs}")
        for record in records:
            print(" -", record.headline())
        return 0

    engine = make_engine(Path(args.world), Path(args.profile), Path(args.runs),
                         model=args.model, approver=_approver_from_args(args))
    record = run_event(Path(args.event), engine)
    print(json.dumps(record.model_dump(mode="json"), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
