"""Run one event or the whole demo plan and keep the artifacts a judge can read."""

from __future__ import annotations

import json
import os
import shutil
from datetime import datetime
from pathlib import Path

from .pipeline import Engine, build_offline_engine
from .profile import load_profile
from .schema import Event, RunRecord
from .world import World

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_WORLD = REPO_ROOT / "examples" / "world"
DEFAULT_PROFILE = REPO_ROOT / "config" / "profile.yaml"
DEFAULT_RUNS = REPO_ROOT / "var" / "runs"


def load_events(paths: list[Path]) -> list[Event]:
    return [Event(**json.loads(p.read_text(encoding="utf-8"))) for p in paths]


def load_index(runs_root: Path) -> list[dict]:
    path = runs_root / "index.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def save_index(runs_root: Path, engine: Engine) -> None:
    path = runs_root / "index.jsonl"
    path.write_text(
        "\n".join(json.dumps(entry, ensure_ascii=False) for entry in engine.index) + "\n",
        encoding="utf-8",
    )


def make_engine(world_root: Path | None = None, profile_path: Path | None = None,
                runs_root: Path | None = None, model: str | None = None,
                approver=None, fresh: bool = False) -> Engine:
    world_root = world_root or DEFAULT_WORLD
    runs_root = runs_root or DEFAULT_RUNS
    if fresh and runs_root.exists():
        shutil.rmtree(runs_root)
    runs_root.mkdir(parents=True, exist_ok=True)

    profile = load_profile(profile_path or DEFAULT_PROFILE)
    world = World.load(world_root)
    index = [] if fresh else load_index(runs_root)
    world.load_history(runs_root / "index.jsonl")

    if model:
        from .pipeline import Engine as _Engine  # noqa: F401  (keeps import cheap)

        return Engine(world=world, profile=profile, model=model, runs_root=runs_root,
                      index=index, approver=approver)
    return build_offline_engine(world, profile, runs_root, index, approver=approver)


def scripted_approver(plan: dict[str, dict], log: list[dict]):
    def approve(payload: dict, event: Event) -> dict:
        decision = plan.get(event.event_id) or {"decision": "rejected", "by": "demo", "note": "계획에 없음"}
        log.append({"event_id": event.event_id, **decision})
        return decision

    return approve


def run_event(event_path: Path, engine: Engine) -> RunRecord:
    event = Event(**json.loads(event_path.read_text(encoding="utf-8")))
    record = engine.run(event)
    save_index(engine.runs_root, engine)
    return record


def run_demo(plan_path: Path, events_dir: Path, engine: Engine, copy_to: Path | None = None) -> list[RunRecord]:
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    order = [item["event"] for item in plan["runs"]]
    approvals: dict[str, dict] = {}
    for item in plan["runs"]:
        if item.get("approval"):
            event_data = json.loads((events_dir / item["event"]).read_text(encoding="utf-8"))
            approvals[event_data["event_id"]] = item["approval"]

    log: list[dict] = []
    engine.approver = scripted_approver(approvals, log)

    records: list[RunRecord] = []
    for filename in order:
        path = events_dir / filename
        event = Event(**json.loads(path.read_text(encoding="utf-8")))
        records.append(engine.run(event))
        save_index(engine.runs_root, engine)

    write_summary(records, engine.runs_root / "SUMMARY.md", log)
    if copy_to:
        copy_to.mkdir(parents=True, exist_ok=True)
        for record in records:
            src = engine.runs_root / record.run_id
            dst = copy_to / record.run_id
            if dst.exists():
                shutil.rmtree(dst)
            shutil.copytree(src, dst)
        shutil.copy(engine.runs_root / "SUMMARY.md", copy_to / "SUMMARY.md")
    return records


def write_summary(records: list[RunRecord], path: Path, log: list[dict]) -> None:
    lines = [
        "# 핵심 실행 기록 (자동 생성)",
        "",
        f"- 생성: {datetime.now().astimezone().isoformat(timespec='seconds')}",
        f"- 실행 건수: {len(records)}",
        "",
        "| # | 이벤트 | 유형 | 판정 | 근거 | 승인 | 결과 |",
        "|---|---|---|---|---|---|---|",
    ]
    for i, record in enumerate(records, 1):
        summary = {
            "send_email": f"메일 발송 {record.result.message_id}",
            "create_task": "로컬 메모 생성",
            "propose_calendar_change": f"일정 변경 {record.result.message_id}",
        }.get(record.result.effect or "", record.result.effect or "")
        if not record.result.executed:
            if record.approval.decision == "rejected":
                summary = "보류 (승인 거절)"
            elif record.action.value == "hold":
                summary = "보류 (사람 판단)"
            else:
                summary = "없음"
        lines.append(
            f"| {i} | {record.event.event_id} | {record.event.type.value} | "
            f"**{record.action.value}** ({', '.join(record.reason_codes)}) | "
            f"{len(record.evidence)}건 | {record.approval.decision} | {summary} |"
        )
    lines += ["", "## 판정별 한 줄 요약", ""]
    for record in records:
        if record.action.value == "silence" and record.guard_notes:
            reason = record.guard_notes[0]
        else:
            reason = record.guard_notes[0] if record.guard_notes else (record.facts[0] if record.facts else "")
        lines.append(f"- **{record.run_id}** — {record.action.value.upper()}: {reason}")
    lines += ["", "## 승인 로그", ""]
    for item in log:
        lines.append(f"- {item['event_id']}: {item.get('decision')} by {item.get('by')} — {item.get('note')}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
