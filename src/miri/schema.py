"""Core data contracts for Miri.

Every stage of the pipeline exchanges these objects, and every run record is a
serialised subset of them, so the record can be read as evidence of what the
agent saw, what it decided, and what it actually did.
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field


class EventType(str, Enum):
    SELLER_MAIL = "seller_mail"
    SHIPMENT_EXCEPTION = "shipment_exception"
    CALENDAR_CHANGE = "calendar_change"
    SUBSCRIPTION_RENEWAL = "subscription_renewal"


class Event(BaseModel):
    """One thing that happened outside the agent and may deserve attention."""

    event_id: str
    type: EventType
    occurred_at: datetime
    source: str
    dedupe_key: str
    payload: dict[str, Any] = Field(default_factory=dict)

    def brief(self) -> str:
        return f"[{self.type.value}] {self.event_id} @ {self.occurred_at.isoformat()} ({self.source})"


class EvidenceRef(BaseModel):
    """A pointer to the original document the agent actually read."""

    kind: Literal["mail", "shipment", "contract", "calendar", "history", "subscription"]
    id: str
    summary: str


class ToolCallRecord(BaseModel):
    tool: str
    args: dict[str, Any]
    result_digest: str
    actor: str = "main"  # "main" or subagent name
    ok: bool = True


class Evidence(BaseModel):
    """Structured findings produced by the Deep Agents investigation."""

    refs: list[EvidenceRef] = Field(default_factory=list)
    facts: list[str] = Field(default_factory=list)
    flags: dict[str, Any] = Field(default_factory=dict)
    raw: dict[str, Any] = Field(default_factory=dict)


class Draft(BaseModel):
    kind: Literal["email_draft", "schedule_proposal", "escalation_note", "decision_memo"]
    title: str
    body: str
    to: str | None = None
    subject: str | None = None


class Action(str, Enum):
    ACT = "act"
    HOLD = "hold"
    SILENCE = "silence"


class Decision(BaseModel):
    action: Action
    reason_codes: list[str] = Field(default_factory=list)
    severity: Literal["low", "medium", "high"] = "low"
    requires_approval: bool = False
    effects: list[str] = Field(default_factory=list)
    agent_recommendation: str | None = None
    guard_notes: list[str] = Field(default_factory=list)


class Artifact(BaseModel):
    kind: str
    path: str  # relative to the run directory
    title: str


class Approval(BaseModel):
    required: bool
    decision: Literal["approved", "rejected", "pending", "not_required"] = "not_required"
    by: str | None = None
    at: datetime | None = None
    note: str | None = None


class Result(BaseModel):
    executed: bool = False
    effect: str | None = None
    channel: str | None = None
    message_id: str | None = None
    detail: str | None = None


class RunRecord(BaseModel):
    run_id: str
    event: Event
    decided_at: datetime
    action: Action
    reason_codes: list[str]
    severity: Literal["low", "medium", "high"]
    evidence: list[EvidenceRef]
    facts: list[str]
    tool_calls: list[ToolCallRecord]
    artifacts: list[Artifact] = Field(default_factory=list)
    approval: Approval = Field(default_factory=lambda: Approval(required=False))
    result: Result = Field(default_factory=Result)
    guard_notes: list[str] = Field(default_factory=list)
    agent_recommendation: str | None = None
    model: str = "offline-policy"
    trace_path: str | None = None

    def headline(self) -> str:
        return f"{self.run_id} {self.event.type.value} → {self.action.value.upper()} ({','.join(self.reason_codes)})"
