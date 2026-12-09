"""Turn raw tool output into facts, flags and citations.

The flags are the machine-checkable part: the guard reads them, so a wrong or
missing fact becomes a visible "hold" instead of a wrong action.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from .schema import Event

SLOT_HOURS = 2


def _parse(ts: str) -> datetime:
    return datetime.fromisoformat(ts)


def free_slots(day_events: list[dict], day: str, duration_hours: int = SLOT_HOURS,
               candidates: tuple[str, ...] = ("10:30", "13:00", "15:30", "17:00")) -> list[dict]:
    """Candidate slots that do not collide with anything already on that day."""
    busy = [(_parse(e["start"]), _parse(e["end"])) for e in day_events]
    out = []
    for hhmm in candidates:
        start = datetime.fromisoformat(f"{day}T{hhmm}:00+09:00")
        end = start + timedelta(hours=duration_hours)
        if any(start < b_end and b_start < end for b_start, b_end in busy):
            continue
        out.append({"start": start.isoformat(), "end": end.isoformat()})
    return out


def build(event: Event, raw: dict[str, Any]) -> dict[str, Any]:
    """Compose the evidence contract the agent returns and the guard consumes."""
    refs: list[dict] = []
    facts: list[str] = []
    flags: dict[str, Any] = {}

    contract = raw.get("contract") or {}
    account_name = contract.get("name") or event.payload.get("account_id") or "unknown"

    mail = raw.get("mail")
    if mail:
        refs.append({
            "kind": "mail",
            "id": mail["thread_id"],
            "summary": f"'{mail.get('subject')}' 메시지 {len(mail.get('messages', []))}건, "
                       f"마지막 발신 {mail.get('messages', [{}])[-1].get('from_name')}",
        })
        flags["already_answered"] = bool(mail.get("answered_by_us"))
        facts.append(
            f"스레드 {mail['thread_id']}({account_name}): 메시지 {len(mail.get('messages', []))}건, "
            f"우리 회신 {'있음' if mail.get('answered_by_us') else '없음'}"
        )

    shipments = [s for s in raw.get("shipments", []) if s]
    open_shipments = []
    max_delay = 0.0
    for shipment in shipments:
        refs.append({
            "kind": "shipment",
            "id": shipment["tracking_no"],
            "summary": f"{shipment['status']} / {shipment['last_scan']['label']} / ETA {shipment.get('eta')}",
        })
        facts.append(
            f"운송장 {shipment['tracking_no']}({shipment.get('order_id')}): {shipment['status']}, "
            f"최종 스캔 {shipment['last_scan']['at'][5:16]} {shipment['last_scan']['location']} "
            f"'{shipment['last_scan']['label']}', 약속 {shipment.get('promised_date')}"
        )
        is_open = shipment.get("is_open", shipment["status"] != "delivered")
        if is_open:
            open_shipments.append(shipment["tracking_no"])
            delay = shipment.get("delay_hours_past_promise") or 0
            max_delay = max(max_delay, float(delay))

    flags["open_shipments"] = open_shipments
    flags["all_resolved"] = bool(shipments) and not open_shipments
    flags["max_delay_hours"] = round(max_delay, 1)
    if shipments:
        facts.append(
            f"{len(shipments)}건 중 {len(open_shipments)}건 미완료"
            + (f", 최대 지연 {max_delay:.1f}시간" if max_delay > 0 else "")
        )

    if contract:
        refs.append({
            "kind": "contract",
            "id": contract["account_id"],
            "summary": f"{contract['name']} / {contract['tier']} / SLA {contract['sla_hours']}h / "
                       f"지연 크레딧 {contract['compensation']['delay_credit_krw_per_case']:,}원",
        })
        flags["sla_hours"] = contract.get("sla_hours")
        flags["contract_monthly_cap_krw"] = contract.get("compensation", {}).get("monthly_cap_krw")
        flags["delay_credit_krw_per_case"] = contract.get("compensation", {}).get("delay_credit_krw_per_case")
        facts.append(
            f"계약: SLA {contract.get('sla_hours')}시간, 지연 보상 {contract.get('compensation', {}).get('delay_credit_krw_per_case'):,}원/건, "
            f"월 상한 {contract.get('compensation', {}).get('monthly_cap_krw'):,}원 — {contract.get('compensation', {}).get('terms')}"
        )

    requested = event.payload.get("requested_compensation_krw")
    if requested is not None:
        flags["requested_compensation_krw"] = requested
        facts.append(f"셀러 요구 보상액: {requested:,}원 (계약 근거와 무관한 요구)")

    calendar = raw.get("calendar") or []
    if calendar:
        refs.append({
            "kind": "calendar",
            "id": event.payload.get("event_id", "calendar"),
            "summary": ", ".join(f"{e['title']} {e['start'][11:16]}-{e['end'][11:16]}" for e in calendar),
        })
        for entry in calendar:
            facts.append(
                f"일정 {entry['event_id']}: {entry['title']} {entry['start'][5:16]}~{entry['end'][11:16]} "
                f"@ {entry['location']} (참석 {', '.join(entry.get('attendees', []))})"
            )
        if event.type.value == "calendar_change":
            new_start = _parse(event.payload["new_start"])
            dur = 2
            new_end = new_start + timedelta(hours=dur)
            conflicts = [
                e for e in calendar
                if e["event_id"] != event.payload.get("event_id")
                and _parse(e["start"]) < new_end and new_start < _parse(e["end"])
            ]
            flags["calendar_conflict"] = bool(conflicts)
            flags["conflicting_events"] = [e["event_id"] for e in conflicts]
            if conflicts:
                facts.append("충돌: " + ", ".join(f"{e['title']}({e['start'][11:16]})" for e in conflicts))
            flags["suggested_slots"] = free_slots(
                [e for e in calendar if e["event_id"] != event.payload.get("event_id")],
                str(new_start)[:10],
            )
            facts.append("대안 후보: " + ", ".join(s["start"][11:16] for s in flags["suggested_slots"]))

    subscriptions = raw.get("subscriptions") or []
    for sub in subscriptions:
        refs.append({
            "kind": "subscription",
            "id": sub["sub_id"],
            "summary": f"{sub['name']} {sub['amount_krw']:,}원 {sub['cycle']} / 다음 결제 {sub['next_charge_at'][:10]}",
        })
        facts.append(
            f"구독 {sub['sub_id']} {sub['name']}: {sub['amount_krw']:,}원/{sub['cycle']}, "
            f"다음 결제 {sub['next_charge_at'][:10]}, 해지 기한 {sub['cancel_by']}, 사용 {sub['usage']}"
        )
        if sub["sub_id"] == event.payload.get("sub_id"):
            flags["renewal_days_left"] = event.payload.get("days_left")
            flags["cancel_by"] = sub.get("cancel_by")

    history = raw.get("history") or []
    for item in history:
        refs.append({
            "kind": "history",
            "id": item.get("run_id", "?"),
            "summary": f"{item.get('action')} @ {str(item.get('at'))[:16]} {item.get('reason_codes', '')}",
        })
    if history:
        flags["previous_actions"] = len(history)
        facts.append(f"이 셀러에 대한 과거 행동 {len(history)}건")

    return {"refs": refs, "facts": facts, "flags": flags, "raw": raw}
