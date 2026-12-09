"""Criterion '개인화': change one profile value and the behaviour must change accordingly."""

from miri.profile import Preferences

from conftest import load_event


def test_tone_preference_changes_the_draft(make_engine, profile):
    plain_engine = make_engine(profile)
    plain_engine.run(load_event("E1-seller-mail-delay.json"), run_id="tone-plain")

    warm_profile = profile.model_copy(
        update={"preferences": Preferences(**{**profile.preferences.model_dump(), "tone": "warm_polite"})}
    )
    warm_engine = make_engine(warm_profile)
    warm_engine.run(load_event("E1-seller-mail-delay.json"), run_id="tone-warm")

    plain = (plain_engine.runs_root / "tone-plain" / "artifacts" / "email_draft.md").read_text(encoding="utf-8")
    warm = (warm_engine.runs_root / "tone-warm" / "artifacts" / "email_draft.md").read_text(encoding="utf-8")

    assert plain != warm
    assert "감사합니다" not in plain
    assert "감사합니다" in warm
    # 사실과 숫자는 같아야 한다: 말투만 바뀐다
    assert "TRK-8801" in plain and "TRK-8801" in warm
    assert "3,000원" in plain and "3,000원" in warm


def test_compensation_limit_raises_the_autonomy(make_engine, profile):
    generous = profile.model_copy(
        update={"autonomy": profile.autonomy.model_copy(update={"compensation_limit_krw": 1_500_000})}
    )
    strict = make_engine(profile).run(load_event("E4-compensation-over-limit.json"), run_id="strict")
    loosened_engine = make_engine(generous)
    loosened = loosened_engine.run(load_event("E4-compensation-over-limit.json"), run_id="generous")

    assert strict.action.value == "hold"
    assert loosened.action.value == "act"
    assert loosened.approval.required is True  # 금액이 커져도 발송은 여전히 승인 필요


def test_narrowing_the_audience_silences_the_claim(make_engine, profile):
    strict = profile.model_copy(
        update={"triage": profile.triage.model_copy(update={"min_severity": "high", "vip_accounts": []})}
    )
    record = make_engine(strict).run(load_event("E1-seller-mail-delay.json"), run_id="strict-vip")
    assert record.action.value == "silence"
    assert record.reason_codes == ["BELOW_IMPACT_THRESHOLD"]
    assert "VIP" not in ",".join(record.reason_codes)


def test_min_severity_silences_the_renewal(make_engine, profile):
    strict = profile.model_copy(update={"triage": profile.triage.model_copy(update={"min_severity": "high"})})
    record = make_engine(strict).run(load_event("E6-subscription-renewal.json"), run_id="strict-renewal")
    assert record.action.value == "silence"
    assert record.reason_codes == ["BELOW_IMPACT_THRESHOLD"]
