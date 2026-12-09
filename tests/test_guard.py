"""The guard is the part that must be right, so it is tested without a model."""

from miri.guard import compute_severity, judge
from miri.profile import Profile
from miri.schema import Action, Event, EventType, Evidence


def make_event(kind=EventType.SELLER_MAIL, **payload):
    return Event(
        event_id="T-1",
        type=kind,
        occurred_at="2026-12-10T06:05:00+09:00",
        source="test",
        dedupe_key="test:1",
        payload=payload,
    )


def make_evidence(**flags):
    return Evidence(refs=[], facts=[], flags=flags, raw={})


def test_vip_with_sla_breach_is_high(profile: Profile):
    event = make_event(account_id="ACC-LIVING")
    evidence = make_evidence(open_shipments=["TRK-1"], max_delay_hours=36, sla_hours=24)
    assert compute_severity(event, evidence, profile) == "high"
    decision = judge(event, evidence, profile)
    assert decision.action is Action.ACT
    assert "VIP_SELLER" in decision.reason_codes
    assert decision.requires_approval is True  # 외부 발송은 기본적으로 승인 필요


def test_already_answered_stays_silent(profile: Profile):
    decision = judge(make_event(), make_evidence(already_answered=True), profile)
    assert decision.action is Action.SILENCE
    assert decision.reason_codes == ["ALREADY_ANSWERED"]


def test_resolved_shipment_stays_silent(profile: Profile):
    event = make_event(EventType.SHIPMENT_EXCEPTION, account_id="ACC-LIVING")
    decision = judge(event, make_evidence(all_resolved=True, open_shipments=[]), profile)
    assert decision.action is Action.SILENCE
    assert decision.reason_codes == ["ALREADY_RESOLVED"]


def test_compensation_over_limit_is_held_with_reasons(profile: Profile):
    event = make_event(account_id="ACC-KIDS", requested_compensation_krw=1_000_000)
    evidence = make_evidence(
        requested_compensation_krw=1_000_000,
        contract_monthly_cap_krw=300_000,
        open_shipments=["TRK-8810"],
        max_delay_hours=180,
        sla_hours=48,
    )
    decision = judge(event, evidence, profile)
    assert decision.action is Action.HOLD
    assert "OVER_AUTONOMY_LIMIT" in decision.reason_codes
    assert "CONTRACT_CAP_EXCEEDED" in decision.reason_codes
    assert decision.requires_approval is False


def test_threshold_preference_silences_low_severity(profile: Profile):
    strict = profile.model_copy(update={"triage": profile.triage.model_copy(update={"min_severity": "high"})})
    event = make_event(EventType.SUBSCRIPTION_RENEWAL, sub_id="SUB-01", days_left=2)
    evidence = make_evidence(renewal_days_left=2)
    assert judge(event, evidence, strict).action is Action.SILENCE
    assert judge(event, evidence, profile).action is Action.ACT


def test_calendar_conflict_needs_approval(profile: Profile):
    event = make_event(EventType.CALENDAR_CHANGE, event_id="EV-11", new_start="2026-12-11T09:30:00+09:00")
    decision = judge(event, make_evidence(calendar_conflict=True), profile)
    assert decision.action is Action.ACT
    assert decision.reason_codes == ["SCHEDULE_CONFLICT"]
    assert decision.effects == ["propose_calendar_change"]
    assert decision.requires_approval is True


def test_daily_cap_holds_the_ninth_action(profile: Profile):
    event = make_event(account_id="ACC-SPORTS")
    evidence = make_evidence(open_shipments=["TRK-1"], max_delay_hours=30, sla_hours=24)
    decision = judge(event, evidence, profile, auto_actions_today=profile.autonomy.max_auto_actions_per_day)
    assert decision.action is Action.HOLD
    assert decision.reason_codes == ["DAILY_ACTION_LIMIT"]
