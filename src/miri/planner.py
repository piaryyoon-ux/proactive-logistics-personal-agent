"""Deterministic stand-in for the LLM.

Hackathon judging needs a demo that replays identically on any machine, without
an API key. This model speaks the same protocol as an LLM would — plan a file,
delegate to the scout subagent, read its raw output, write a draft, then answer
with the JSON contract — but it decides from rules over the tool output it just
received.

Set ``MIRI_MODEL=openai:gpt-4.1-mini`` (or any provider Deep Agents supports) and
the identical graph runs with a real model instead; the guard, the approval gate
and the record format do not change.
"""

from __future__ import annotations

import json
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from . import artifacts, evidence, guard
from .profile import Profile
from .schema import Action, Decision, Event, Evidence


# --------------------------------------------------------------------- parsing
SCOUT_MARKER = "당신은 evidence-scout 서브에이전트입니다"


def parse_tool_json(text: str) -> Any:
    """Tool results are JSON; they may be objects or lists."""
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return extract_json(text)


def extract_json(text: str) -> dict[str, Any] | None:
    """Return the first JSON object found in text (tolerates prose around it)."""
    if not text:
        return None
    start = text.find("{")
    while start != -1:
        try:
            obj, _ = json.JSONDecoder().raw_decode(text[start:])
        except json.JSONDecodeError:
            start = text.find("{", start + 1)
            continue
        if isinstance(obj, dict):
            return obj
        start = text.find("{", start + 1)
    return None


def _last_human(messages: list[BaseMessage]) -> str:
    for message in reversed(messages):
        if isinstance(message, HumanMessage):
            return str(message.content)
    return ""


def event_from_text(text: str) -> dict[str, Any] | None:
    marker = "EVENT_JSON:"
    if marker in text:
        return extract_json(text.split(marker, 1)[1])
    return extract_json(text)


def policy_from_system(messages: list[BaseMessage]) -> dict[str, Any]:
    for message in messages:
        if isinstance(message, SystemMessage) and "POLICY_JSON:" in str(message.content):
            return extract_json(str(message.content).split("POLICY_JSON:", 1)[1]) or {}
    return {}


def tool_messages(messages: list[BaseMessage]) -> list[ToolMessage]:
    return [m for m in messages if isinstance(m, ToolMessage)]


# ---------------------------------------------------------------- scout plan
def scout_plan(event: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    kind = event["type"]
    payload = event.get("payload", {})
    if kind == "seller_mail":
        plan: list[tuple[str, dict[str, Any]]] = [
            ("read_mail_thread", {"thread_id": payload["thread_id"]})
        ]
        plan += [("get_shipment", {"tracking_no": t}) for t in payload.get("tracking_nos", [])]
        plan += [
            ("get_contract", {"account_id": payload.get("account_id")}),
            ("get_previous_actions", {"account_id": payload.get("account_id")}),
        ]
        return plan
    if kind == "shipment_exception":
        return [
            ("get_shipment", {"tracking_no": payload["tracking_no"]}),
            ("get_contract", {"account_id": payload.get("account_id")}),
            ("get_previous_actions", {"account_id": payload.get("account_id")}),
        ]
    if kind == "calendar_change":
        return [("get_calendar", {"date": str(payload["new_start"])[:10]})]
    if kind == "subscription_renewal":
        return [("list_subscriptions", {})]
    return []


def assemble_raw(th_messages: list[ToolMessage]) -> dict[str, Any]:
    raw: dict[str, Any] = {
        "mail": None,
        "shipments": [],
        "contract": None,
        "calendar": [],
        "subscriptions": [],
        "history": [],
    }
    for message in th_messages:
        payload = parse_tool_json(str(message.content))
        if payload is None:
            continue
        if message.name == "read_mail_thread":
            raw["mail"] = payload
        elif message.name == "get_shipment":
            raw["shipments"].append(payload)
        elif message.name == "get_contract":
            raw["contract"] = payload
        elif message.name == "get_calendar":
            raw["calendar"] = payload if isinstance(payload, list) else [payload]
        elif message.name == "list_subscriptions":
            raw["subscriptions"] = payload if isinstance(payload, list) else [payload]
        elif message.name == "get_previous_actions":
            raw["history"] = payload if isinstance(payload, list) else [payload]
    return raw


# ------------------------------------------------------------------ reasoning
def recommend(event: dict[str, Any], flags: dict[str, Any], policy: dict[str, Any]) -> str:
    if flags.get("already_answered"):
        return "silence"
    if event["type"] in ("seller_mail", "shipment_exception") and flags.get("all_resolved"):
        return "silence"
    requested = flags.get("requested_compensation_krw") or 0
    limit = (policy.get("autonomy") or {}).get("compensation_limit_krw", 300_000)
    if requested and requested > limit:
        return "hold"
    if (
        flags.get("open_shipments")
        or flags.get("calendar_conflict")
        or event["type"] == "subscription_renewal"
    ):
        return "act"
    return "silence"


def summarize(event: dict[str, Any], built: dict[str, Any]) -> str:
    flags = built["flags"]
    raw = built["raw"]
    account = (raw.get("contract") or {}).get("name") or event.get("payload", {}).get("account_id") or ""
    if event["type"] in ("seller_mail", "shipment_exception"):
        open_ids = flags.get("open_shipments") or []
        total = len(raw.get("shipments") or [])
        if not open_ids:
            return f"{account} 운송장 {total}건 모두 배송 완료. 새로 알릴 것이 없어 개입하지 않았습니다."
        detail = next(
            (s for s in raw.get("shipments", []) if s.get("tracking_no") == open_ids[0]), {}
        )
        return (
            f"{account} {total}건 중 {len(open_ids)}건 미완료. {open_ids[0]}은 "
            f"{detail.get('last_scan', {}).get('location')} '{detail.get('last_scan', {}).get('label')}' 상태로 "
            f"약속 대비 {flags.get('max_delay_hours')}시간 지연, 도착 예정 {detail.get('eta')}. "
            f"계약상 지연 크레딧 {flags.get('delay_credit_krw_per_case', 0):,}원/건 대상입니다."
        )
    if event["type"] == "calendar_change":
        slots = ", ".join(s["start"][11:16] for s in flags.get("suggested_slots") or [])
        return (
            f"{str(event['payload'].get('new_start'))[:16]} 로 옮겨진 일정이 "
            f"{', '.join(flags.get('conflicting_events') or []) or '기존 일정'}과 겹칩니다. "
            f"비어 있는 시간은 {slots} 입니다."
        )
    if event["type"] == "subscription_renewal":
        sub = next(iter(raw.get("subscriptions") or []), {})
        return (
            f"{sub.get('name')} {sub.get('amount_krw', 0):,}원이 D-{event['payload'].get('days_left')} 자동결제됩니다. "
            f"해지 기한은 {sub.get('cancel_by')}이고, 사용 기록은 '{sub.get('usage')}'입니다."
        )
    return "확인이 필요합니다."


# ----------------------------------------------------------------- the model
class OfflinePolicyModel(BaseChatModel):
    """Rule-following chat model with the same tool protocol as an LLM."""

    max_steps: int = 12

    @property
    def _llm_type(self) -> str:
        return "miri-offline-policy"

    def bind_tools(self, tools, **kwargs):  # noqa: ANN001 - LangChain protocol
        return self

    # LangChain may call this instead of _generate when streaming is requested.
    def _generate(self, messages: list[BaseMessage], stop=None, run_manager=None, **kwargs) -> ChatResult:
        system_text = str(messages[0].content) if messages and isinstance(messages[0], SystemMessage) else ""
        if SCOUT_MARKER in system_text:
            message = self._scout(messages)
        else:
            message = self._main(messages)
        return ChatResult(generations=[ChatGeneration(message=message)])

    # ------------------------------------------------------------- main agent
    def _main(self, messages: list[BaseMessage]) -> AIMessage:
        event = event_from_text(_last_human(messages)) or {}
        names = [m.name for m in tool_messages(messages)]
        event_id = event.get("event_id", "event")

        if "write_file" not in names:
            return _call(
                "write_file",
                {
                    "file_path": f"/plan/{event_id}.md",
                    "content": (
                        f"# {event_id} 처리 계획\n"
                        f"- 이벤트: {event.get('type')} / {event.get('source')}\n"
                        "1. evidence-scout에 맡겨 원문(스레드·운송장·계약·일정·이력)을 확인한다\n"
                        "2. 사실과 계약 근거를 대조해 개입 여부를 정한다\n"
                        "3. 필요하면 초안을 /drafts 에 쓴다. 발송은 사람 승인 뒤 파이프라인이 한다\n"
                    ),
                },
                "c1",
            )

        if "task" not in names:
            return _call(
                "task",
                {
                    "description": (
                        f"EVENT_JSON: {json.dumps(event, ensure_ascii=False)}\n"
                        "이 이벤트의 근거를 원문에서 확인해 raw로 보고해 주세요."
                    ),
                    "subagent_type": "evidence-scout",
                },
                "c2",
            )

        task_result = next((m for m in reversed(tool_messages(messages)) if m.name == "task"), None)
        scout_payload = extract_json(str(task_result.content)) if task_result else None
        if not scout_payload or "raw" not in scout_payload:
            return AIMessage(
                content=json.dumps(
                    {
                        "recommendation": "hold",
                        "summary": "근거 수집에 실패해 판단하지 않고 보류합니다.",
                        "raw": {},
                        "missing": ["evidence-scout 결과 없음"],
                    },
                    ensure_ascii=False,
                )
            )

        raw = scout_payload["raw"]
        event_model = Event(**event)
        built = evidence.build(event_model, raw)
        policy = policy_from_system(messages)
        recommendation = recommend(event, built["flags"], policy)

        if recommendation == "act" and names.count("write_file") < 2:
            profile = Profile(**_profile_stub(policy))
            draft = artifacts.compose(
                event_model,
                Evidence(**{k: built[k] for k in ("refs", "facts", "flags", "raw")}),
                profile,
                Decision(action=Action.ACT, reason_codes=[], severity="medium"),
            )
            return _call(
                "write_file",
                {
                    "file_path": f"/drafts/{event_id}.md",
                    "content": f"# {draft.title}\n\n{('제목: ' + draft.subject + chr(10) + chr(10)) if draft.subject else ''}{draft.body}\n",
                },
                "c3",
            )

        return AIMessage(
            content=json.dumps(
                {
                    "recommendation": recommendation,
                    "summary": summarize(event, built),
                    "raw": raw,
                    "missing": scout_payload.get("missing", []),
                },
                ensure_ascii=False,
            )
        )

    # ------------------------------------------------------------- subagent
    def _scout(self, messages: list[BaseMessage]) -> AIMessage:
        event = event_from_text(_last_human(messages)) or {}
        plan = scout_plan(event)
        done = tool_messages(messages)
        if len(done) < len(plan):
            name, args = plan[len(done)]
            return _call(name, args, f"s{len(done) + 1}")
        raw = assemble_raw(done)
        return AIMessage(content=json.dumps({"raw": raw, "missing": []}, ensure_ascii=False))


def _call(name: str, args: dict[str, Any], call_id: str) -> AIMessage:
    return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": call_id}])


def _profile_stub(policy: dict[str, Any]) -> dict[str, Any]:
    """Rebuild just enough profile for drafting (tone + signature), from POLICY_JSON."""
    return {
        "name": policy.get("name", "사용자"),
        "role": policy.get("role", ""),
        "preferences": {
            "tone": policy.get("tone", "concise_formal"),
            "signature": policy.get("signature", ""),
        },
        "autonomy": policy.get("autonomy", {}),
    }
