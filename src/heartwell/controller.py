from __future__ import annotations

from collections.abc import Callable

from .decision import DecisionEngine, ScoredChoice
from .models import STAGE_KIND, CraftContext, CraftState, OfferedModifier, ScreenState


class SafetyError(RuntimeError):
    pass


class CraftController:
    """Verified state machine. Live input is deliberately disabled in v0.1."""

    def __init__(
        self, engine: DecisionEngine, confidence_threshold: float = 0.72, dry_run: bool = True
    ):
        self.engine = engine
        self.confidence_threshold = confidence_threshold
        self.dry_run = dry_run
        self.state = CraftState.IDLE
        self.context = CraftContext()
        self.last_choice: ScoredChoice | None = None

    def start(self, screen_state: ScreenState = ScreenState.ZONE_READY) -> None:
        if not self.dry_run:
            raise SafetyError("Live automation is not implemented or authorized")
        if screen_state is ScreenState.ZONE_READY:
            self.state = CraftState.WAITING_FOR_STASH
        elif screen_state in {
            ScreenState.LOCAL_STASH_OPEN,
            ScreenState.NAVIGATING_TO_WELL,
            ScreenState.WELL_EMPTY,
            ScreenState.WELL_LOADED,
        }:
            self.state = CraftState.WAITING_FOR_WELL
        else:
            raise SafetyError(f"Unsafe or unsupported start screen: {screen_state.name}")

    def ingest(self, offers: list[OfferedModifier]) -> ScoredChoice | None:
        self.state = CraftState.READING_CHOICES
        self.last_choice = None
        if len(offers) != 3 or any(
            item.confidence < self.confidence_threshold
            or item.modifier.kind != STAGE_KIND[self.context.stage]
            for item in offers
        ):
            self.state = CraftState.AWAITING_CONFIRMATION
            return None
        self.last_choice = self.engine.choose(offers, self.context)
        self.state = CraftState.AWAITING_CONFIRMATION
        return self.last_choice

    def confirm(self, verifier: Callable[[], bool] = lambda: True) -> None:
        if self.last_choice is None:
            raise SafetyError("There is no recognized choice to confirm")
        self.state = CraftState.VERIFYING
        if not verifier():
            self.state = CraftState.ERROR
            raise SafetyError("Post-action verification failed")
        self.context.selected.append(self.last_choice.offer)
        if self.context.stage >= 4:
            self.state = CraftState.COMPLETE
        else:
            self.context.stage += 1
            self.state = CraftState.WAITING_FOR_WELL

    def stop(self) -> None:
        self.state = CraftState.STOPPED
