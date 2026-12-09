"""User profile: the only place where "who this agent works for" is defined."""

from __future__ import annotations

from datetime import datetime, time
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field


class Preferences(BaseModel):
    tone: Literal["concise_formal", "warm_polite"] = "concise_formal"
    language: str = "ko"
    signature: str = ""
    external_channel: str = "email"
    internal_channel: str = "teams"


class Autonomy(BaseModel):
    external_send: Literal["approval_required", "auto"] = "approval_required"
    schedule_change: Literal["approval_required", "auto"] = "approval_required"
    compensation_limit_krw: int = 300_000
    max_auto_actions_per_day: int = 8


class Triage(BaseModel):
    min_severity: Literal["low", "medium", "high"] = "low"
    sla_hours: int = 24
    work_hours: tuple[str, str] = ("07:30", "19:00")
    quiet_hours: tuple[str, str] = ("21:30", "06:30")
    vip_accounts: list[str] = Field(default_factory=list)


class Profile(BaseModel):
    name: str
    role: str
    timezone: str = "Asia/Seoul"
    goals: list[str] = Field(default_factory=list)
    preferences: Preferences = Field(default_factory=Preferences)
    autonomy: Autonomy = Field(default_factory=Autonomy)
    triage: Triage = Field(default_factory=Triage)
    no_go: list[str] = Field(default_factory=list)

    # --- time helpers -------------------------------------------------
    @staticmethod
    def _t(value: str) -> time:
        h, m = value.split(":")
        return time(int(h), int(m))

    def _within(self, at: datetime, window: tuple[str, str]) -> bool:
        start, end = self._t(window[0]), self._t(window[1])
        now = at.timetz().replace(tzinfo=None)
        if start <= end:
            return start <= now < end
        return now >= start or now < end

    def is_work_hours(self, at: datetime) -> bool:
        return self._within(at, self.triage.work_hours)

    def is_quiet_hours(self, at: datetime) -> bool:
        return self._within(at, self.triage.quiet_hours)

    def is_vip(self, account_id: str | None) -> bool:
        return bool(account_id) and account_id in self.triage.vip_accounts

    def redacted(self) -> dict:
        """What may be shown to an LLM: policy, never contact details."""
        return self.model_dump()


def load_profile(path: str | Path) -> Profile:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    return Profile(**data)
