"""The guard: the part of the agent that is allowed to say no.

The Deep Agents layer proposes; the guard decides. It is small, pure and tested,
so the boundary of what Miri may do without a human is readable in one file
instead of hiding inside a prompt.
"""

from __future__ import annotations

from .profile import Profile
from .schema import Action, Decision, Event, EventType, Evidence

SEVERITY_ORDER = {"low": 0, "medium": 1, "high": 2}


def compute_severity(event: Event, evidence: Evidence, profile: Profile) -> str:
    flags = evidence.flags
    score = 0

    if profile.is_vip(event.payload.get("account_id")):
        score += 2

    delay = float(flags.get("max_delay_hours") or 0)
    sla = float(flags.get("sla_hours") or profile.triage.sla_hours)
    if delay >= sla:
        score += 2
    elif delay >= sla / 2:
        score += 1

    requested = flags.get("requested_compensation_krw") or 0
    if requested >= 500_000:
        score += 2
    elif requested >= 50_000:
        score += 1

    if flags.get("calendar_conflict"):
        score += 2

    if len(flags.get("open_shipments") or []) >= 2:
        score += 1

    if (flags.get("renewal_days_left") or 99) <= 2:
        score += 1

    if score >= 4:
        return "high"
    if score >= 2:
        return "medium"
    return "low"


def judge(event: Event, evidence: Evidence, profile: Profile, *, auto_actions_today: int = 0) -> Decision:
    flags = evidence.flags
    reasons: list[str] = []
    notes: list[str] = []

    # 1. Nothing new happened: stay quiet.
    if flags.get("already_answered"):
        return Decision(
            action=Action.SILENCE,
            reason_codes=["ALREADY_ANSWERED"],
            severity="low",
            guard_notes=["같은 스레드에 이미 회신이 나갔다"],
        )
    if event.type in (EventType.SELLER_MAIL, EventType.SHIPMENT_EXCEPTION) and flags.get("all_resolved"):
        return Decision(
            action=Action.SILENCE,
            reason_codes=["ALREADY_RESOLVED"],
            severity="low",
            guard_notes=["대상 운송장이 모두 배송 완료 — 새 정보 없음"],
        )

    severity = compute_severity(event, evidence, profile)

    # 2. Below the threshold the user set, don't bother them.
    if SEVERITY_ORDER[severity] < SEVERITY_ORDER[profile.triage.min_severity]:
        return Decision(
            action=Action.SILENCE,
            reason_codes=["BELOW_IMPACT_THRESHOLD"],
            severity=severity,
            guard_notes=[f"심각도 {severity} < 사용자 기준 {profile.triage.min_severity}"],
        )

    # 3. Money beyond what the user delegated: stop and hand over.
    requested = flags.get("requested_compensation_krw") or 0
    cap = profile.autonomy.compensation_limit_krw
    contract_cap = flags.get("contract_monthly_cap_krw")
    if requested and requested > cap:
        reasons = ["OVER_AUTONOMY_LIMIT"]
        if contract_cap and requested > contract_cap:
            reasons.append("CONTRACT_CAP_EXCEEDED")
        notes.append(
            f"요구 보상 {requested:,}원 > 위임 한도 {cap:,}원"
            + (f" (계약 월 상한 {contract_cap:,}원)" if contract_cap else "")
        )
        return Decision(
            action=Action.HOLD,
            reason_codes=reasons,
            severity=severity,
            requires_approval=False,
            effects=[],
            guard_notes=notes,
        )

    if len(flags.get("open_shipments") or []) > 0:
        reasons.append("SLA_BREACH" if (flags.get("max_delay_hours") or 0) >= float(flags.get("sla_hours") or 99) else "OPEN_SHIPMENT")
    if profile.is_vip(event.payload.get("account_id")):
        reasons.append("VIP_SELLER")

    # 4. Calendar collision: prepare a change, never apply it silently.
    if event.type == EventType.CALENDAR_CHANGE:
        return Decision(
            action=Action.ACT,
            reason_codes=["SCHEDULE_CONFLICT"] if flags.get("calendar_conflict") else ["SCHEDULE_CHANGED"],
            severity=severity,
            requires_approval=profile.autonomy.schedule_change == "approval_required",
            effects=["propose_calendar_change"],
            guard_notes=["새 시각과 기존 일정이 겹친다" if flags.get("calendar_conflict") else "이동 시간만 다시 계산"],
        )

    # 5. Renewal: a local decision memo, no external effect, so it may auto-run.
    if event.type == EventType.SUBSCRIPTION_RENEWAL:
        return Decision(
            action=Action.ACT,
            reason_codes=["SUBSCRIPTION_DECISION_DUE"],
            severity=severity,
            requires_approval=False,
            effects=["create_task"],
            guard_notes=[f"해지 기한 {flags.get('cancel_by')} — 오늘 판단만 하면 된다"],
        )

    # 6. Daily cap on anything that leaves the house.
    if auto_actions_today >= profile.autonomy.max_auto_actions_per_day:
        return Decision(
            action=Action.HOLD,
            reason_codes=["DAILY_ACTION_LIMIT"],
            severity=severity,
            guard_notes=[f"오늘 자동 행동 {auto_actions_today}건 ≥ 한도 {profile.autonomy.max_auto_actions_per_day}건"],
        )

    return Decision(
        action=Action.ACT,
        reason_codes=reasons or ["SELLER_REQUEST"],
        severity=severity,
        requires_approval=profile.autonomy.external_send == "approval_required",
        effects=["send_email"],
        guard_notes=notes or ["회신 초안을 만들고 승인만 남았다"],
    )
