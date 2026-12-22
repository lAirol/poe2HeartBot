import pytest

from heartwell.controller import CraftController, SafetyError
from heartwell.decision import DecisionEngine
from heartwell.models import CraftState, Modifier, OfferedModifier, ScreenState


def offers(confidence=1.0, kind="Prefix"):
    return [
        OfferedModifier(
            Modifier(i, kind, f"mod {i}", market_score=float(i)), None, confidence, f"mod {i}"
        )
        for i in range(3)
    ]


def test_four_verified_stages_complete():
    controller = CraftController(DecisionEngine())
    controller.start()
    assert controller.state is CraftState.WAITING_FOR_STASH
    for kind in ("Prefix", "Suffix", "Suffix", "Prefix"):
        assert controller.ingest(offers(kind=kind)) is not None
        controller.confirm()
    assert controller.state is CraftState.COMPLETE


def test_uncertain_ocr_requires_manual_confirmation():
    controller = CraftController(DecisionEngine())
    controller.start()
    assert controller.ingest(offers(0.4)) is None
    assert controller.state is CraftState.AWAITING_CONFIRMATION


def test_live_mode_is_blocked():
    with pytest.raises(SafetyError):
        CraftController(DecisionEngine(), dry_run=False).start()


def test_controller_can_resume_from_local_stash_but_rejects_teleport_screen():
    controller = CraftController(DecisionEngine())
    controller.start(ScreenState.LOCAL_STASH_OPEN)
    assert controller.state is CraftState.WAITING_FOR_WELL
    with pytest.raises(SafetyError):
        controller.start(ScreenState.TELEPORT)
