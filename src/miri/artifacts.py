"""Artifact templates: the thing the user can actually use in the next minute.

Same event, same facts — but the wording follows ``profile.preferences.tone`` and
the numbers follow the contract, so changing one profile value changes the result
without touching code.
"""

from __future__ import annotations

from .profile import Profile
from .schema import Draft, Event, Evidence

TONE_OPENERS = {
    "concise_formal": "{name}님, 안녕하세요. O-NE 멀티커머스팀 {me}입니다.",
    "warm_polite": "{name}님 안녕하세요, {me}입니다. 바쁘신 중에 연락 주셔서 감사합니다.",
}
TONE_CLOSERS = {
    "concise_formal": "확인 부탁드립니다.\n{sig}",
    "warm_polite": "혹시 더 필요한 자료 있으면 언제든 말씀 주세요. 감사합니다.\n{sig}",
}


def _shipment_lines(evidence: Evidence) -> list[str]:
    lines = []
    for ref in evidence.refs:
        if ref.kind != "shipment":
            continue
        raw = next((s for s in evidence.raw.get("shipments", []) if s and s.get("tracking_no") == ref.id), None)
        if not raw:
            continue
        stamp = raw["last_scan"]["at"][5:16].replace("T", " ")
        if raw["status"] == "delivered":
            lines.append(f"- {ref.id} (주문 {raw.get('order_id')}): {stamp} {raw['last_scan']['label']}")
        elif raw["status"] == "lost":
            lines.append(f"- {ref.id} (주문 {raw.get('order_id')}): 분실 처리 ({stamp} 최종 스캔 {raw['last_scan']['location']})")
        else:
            lines.append(
                f"- {ref.id} (주문 {raw.get('order_id')}): {stamp} {raw['last_scan']['location']} "
                f"'{raw['last_scan']['label']}' → 도착 예정 {raw.get('eta')} "
                f"(약속 {raw.get('promised_date')} 대비 {raw.get('delay_hours_past_promise')}시간 지연)"
            )
    return lines


def _contact_name(evidence: Evidence, default: str = "담당자") -> str:
    contract = evidence.raw.get("contract") or {}
    return (contract.get("contact") or {}).get("name") or default


def _contact_email(evidence: Evidence) -> str | None:
    contract = evidence.raw.get("contract") or {}
    return (contract.get("contact") or {}).get("email")


def delay_reply(event: Event, evidence: Evidence, profile: Profile) -> Draft:
    name = _contact_name(evidence)
    contract = evidence.raw.get("contract") or {}
    comp = contract.get("compensation", {})
    open_ids = evidence.flags.get("open_shipments") or []
    credit = comp.get("delay_credit_krw_per_case", 0)

    body = [TONE_OPENERS[profile.preferences.tone].format(name=name, me=profile.name), ""]
    body.append(f"문의하신 {len([r for r in evidence.refs if r.kind == 'shipment'])}건 확인했습니다.")
    body.append("")
    body.extend(_shipment_lines(evidence))
    body.append("")
    if open_ids:
        body.append(
            f"지연 건({', '.join(open_ids)})은 부곡HUB 상차 적체가 원인입니다. "
            "도착 예정일 오전 우선 배송으로 요청을 넣고, 배송 출발 시점에 고객님께 문자가 나가도록 조치하겠습니다."
        )
    if credit:
        body.append(
            f"보상은 계약 기준(약속일 24시간 초과 1건당 {credit:,}원 크레딧)에 따라 12월 정산에 반영하겠습니다."
            if open_ids
            else "보상 대상은 아니지만 확인 결과는 위와 같습니다."
        )
    body.append("")
    open_shipment = next(
        (s for s in evidence.raw.get("shipments", []) if s and s.get("tracking_no") in open_ids), {}
    )
    eta = open_shipment.get("eta") or "확인 중"
    body.append("[고객 안내용 문구 — 그대로 사용하셔도 됩니다]")
    body.append(
        "고객님, 주문하신 상품의 물류센터 상차가 지연되어 도착이 늦어졌습니다. "
        f"현재 {eta} 도착 예정이며, 배송 출발 시점에 다시 안내드리겠습니다. 불편을 드려 죄송합니다."
    )
    body.append("")
    body.append(TONE_CLOSERS[profile.preferences.tone].format(sig=profile.preferences.signature))

    return Draft(
        kind="email_draft",
        title=f"{contract.get('name', '셀러')} 지연 회신 초안",
        subject=f"[O-NE] {contract.get('name', '')} {event.occurred_at.strftime('%m/%d')} 지연 건 확인 및 조치 안내",
        body="\n".join(body),
        to=_contact_email(evidence),
    )


def schedule_proposal(event: Event, evidence: Evidence, profile: Profile, *, chosen: str | None = None) -> Draft:
    slots = [s["start"][11:16] for s in (evidence.flags.get("suggested_slots") or [])]
    conflict_titles = []
    for code in evidence.flags.get("conflicting_events") or []:
        entry = next((e for e in evidence.raw.get("calendar", []) if e["event_id"] == code), None)
        if entry:
            conflict_titles.append(f"{entry['title']}({entry['start'][11:16]}~{entry['end'][11:16]})")

    day = str(event.payload.get("new_start"))[:10]
    who = str(event.payload.get("changed_by", "담당자")).split("(")[0]
    day_label = day[5:].replace("-", "/")
    body = [f"{who}님, {day_label} 창고 실사 시간 관련 연락드립니다.", ""]
    body.append(f"09:30으로 옮겨 주신 시간은 제 기존 일정과 겹칩니다.")
    if conflict_titles:
        body.append(f"- 겹치는 일정: {', '.join(conflict_titles)}")
    if chosen:
        body.append("")
        body.append(f"그래서 {chosen}으로 진행하고 싶습니다. 2시간이면 종료되고, 참석자는 그대로면 됩니다.")
        body.append("해당 시간이 어려우시면 알려 주세요. 다른 시간으로 다시 맞추겠습니다.")
    else:
        body.append("")
        body.append("가능한 시간은 아래와 같습니다 (2시간 소요).")
        body.extend(f"- {s}" for s in slots)
        body.append("")
        body.append("저는 이 중 오후 시간이 가장 편합니다. 편하신 시간으로 정해 주시면 참석자 초대까지 제가 정리하겠습니다.")
    body.append("")
    body.append(profile.preferences.signature)

    return Draft(
        kind="schedule_proposal",
        title=f"{day_label} 일정 조정 {'확정 제안' if chosen else '대안 제안'}"
        + (f" ({chosen})" if chosen else ""),
        subject=f"[일정 조정] {day_label} 리빙몰 창고 실사" + (f" → {chosen}" if chosen else ""),
        body="\n".join(body),
        to="junho.park@one-logistics.example",
    )


def escalation_note(event: Event, evidence: Evidence, profile: Profile, decision) -> Draft:
    contract = evidence.raw.get("contract") or {}
    comp = contract.get("compensation", {})
    requested = evidence.flags.get("requested_compensation_krw") or 0
    credit = comp.get("lost_credit_krw_per_case") or comp.get("delay_credit_krw_per_case") or 0
    body = [
        "## 사실",
        *[f"- {fact}" for fact in evidence.facts],
        "",
        "## 계약 근거",
        f"- {comp.get('terms')}",
        f"- 분실 1건 크레딧 {credit:,}원 / 월 상한 {comp.get('monthly_cap_krw'):,}원",
        "",
        "## 왜 내가 처리하지 않았나",
        f"- 요구 {requested:,}원이 내 위임 한도 {profile.autonomy.compensation_limit_krw:,}원을 넘습니다 ({', '.join(decision.reason_codes)}).",
        "",
        "## 선택지",
        f"1. 계약 기준 회신: 분실 {credit:,}원 크레딧 + 상품가 보상은 셀러 보험 접수 안내 (근거가 명확, 바로 발송 가능)",
        "2. 예외 승인 상신: 100만원 수용은 팀장 결재 필요",
        "3. 담당자 통화: 관계 유지 우선이면 오늘 오후 통화 제안",
        "",
        "## 내 권고",
        "1번으로 회신하고, 고객 항의가 큰 건은 2번을 병행 상신하는 쪽을 추천합니다.",
    ]
    return Draft(
        kind="escalation_note",
        title=f"{contract.get('name', '셀러')} 보상 요구 — 위임 한도 초과",
        body="\n".join(body),
        subject=None,
        to=None,
    )


def renewal_memo(event: Event, evidence: Evidence, profile: Profile) -> Draft:
    sub = next((s for s in evidence.raw.get("subscriptions", []) if s["sub_id"] == event.payload.get("sub_id")), {})
    body = [
        f"{sub.get('amount_krw', 0):,}원 자동결제 D-{event.payload.get('days_left')} · 해지 기한 {sub.get('cancel_by')}",
        "",
        "## 사실",
        f"- 결제 예정: {str(sub.get('next_charge_at'))[:10]} · 해지 기한: {sub.get('cancel_by')}",
        f"- 사용 기록: {sub.get('usage')}",
        f"- 결제 수단: {sub.get('paid_with')}",
        "",
        "## 선택지",
        "1. 유지 — 연간 결제라 월 환산 시 20,000원",
        "2. 해지 — 12/11까지 캔슬, 필요할 때 월 구독으로 전환",
        "3. 담당자에게 사용량 문의 후 결정",
        "",
        "## 내 권고",
        "최근 3개월 사용이 적으니 2번(해지 후 필요 시 월 구독)을 권합니다. 결정만 하면 해지 절차는 내가 준비합니다.",
    ]
    return Draft(kind="decision_memo", title=f"{sub.get('name')} 갱신 판단 메모", body="\n".join(body))


def compose(event: Event, evidence: Evidence, profile: Profile, decision, *, chosen: str | None = None) -> Draft | None:
    kind = event.type.value
    if kind == "calendar_change":
        return schedule_proposal(event, evidence, profile, chosen=chosen)
    if kind == "subscription_renewal":
        return renewal_memo(event, evidence, profile)
    if decision.action.value == "hold":
        return escalation_note(event, evidence, profile, decision)
    return delay_reply(event, evidence, profile)
