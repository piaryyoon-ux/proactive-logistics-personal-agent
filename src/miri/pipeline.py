"""The pipeline: perceive → dedupe → investigate → judge → prepare → gate → execute → record.

Deep Agents does the investigating (node 3). Everything that decides whether the
user is bothered, or whether something leaves the house, is a plain node that can
be read and tested without a model.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, TypedDict

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from . import artifacts, effects, evidence, guard
from .agent import build_agent
from .planner import OfflinePolicyModel, extract_json
from .profile import Profile
from .schema import (
    Action,
    Approval,
    Artifact,
    Decision,
    Event,
    Evidence,
    EvidenceRef,
    Result,
    RunRecord,
)
from .tools import ToolLog, build_read_tools
from .world import World

Approver = Callable[[dict, Event], dict]


class PipelineState(TypedDict, total=False):
    event: dict
    run_id: str
    duplicate: dict | None
    agent_output: dict
    files: dict
    tool_calls: list
    evidence: dict
    decision: dict
    draft: dict | None
    artifacts: list
    approval: dict
    result: dict
    revised: dict | None
    error: str | None


@dataclass
class Engine:
    world: World
    profile: Profile
    model: Any
    runs_root: Path
    index: list[dict] = field(default_factory=list)
    approver: Approver | None = None
    trace_lines: list[dict] = field(default_factory=list)

    # ------------------------------------------------------------------ trace
    def trace(self, run_id: str, stage: str, **payload) -> None:
        self.trace_lines.append(
            {"ts": datetime.now().astimezone().isoformat(), "run_id": run_id, "stage": stage, **payload}
        )

    def run_dir(self, run_id: str) -> Path:
        path = self.runs_root / run_id
        (path / "artifacts").mkdir(parents=True, exist_ok=True)
        return path

    # ------------------------------------------------------------------ graph
    def build(self):
        graph = StateGraph(PipelineState)
        graph.add_node("dedupe", self.node_dedupe)
        graph.add_node("investigate", self.node_investigate)
        graph.add_node("judge", self.node_judge)
        graph.add_node("prepare", self.node_prepare)
        graph.add_node("gate", self.node_gate)
        graph.add_node("execute", self.node_execute)
        graph.add_node("revise", self.node_revise)
        graph.add_node("record", self.node_record)

        graph.add_edge(START, "dedupe")
        graph.add_conditional_edges(
            "dedupe", lambda s: "record" if s.get("duplicate") else "investigate",
            {"record": "record", "investigate": "investigate"},
        )
        graph.add_edge("investigate", "judge")
        graph.add_conditional_edges(
            "judge",
            lambda s: "record" if s["decision"]["action"] == "silence" else "prepare",
            {"record": "record", "prepare": "prepare"},
        )
        graph.add_edge("prepare", "gate")
        graph.add_conditional_edges(
            "gate",
            lambda s: (
                "revise"
                if s["approval"]["decision"] == "rejected" and s["event"]["type"] == "calendar_change"
                else ("execute" if s["approval"]["decision"] in ("approved", "not_required") else "record")
            ),
            {"revise": "revise", "execute": "execute", "record": "record"},
        )
        graph.add_edge("execute", "record")
        graph.add_edge("revise", "record")
        return graph.compile(checkpointer=MemorySaver())

    # ----------------------------------------------------------------- nodes
    def node_dedupe(self, state: PipelineState) -> dict:
        event = Event(**state["event"])
        run_id = state["run_id"]
        prior = next((h for h in self.index if h.get("dedupe_key") == event.dedupe_key), None)
        if prior:
            self.trace(run_id, "dedupe", result="duplicate", prior_run=prior.get("run_id"))
            return {
                "duplicate": prior,
                "evidence": {"refs": [], "facts": [], "flags": {}, "raw": {}},
                "decision": {
                    "action": "silence",
                    "reason_codes": ["DUPLICATE_EVENT"],
                    "severity": "low",
                    "requires_approval": False,
                    "effects": [],
                    "guard_notes": [f"같은 키({event.dedupe_key})를 이미 처리: {prior.get('run_id')} → {prior.get('action')}"],
                },
            }
        self.trace(run_id, "dedupe", result="new")

        # Same thread already answered and nothing open? Then the agent still
        # investigates, but the guard will find no new information.
        return {"duplicate": None}

    def node_investigate(self, state: PipelineState) -> dict:
        event = Event(**state["event"])
        run_id = state["run_id"]
        log = ToolLog()
        now = event.occurred_at
        main_tools = build_read_tools(self.world, log, now, actor="main")
        scout_tools = build_read_tools(self.world, log, now, actor="evidence-scout")
        agent = build_agent(self.model, main_tools, self.profile, scout_tools=scout_tools)

        prompt = (
            f"EVENT_JSON: {json.dumps(state['event'], ensure_ascii=False, default=str)}\n\n"
            f"지금은 {now.isoformat()} 입니다. 이 이벤트를 확인하고, 개입이 필요한지 판단에 필요한 근거만 모아 "
            f"JSON 계약대로 답하세요."
        )
        started = time.time()
        result = agent.invoke({"messages": [{"role": "user", "content": prompt}]})
        elapsed = round(time.time() - started, 2)

        messages = result.get("messages", [])
        final = next(
            (m for m in reversed(messages) if getattr(m, "type", "") == "ai" and str(m.content).strip()),
            None,
        )
        payload = extract_json(str(final.content)) if final else {}
        if payload is None:
            payload = {}

        for call in log.calls:
            self.trace(run_id, "tool_call", tool=call.tool, args=call.args, actor=call.actor,
                       digest=call.result_digest)
        self.trace(run_id, "agent_done", seconds=elapsed, recommendation=payload.get("recommendation"),
                   summary=payload.get("summary"), files=list((result.get("files") or {}).keys()))

        files = {path: meta.get("content", "") for path, meta in (result.get("files") or {}).items()}
        agent_dir = self.run_dir(run_id) / "agent_files"
        for path, content in files.items():
            target = agent_dir / path.lstrip("/")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")

        return {
            "agent_output": payload,
            "files": files,
            "tool_calls": [c.model_dump() for c in log.calls],
        }

    def node_judge(self, state: PipelineState) -> dict:
        event = Event(**state["event"])
        run_id = state["run_id"]
        payload = state.get("agent_output") or {}
        raw = payload.get("raw") or {}

        built = evidence.build(event, raw)
        built["facts"] = payload.get("facts") or built["facts"]
        if payload.get("missing"):
            built["facts"].append("확인하지 못한 것: " + ", ".join(payload["missing"]))

        auto_today = sum(
            1
            for entry in self.index
            if entry.get("action") == "act"
            and str(entry.get("at", ""))[:10] == event.occurred_at.date().isoformat()
        )
        decision = guard.judge(
            event,
            Evidence(**{k: built[k] for k in ("refs", "facts", "flags", "raw")}),
            self.profile,
            auto_actions_today=auto_today,
        )
        decision.agent_recommendation = payload.get("recommendation")
        off = self.offdays(event)
        if off:
            decision.guard_notes.extend(off)

        self.trace(run_id, "decision", action=decision.action.value, reasons=decision.reason_codes,
                   severity=decision.severity, requires_approval=decision.requires_approval,
                   agent_recommendation=payload.get("recommendation"), notes=decision.guard_notes)
        return {"evidence": built, "decision": decision.model_dump(mode="json")}

    def offdays(self, event: Event) -> list[str]:
        """Notes the guard adds for time-of-day, kept separate so it stays readable."""
        notes = []
        if self.profile.is_quiet_hours(event.occurred_at):
            notes.append("침묵 시간(21:30~06:00) — 알림은 아침 브리핑에 모아 전달")
        return notes

    def node_prepare(self, state: PipelineState) -> dict:
        event = Event(**state["event"])
        run_id = state["run_id"]
        decision = Decision(**state["decision"])
        built = state["evidence"]
        model_evidence = Evidence(**{k: built[k] for k in ("refs", "facts", "flags", "raw")})

        draft = artifacts.compose(event, model_evidence, self.profile, decision)
        if draft is None:
            return {"draft": None, "artifacts": []}

        directory = self.run_dir(run_id) / "artifacts"
        path = directory / f"{draft.kind}.md"
        header = f"# {draft.title}\n\n"
        if draft.subject:
            header += f"> 받는 사람: {draft.to or '-'} · 제목: {draft.subject}\n\n"
        path.write_text(header + draft.body + "\n", encoding="utf-8")

        record_draft = draft.model_dump()
        record_draft["chosen_start"] = (
            (state["evidence"].get("flags") or {}).get("suggested_slots") or [{}]
        )[0].get("start") if event.type.value == "calendar_change" else None
        self.trace(run_id, "artifact", artifact_kind=draft.kind, path=str(path.relative_to(self.runs_root.parent.parent)),
                   title=draft.title)
        return {
            "draft": record_draft,
            "artifacts": [Artifact(kind=draft.kind, path=f"artifacts/{draft.kind}.md", title=draft.title).model_dump()],
        }

    def node_gate(self, state: PipelineState) -> dict:
        event = Event(**state["event"])
        run_id = state["run_id"]
        decision = state["decision"]
        if not decision.get("requires_approval"):
            self.trace(run_id, "gate", required=False)
            return {"approval": {"required": False, "decision": "not_required"}}

        draft = state.get("draft") or {}
        answer = interrupt(
            {
                "run_id": run_id,
                "event_id": event.event_id,
                "effects": decision.get("effects", []),
                "reason_codes": decision.get("reason_codes", []),
                "title": draft.get("title"),
                "to": draft.get("to"),
                "subject": draft.get("subject"),
                "body": draft.get("body"),
            }
        )
        decision_label = answer.get("decision", "rejected") if isinstance(answer, dict) else "rejected"
        self.trace(run_id, "approval", decision=decision_label, by=(answer or {}).get("by"),
                   note=(answer or {}).get("note"))
        return {
            "approval": {
                "required": True,
                "decision": "approved" if decision_label == "approved" else "rejected",
                "by": (answer or {}).get("by"),
                "at": datetime.now().astimezone().isoformat(),
                "note": (answer or {}).get("note"),
            }
        }

    def node_execute(self, state: PipelineState) -> dict:
        event = Event(**state["event"])
        run_id = state["run_id"]
        decision = state["decision"]
        draft = state.get("draft") or {}
        result = Result(detail="실행할 외부 행동 없음" if not decision.get("effects") else None)
        for index, effect in enumerate(decision.get("effects", [])):
            if index == 0:
                result = Result()
            result = effects.execute(
                self.world, effect, run_id=run_id, event=event, draft=draft,
                approval_note=(state.get("approval") or {}).get("note"),
            )
        self.trace(run_id, "executed", executed=result.executed, effect=result.effect,
                   message_id=result.message_id)
        return {"result": result.model_dump()}

    def node_revise(self, state: PipelineState) -> dict:
        """A rejected proposal is not the end: redo it with what the user said."""
        event = Event(**state["event"])
        run_id = state["run_id"]
        built = state["evidence"]
        note = (state.get("approval") or {}).get("note") or ""
        match = re.search(r"(\d{1,2}):(\d{2})", note)
        chosen = f"{int(match.group(1)):02d}:{match.group(2)}" if match else None

        model_evidence = Evidence(**{k: built[k] for k in ("refs", "facts", "flags", "raw")})
        draft = artifacts.schedule_proposal(event, model_evidence, self.profile, chosen=chosen)
        path = self.run_dir(run_id) / "artifacts" / "schedule_proposal_revised.md"
        path.write_text(f"# {draft.title}\n\n> 받는 사람: {draft.to} · 제목: {draft.subject}\n\n{draft.body}\n",
                        encoding="utf-8")
        self.trace(run_id, "revised", chosen=chosen, path=str(path), note=note)
        return {
            "revised": {"chosen": chosen, "note": note, "path": "artifacts/schedule_proposal_revised.md",
                        "title": draft.title},
            "artifacts": (state.get("artifacts") or [])
            + [Artifact(kind="schedule_proposal_revised", path="artifacts/schedule_proposal_revised.md",
                        title=draft.title).model_dump()],
            "result": Result(executed=False, effect="propose_calendar_change",
                             detail="사용자가 거절 → 수정안 준비, 발송 보류").model_dump(),
        }

    def node_record(self, state: PipelineState) -> dict:
        event = Event(**state["event"])
        run_id = state["run_id"]
        decision = state["decision"]
        built = state.get("evidence") or {"refs": [], "facts": [], "flags": {}}
        approval = state.get("approval") or {"required": False, "decision": "not_required"}
        result = state.get("result") or Result().model_dump()

        run_dir = self.run_dir(run_id)
        trace_path = run_dir / "trace.jsonl"
        trace_path.write_text(
            "\n".join(
                json.dumps(line, ensure_ascii=False, default=str)
                for line in self.trace_lines
                if line.get("run_id") == run_id
            ) + "\n",
            encoding="utf-8",
        )

        record = RunRecord(
            run_id=run_id,
            event=event,
            decided_at=datetime.now().astimezone(),
            action=Action(decision["action"]),
            reason_codes=decision["reason_codes"],
            severity=decision["severity"],
            evidence=[EvidenceRef(**ref) for ref in built.get("refs", [])],
            facts=built.get("facts", []),
            tool_calls=state.get("tool_calls", []),
            artifacts=[Artifact(**a) for a in state.get("artifacts", [])],
            approval=Approval(
                required=bool(approval.get("required")),
                decision=approval.get("decision", "not_required"),
                by=approval.get("by"),
                at=approval.get("at"),
                note=approval.get("note"),
            ),
            result=Result(**result),
            guard_notes=decision.get("guard_notes", []),
            agent_recommendation=decision.get("agent_recommendation"),
            model=getattr(self.model, "model_name", None) or getattr(self.model, "_llm_type", "offline-policy"),
            trace_path=f"trace.jsonl",
        )
        (run_dir / "record.json").write_text(
            json.dumps(record.model_dump(mode="json"), ensure_ascii=False, indent=2), encoding="utf-8"
        )
        (run_dir / "world_after.json").write_text(
            json.dumps(self.world.snapshot(), ensure_ascii=False, indent=2), encoding="utf-8"
        )

        self.index.append(
            {
                "run_id": run_id,
                "event_id": event.event_id,
                "dedupe_key": event.dedupe_key,
                "account_id": event.payload.get("account_id"),
                "action": record.action.value,
                "reason_codes": record.reason_codes,
                "at": record.decided_at.isoformat(),
                "artifacts": [a.path for a in record.artifacts],
            }
        )
        self.trace(run_id, "record_written", path=str(run_dir / "record.json"), action=record.action.value)
        return {}

    # --------------------------------------------------------------- running
    def run(self, event: Event, run_id: str | None = None) -> RunRecord:
        run_id = run_id or f"{event.event_id.lower()}-{event.occurred_at.strftime('%m%d%H%M')}"
        self.trace(run_id, "event_in", event=event.model_dump(mode="json"))
        graph = self.build()
        config = {"configurable": {"thread_id": run_id}}
        state = graph.invoke(
            {"event": event.model_dump(mode="json"), "run_id": run_id},
            config,
        )
        while "__interrupt__" in state and state["__interrupt__"]:
            payload = state["__interrupt__"][0].value
            answer = self.approver(payload, event) if self.approver else {"decision": "rejected", "by": "default"}
            state = graph.invoke(Command(resume=answer), config)

        record_path = self.run_dir(run_id) / "record.json"
        return RunRecord(**json.loads(record_path.read_text(encoding="utf-8")))


def build_offline_engine(world: World, profile: Profile, runs_root: Path, index: list[dict],
                         approver: Approver | None = None) -> Engine:
    return Engine(world=world, profile=profile, model=OfflinePolicyModel(), runs_root=runs_root,
                  index=index, approver=approver)
