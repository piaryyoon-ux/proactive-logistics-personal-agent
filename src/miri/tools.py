"""Read-only tools. These are the only way the agent learns about the world.

Nothing here mutates anything: effects live in ``effects.py`` and are executed by
the pipeline only after the approval gate.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from langchain_core.tools import BaseTool, tool

from .schema import ToolCallRecord
from .world import World, hours_between, promised_deadline


@dataclass
class ToolLog:
    calls: list[ToolCallRecord] = field(default_factory=list)

    def add(self, tool_name: str, args: dict, result: Any, actor: str = "main", ok: bool = True) -> None:
        text = result if isinstance(result, str) else json.dumps(result, ensure_ascii=False)
        self.calls.append(
            ToolCallRecord(tool=tool_name, args=args, result_digest=digest(text), actor=actor, ok=ok)
        )

    def by_actor(self, actor: str) -> list[ToolCallRecord]:
        return [c for c in self.calls if c.actor == actor]


def digest(text: str, limit: int = 240) -> str:
    flat = " ".join(text.split())
    return flat if len(flat) <= limit else flat[: limit - 1] + "…"


def _json(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False)


def build_read_tools(world: World, log: ToolLog, now: datetime, actor: str = "main") -> list[BaseTool]:
    """Create the read tools bound to one run's world and clock."""

    def record(name: str, args: dict, payload: Any) -> str:
        log.add(name, args, payload, actor=actor)
        return _json(payload)

    @tool
    def search_mail(query: str) -> str:
        """메일을 검색한다. 셀러명, 스레드 ID, 주문번호로 찾을 수 있다. 읽기 전용."""
        payload = world.search_mail(query)
        return record("search_mail", {"query": query}, payload)

    @tool
    def read_mail_thread(thread_id: str) -> str:
        """메일 스레드 전체를 읽는다. 발신자·시각·본문, 우리가 이미 답했는지가 포함된다. 읽기 전용."""
        thread = world.thread(thread_id)
        if thread is None:
            return record("read_mail_thread", {"thread_id": thread_id}, {"error": "thread_not_found"})
        answered = world.answered_by_us(thread_id)
        last_customer = max(
            (m["at"] for m in thread["messages"] if m["role"] == "customer"), default=None
        )
        payload = {
            "thread_id": thread["thread_id"],
            "account_id": thread.get("account_id"),
            "subject": thread.get("subject"),
            "messages": thread["messages"],
            "answered_by_us": bool(answered) and (answered.get("at") or "") >= (last_customer or ""),
            "last_customer_at": last_customer,
        }
        return record("read_mail_thread", {"thread_id": thread_id}, payload)

    @tool
    def get_shipment(tracking_no: str) -> str:
        """운송장 하나의 상태·최종 스캔·도착 예정일과 약속 대비 지연 시간을 조회한다. 읽기 전용."""
        shipment = world.shipment(tracking_no)
        if shipment is None:
            return record("get_shipment", {"tracking_no": tracking_no}, {"error": "not_found"})
        deadline = promised_deadline(shipment)
        delay_hours = hours_between(now, deadline) if deadline else None
        payload = {
            **shipment,
            "delay_hours_past_promise": delay_hours,
            "is_open": shipment["status"] not in ("delivered",),
        }
        return record("get_shipment", {"tracking_no": tracking_no}, payload)

    @tool
    def get_contract(account_id: str) -> str:
        """셀러 계약 조건(응답 SLA, 보상 조항, 월 상한)을 조회한다. 읽기 전용."""
        contract = world.contract(account_id)
        if contract is None:
            return record("get_contract", {"account_id": account_id}, {"error": "not_found"})
        return record("get_contract", {"account_id": account_id}, contract)

    @tool
    def get_calendar(date: str) -> str:
        """해당 날짜(YYYY-MM-DD)의 일정과 이동 소요 시간을 조회한다. 읽기 전용."""
        return record("get_calendar", {"date": date}, world.calendar_on(date))

    @tool
    def list_subscriptions() -> str:
        """정기 결제 구독 목록과 다음 결제일·해지 기한을 조회한다. 읽기 전용."""
        return record("list_subscriptions", {}, world.subscriptions)

    @tool
    def get_previous_actions(account_id: str) -> str:
        """이 셀러에 대해 과거에 내가 이미 한 행동(발송·보류)을 조회한다. 읽기 전용."""
        return record("get_previous_actions", {"account_id": account_id}, world.previous_actions(account_id))

    return [
        search_mail,
        read_mail_thread,
        get_shipment,
        get_contract,
        get_calendar,
        list_subscriptions,
        get_previous_actions,
    ]


TOOL_DOCS = {
    "search_mail": "메일 검색(읽기)",
    "read_mail_thread": "스레드 원문 확인(읽기)",
    "get_shipment": "운송장 상태 조회(읽기)",
    "get_contract": "계약 조건 조회(읽기)",
    "get_calendar": "일정 조회(읽기)",
    "list_subscriptions": "구독 조회(읽기)",
    "get_previous_actions": "과거 행동 이력 조회(읽기)",
}
