"""Evidence building: the facts the guard relies on."""

from miri.evidence import build, free_slots
from miri.schema import Event, EventType


def test_free_slots_skip_conflicts():
    day_events = [
        {"event_id": "EV-12", "title": "세일즈 미팅", "start": "2026-12-11T09:00:00+09:00",
         "end": "2026-12-11T10:00:00+09:00"},
        {"event_id": "EV-11", "title": "창고 실사", "start": "2026-12-11T14:00:00+09:00",
         "end": "2026-12-11T16:00:00+09:00"},
    ]
    slots = [s["start"][11:16] for s in free_slots(day_events, "2026-12-11")]
    assert slots == ["10:30", "17:00"]   # 13:00·15:30 은 14:00-16:00 실사와 겹친다

    # 옮겨지는 일정(EV-11)은 자리를 비우므로 후보에서 다시 열린다
    moved = [e for e in day_events if e["event_id"] != "EV-11"]
    assert [s["start"][11:16] for s in free_slots(moved, "2026-12-11")] == ["10:30", "13:00", "15:30", "17:00"]


def test_delivered_shipments_do_not_produce_a_delay():
    event = Event(
        event_id="T", type=EventType.SHIPMENT_EXCEPTION, occurred_at="2026-12-10T06:20:00+09:00",
        source="test", dedupe_key="k", payload={},
    )
    raw = {
        "shipments": [
            {
                "tracking_no": "TRK-1", "order_id": "O-1", "status": "delivered", "is_open": False,
                "promised_date": "2026-12-08", "delay_hours_past_promise": 36.0, "eta": "2026-12-09",
                "last_scan": {"at": "2026-12-09T11:03:00+09:00", "location": "산본", "label": "배송 완료"},
            }
        ]
    }
    built = build(event, raw)
    assert built["flags"]["all_resolved"] is True
    assert built["flags"]["max_delay_hours"] == 0
    assert built["refs"][0]["id"] == "TRK-1"


def test_calendar_change_flags_the_conflict():
    event = Event(
        event_id="T", type=EventType.CALENDAR_CHANGE, occurred_at="2026-12-10T06:18:00+09:00",
        source="test", dedupe_key="k",
        payload={"event_id": "EV-11", "new_start": "2026-12-11T09:30:00+09:00"},
    )
    raw = {
        "calendar": [
            {"event_id": "EV-12", "title": "세일즈", "start": "2026-12-11T09:00:00+09:00",
             "end": "2026-12-11T10:00:00+09:00", "location": "회의실", "attendees": []},
            {"event_id": "EV-11", "title": "실사", "start": "2026-12-11T09:30:00+09:00",
             "end": "2026-12-11T11:30:00+09:00", "location": "Hub", "attendees": []},
        ]
    }
    built = build(event, raw)
    assert built["flags"]["calendar_conflict"] is True
    assert built["flags"]["conflicting_events"] == ["EV-12"]
