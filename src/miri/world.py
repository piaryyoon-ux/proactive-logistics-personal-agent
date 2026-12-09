"""The world Miri observes: mail, shipments, contracts, calendar, subscriptions.

World data is plain JSON under ``examples/world`` so a reviewer can read exactly
what the agent could see. Effects (a sent mail, an accepted schedule change) are
kept in an in-memory ledger and written to the run directory, which is what makes
"what did it actually do" checkable rather than claimed.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

KST_OFFSET = "+09:00"


@dataclass
class World:
    root: Path
    mails: list[dict] = field(default_factory=list)
    shipments: list[dict] = field(default_factory=list)
    contracts: list[dict] = field(default_factory=list)
    calendar: list[dict] = field(default_factory=list)
    subscriptions: list[dict] = field(default_factory=list)
    sent: list[dict] = field(default_factory=list)
    ledger: list[dict] = field(default_factory=list)
    history: list[dict] = field(default_factory=list)

    # ------------------------------------------------------------------ load
    @classmethod
    def load(cls, root: str | Path) -> "World":
        root = Path(root)
        world = cls(root=root)
        world.mails = json.loads((root / "mails.json").read_text(encoding="utf-8"))["threads"]
        world.shipments = json.loads((root / "shipments.json").read_text(encoding="utf-8"))["shipments"]
        world.contracts = json.loads((root / "contracts.json").read_text(encoding="utf-8"))["contracts"]
        world.calendar = json.loads((root / "calendar.json").read_text(encoding="utf-8"))["events"]
        world.subscriptions = json.loads((root / "subscriptions.json").read_text(encoding="utf-8"))["subscriptions"]
        return world

    def load_history(self, index_path: Path) -> None:
        if not index_path.exists():
            return
        for line in index_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                self.history.append(json.loads(line))

    # --------------------------------------------------------------- queries
    def thread(self, thread_id: str) -> dict | None:
        return next((t for t in self.mails if t["thread_id"] == thread_id), None)

    def search_mail(self, query: str) -> list[dict]:
        q = (query or "").lower()
        hits = []
        for thread in self.mails:
            blob = " ".join(
                [thread["thread_id"], thread.get("subject", ""), thread.get("account_id") or ""]
                + [m.get("body", "") for m in thread["messages"]]
            ).lower()
            if not q or q in blob:
                last = thread["messages"][-1]
                hits.append(
                    {
                        "thread_id": thread["thread_id"],
                        "account_id": thread.get("account_id"),
                        "subject": thread.get("subject"),
                        "last_from": last["from_name"],
                        "last_at": last["at"],
                        "messages": len(thread["messages"]),
                    }
                )
        return hits

    def shipment(self, tracking_no: str) -> dict | None:
        return next((s for s in self.shipments if s["tracking_no"] == tracking_no), None)

    def contract(self, account_id: str | None) -> dict | None:
        return next((c for c in self.contracts if c["account_id"] == account_id), None)

    def calendar_on(self, date: str) -> list[dict]:
        return [e for e in self.calendar if str(e["start"]).startswith(date)]

    def subscription(self, sub_id: str) -> dict | None:
        return next((s for s in self.subscriptions if s["sub_id"] == sub_id), None)

    def answered_by_us(self, thread_id: str) -> dict | None:
        return next((m for m in self.sent if m.get("thread_id") == thread_id), None)

    def previous_actions(self, account_id: str | None) -> list[dict]:
        return [h for h in self.history if h.get("account_id") == account_id][-5:]

    # ------------------------------------------------------------- mutations
    def record_send(self, *, run_id: str, to: str, subject: str, body: str, thread_id: str | None) -> dict:
        entry = {
            "message_id": f"MSG-{len(self.sent) + 1:03d}",
            "run_id": run_id,
            "to": to,
            "subject": subject,
            "body": body,
            "thread_id": thread_id,
            "at": datetime.now().astimezone().isoformat(),
        }
        self.sent.append(entry)
        self.ledger.append({"run_id": run_id, "effect": "send_email", "message_id": entry["message_id"]})
        return entry

    def record_schedule(self, *, run_id: str, event_id: str, new_start: str, note: str) -> dict:
        entry = {
            "change_id": f"CHG-{len(self.ledger) + 1:03d}",
            "run_id": run_id,
            "event_id": event_id,
            "new_start": new_start,
            "note": note,
        }
        self.ledger.append({"run_id": run_id, "effect": "propose_calendar_change", **entry})
        return entry

    def record_local(self, *, run_id: str, effect: str, detail: str) -> None:
        self.ledger.append({"run_id": run_id, "effect": effect, "detail": detail})

    def snapshot(self) -> dict[str, Any]:
        return {"sent": self.sent, "ledger": self.ledger}


def hours_between(a: datetime, b: datetime) -> float:
    return round((a - b).total_seconds() / 3600, 1)


def promised_deadline(shipment: dict) -> datetime | None:
    promised = shipment.get("promised_date")
    if not promised:
        return None
    return datetime.fromisoformat(f"{promised}T18:00:00{KST_OFFSET}")


def plus_hours(at: datetime, hours: int) -> datetime:
    return at + timedelta(hours=hours)
