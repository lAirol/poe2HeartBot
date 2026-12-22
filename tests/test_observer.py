from pathlib import Path

import numpy as np

from heartwell.calibration import load_profile
from heartwell.models import ScreenState
from heartwell.observer import ScreenObserver, SuggestedAction
from heartwell.vision import ScreenMatch

ROOT = Path(__file__).resolve().parents[1]


class FixedRecognizer:
    def __init__(self, state):
        self.state = state

    def recognize(self, _image):
        return ScreenMatch(self.state, 1.0)


def make_observer(state):
    profile = load_profile(ROOT / "config" / "poe2_ru_2560x1440.json")
    return ScreenObserver(profile, screen_recognizer=FixedRecognizer(state))


def frame(width=2560, height=1440):
    return np.zeros((height, width, 3), dtype=np.uint8)


def test_zone_first_cycle_starts_with_local_stash():
    result = make_observer(ScreenState.ZONE_READY).observe(frame())
    assert result.action is SuggestedAction.OPEN_LOCAL_STASH


def test_local_stash_and_well_states_have_safe_next_steps():
    expected = {
        ScreenState.LOCAL_STASH_OPEN: SuggestedAction.TAKE_RAW_HEART,
        ScreenState.NAVIGATING_TO_WELL: SuggestedAction.MOVE_TO_WELL,
        ScreenState.WELL_EMPTY: SuggestedAction.PLACE_HEART,
        ScreenState.WELL_LOADED: SuggestedAction.REVEAL,
        ScreenState.TELEPORT: SuggestedAction.RECOVER_WITH_TELEPORT,
    }
    for state, action in expected.items():
        assert make_observer(state).observe(frame()).action is action


def test_wrong_resolution_and_unknown_screen_stop():
    observer = make_observer(ScreenState.ZONE_READY)
    assert observer.observe(frame(1920, 1080)).action is SuggestedAction.STOP_AND_REVIEW
    assert (
        make_observer(ScreenState.UNKNOWN).observe(frame()).action
        is SuggestedAction.STOP_AND_REVIEW
    )
