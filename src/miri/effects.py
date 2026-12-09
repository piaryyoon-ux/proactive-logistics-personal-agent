"""Effects: the only functions that change something outside the run directory.

They are called by the pipeline after the approval gate, never by the agent.
"""

from __future__ import annotations

from .schema import Event, Result
from .world import World


def execute(world: World, effect: str, *, run_id: str, event: Event, draft: dict, approval_note: str | None) -> Result:
    if effect == "send_email":
        entry = world.record_send(
            run_id=run_id,
            to=draft.get("to") or "unknown",
            subject=draft.get("subject") or "",
            body=draft.get("body") or "",
            thread_id=event.payload.get("thread_id"),
        )
        return Result(executed=True, effect=effect, channel="email",
                      message_id=entry["message_id"], detail=f"to={entry['to']}")

    if effect == "propose_calendar_change":
        entry = world.record_schedule(
            run_id=run_id,
            event_id=event.payload.get("event_id", ""),
            new_start=(draft.get("chosen_start") or event.payload.get("new_start") or ""),
            note=approval_note or "승인된 일정 조정안",
        )
        return Result(executed=True, effect=effect, channel="email",
                      message_id=entry["change_id"], detail=entry["note"])

    if effect == "create_task":
        world.record_local(run_id=run_id, effect=effect, detail=draft.get("title", ""))
        return Result(executed=True, effect=effect, channel="local", detail="할 일/메모 생성")

    return Result(executed=False, effect=effect, detail="no-op")
