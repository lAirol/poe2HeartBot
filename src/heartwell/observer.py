from __future__ import annotations

from dataclasses import dataclass
from enum import Enum, auto

import numpy as np

from .calibration import CalibrationProfile
from .catalog import load_catalog
from .decision import DecisionEngine, ScoredChoice
from .models import AFFIX_GROUPS, STAGE_KIND, CraftContext, OfferedModifier, ScreenState
from .vision import ChoiceRecognizer, ReferenceScreenRecognizer, ScreenMatch, tesseract_ocr


class SuggestedAction(Enum):
    STOP_AND_REVIEW = auto()
    OPEN_LOCAL_STASH = auto()
    TAKE_RAW_HEART = auto()
    MOVE_TO_WELL = auto()
    PLACE_HEART = auto()
    REVEAL = auto()
    SELECT_CHOICE = auto()
    RETURN_TO_STASH = auto()
    RECOVER_WITH_TELEPORT = auto()


@dataclass(frozen=True, slots=True)
class Observation:
    screen: ScreenMatch
    action: SuggestedAction
    message: str
    offers: tuple[OfferedModifier, ...] = ()
    choice: ScoredChoice | None = None


class ScreenObserver:
    """Read-only coordinator for the zone-first Heart of the Well workflow."""

    def __init__(
        self,
        profile: CalibrationProfile,
        engine: DecisionEngine | None = None,
        screen_recognizer: ReferenceScreenRecognizer | None = None,
        choice_recognizer: ChoiceRecognizer | None = None,
        confidence_threshold: float = 0.72,
    ) -> None:
        self.profile = profile
        self.engine = engine or DecisionEngine()
        self.screen_recognizer = screen_recognizer or ReferenceScreenRecognizer(profile.references)
        self.choice_recognizer = choice_recognizer or ChoiceRecognizer(
            load_catalog(), tesseract_ocr
        )
        self.confidence_threshold = confidence_threshold
        self.context = CraftContext()

    def observe(self, image: np.ndarray) -> Observation:
        height, width = image.shape[:2]
        if (width, height) != self.profile.resolution:
            return Observation(
                ScreenMatch(ScreenState.UNKNOWN, 0.0),
                SuggestedAction.STOP_AND_REVIEW,
                f"Неверное разрешение: {width}x{height}; ожидается "
                f"{self.profile.resolution[0]}x{self.profile.resolution[1]}",
            )
        return self._for_match(self.screen_recognizer.recognize(image), image)

    def _for_match(self, match: ScreenMatch, image: np.ndarray) -> Observation:
        simple = {
            ScreenState.UNKNOWN: (
                SuggestedAction.STOP_AND_REVIEW,
                "Экран не распознан — никаких действий",
            ),
            ScreenState.ZONE_READY: (
                SuggestedAction.OPEN_LOCAL_STASH,
                "Старт в Колодце душ: открыть локальный тайник",
            ),
            ScreenState.LOCAL_STASH_OPEN: (
                SuggestedAction.TAKE_RAW_HEART,
                "Взять необработанное Сердце из локального тайника",
            ),
            ScreenState.NAVIGATING_TO_WELL: (
                SuggestedAction.MOVE_TO_WELL,
                "Продолжить движение к Колодцу душ",
            ),
            ScreenState.WELL_EMPTY: (
                SuggestedAction.PLACE_HEART,
                "Поместить Сердце в пустую ячейку Колодца",
            ),
            ScreenState.WELL_LOADED: (
                SuggestedAction.REVEAL,
                "Нажать «Раскрыть» после проверки предмета",
            ),
            ScreenState.HEART_TOOLTIP: (
                SuggestedAction.STOP_AND_REVIEW,
                "Подсказка предмета перекрывает интерфейс — дождаться чистого экрана",
            ),
            ScreenState.TELEPORT: (
                SuggestedAction.RECOVER_WITH_TELEPORT,
                "Восстановление: отдельная кнопка телепорта в Колодец душ",
            ),
        }
        if match.state is not ScreenState.CHOICES_VISIBLE:
            action, message = simple[match.state]
            return Observation(match, action, message)

        regions = [self.profile.regions[f"choice_{number}"] for number in range(1, 4)]
        offers = tuple(self.choice_recognizer.recognize(image, regions))
        if min(offer.confidence for offer in offers) < self.confidence_threshold:
            return Observation(
                match,
                SuggestedAction.STOP_AND_REVIEW,
                "Низкая уверенность OCR — требуется ручная проверка",
                offers,
            )
        kind = STAGE_KIND[self.context.stage]
        if any(o.modifier.kind != kind for o in offers):
            return Observation(
                match,
                SuggestedAction.STOP_AND_REVIEW,
                f"Этап {self.context.stage}: ожидаются {AFFIX_GROUPS[kind].lower()}",
                offers,
            )
        choice = self.engine.choose(list(offers), self.context)
        return Observation(
            match,
            SuggestedAction.SELECT_CHOICE,
            f"Стадия {self.context.stage}/4: выбрать предложенный вариант",
            offers,
            choice,
        )

    def mark_choice_confirmed(self, choice: ScoredChoice) -> None:
        """Advance only after an external visual verifier confirms the result."""
        self.context.selected.append(choice.offer)
        self.context.stage = min(4, self.context.stage + 1)
