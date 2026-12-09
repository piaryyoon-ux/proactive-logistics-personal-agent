import json
from pathlib import Path

import pytest

from miri.pipeline import build_offline_engine
from miri.profile import load_profile
from miri.schema import Event
from miri.world import World

REPO = Path(__file__).resolve().parents[1]
WORLD = REPO / "examples" / "world"
EVENTS = REPO / "examples" / "events"


def load_event(name: str) -> Event:
    return Event(**json.loads((EVENTS / name).read_text(encoding="utf-8")))


@pytest.fixture
def profile():
    return load_profile(REPO / "config" / "profile.yaml")


@pytest.fixture
def make_engine(tmp_path, profile):
    def _make(profile_obj=None, approver=None, world_root: Path = WORLD):
        runs_root = tmp_path / "runs"
        runs_root.mkdir(exist_ok=True)
        engine = build_offline_engine(World.load(world_root), profile_obj or profile, runs_root, [], approver=approver)
        return engine

    return _make
