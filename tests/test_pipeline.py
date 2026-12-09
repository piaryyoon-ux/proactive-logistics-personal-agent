"""End-to-end: the sample events must produce the six records the proposal claims."""

import json

from conftest import REPO, load_event


def test_six_events_produce_six_distinct_decisions(make_engine):
    from miri.runner import run_demo

    engine = make_engine()
    records = run_demo(REPO / "examples" / "demo_plan.json", REPO / "examples" / "events", engine)
    by_id = {r.event.event_id: r for r in records}

    assert by_id["E1-2610"].action.value == "act"
    assert by_id["E1-2610"].approval.decision == "approved"
    assert by_id["E1-2610"].result.executed is True
    assert by_id["E1-2610"].result.effect == "send_email"

    assert by_id["E2-2612"].action.value == "silence"
    assert by_id["E2-2612"].reason_codes == ["DUPLICATE_EVENT"]

    assert by_id["E3-2620"].action.value == "silence"
    assert by_id["E3-2620"].reason_codes == ["ALREADY_RESOLVED"]

    assert by_id["E4-2618"].action.value == "hold"
    assert "OVER_AUTONOMY_LIMIT" in by_id["E4-2618"].reason_codes
    assert by_id["E4-2618"].result.executed is False

    assert by_id["E5-2615"].action.value == "act"
    assert by_id["E5-2615"].approval.decision == "rejected"
    assert by_id["E5-2615"].result.executed is False
    assert any(a.kind == "schedule_proposal_revised" for a in by_id["E5-2615"].artifacts)

    assert by_id["E6-2624"].action.value == "act"
    assert by_id["E6-2624"].approval.decision == "not_required"
    assert by_id["E6-2624"].result.executed is True


def test_only_the_approved_mail_left_the_house(make_engine):
    from miri.runner import run_demo

    engine = make_engine()
    run_demo(REPO / "examples" / "demo_plan.json", REPO / "examples" / "events", engine)
    assert len(engine.world.sent) == 1
    assert engine.world.sent[0]["subject"].startswith("[O-NE] 리빙몰")


def test_run_writes_trace_record_and_artifacts(make_engine):
    engine = make_engine(approver=lambda payload, event: {"decision": "approved", "by": "test"})
    record = engine.run(load_event("E1-seller-mail-delay.json"), run_id="test-e1")
    run_dir = engine.runs_root / "test-e1"
    for name in ("record.json", "trace.jsonl", "world_after.json"):
        assert (run_dir / name).exists(), name
    assert (run_dir / "artifacts" / "email_draft.md").read_text(encoding="utf-8").strip()
    assert (run_dir / "agent_files" / "drafts" / "E1-2610.md").exists()  # Deep Agents 초안 파일

    trace = [json.loads(line) for line in (run_dir / "trace.jsonl").read_text().splitlines()]
    stages = [line["stage"] for line in trace]
    for stage in ("event_in", "dedupe", "tool_call", "agent_done", "decision", "artifact", "approval", "executed"):
        assert stage in stages, stage
    assert any(line.get("actor") == "evidence-scout" for line in trace if line["stage"] == "tool_call")
    assert not (record.evidence == [])


def test_same_event_twice_is_deduplicated(make_engine):
    engine = make_engine()
    first = engine.run(load_event("E1-seller-mail-delay.json"))
    second = engine.run(load_event("E1-seller-mail-delay.json"), run_id="second")
    assert first.action.value == "act"
    assert second.action.value == "silence"
    assert second.reason_codes == ["DUPLICATE_EVENT"]


def test_rejection_blocks_the_effect(make_engine):
    engine = make_engine(approver=lambda payload, event: {"decision": "rejected", "by": "test", "note": "보내지 마"})
    record = engine.run(load_event("E1-seller-mail-delay.json"))
    assert record.approval.decision == "rejected"
    assert record.result.executed is False
    assert engine.world.sent == []


def test_approval_gate_payload_contains_what_the_human_needs(make_engine):
    captured = {}

    def approver(payload, event):
        captured.update(payload)
        return {"decision": "approved", "by": "test"}

    engine = make_engine(approver=approver)
    engine.run(load_event("E1-seller-mail-delay.json"))
    assert captured["to"].endswith("@livingmall.example")
    assert "TRK-8801" in captured["body"]
    assert captured["effects"] == ["send_email"]
    assert captured["reason_codes"]
