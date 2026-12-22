from __future__ import annotations

import difflib
import json
import re
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from .catalog import normalize_text
from .models import Modifier, OfferedModifier, ScreenState


@dataclass(frozen=True, slots=True)
class Region:
    x: int
    y: int
    width: int
    height: int


def _one_letter_off(actual: str, expected: str) -> bool:
    """Keep word boundaries intact; do not infer missing words or short labels."""
    if len(actual) != len(expected) or actual.count(" ") < 3:
        return False
    differences = [(a, b) for a, b in zip(actual, expected) if a != b]
    return len(differences) == 1 and all(c.isalpha() for c in differences[0])


class ChoiceRecognizer:
    def __init__(self, catalog: list[Modifier], ocr: Callable[[np.ndarray], str]):
        self.catalog = catalog
        self.ocr = ocr
        self.stems = json.loads(
            (Path(__file__).with_name("data") / "ru_stems.json").read_text(encoding="utf-8")
        )

    def recognize(self, image: np.ndarray, regions: list[Region]) -> list[OfferedModifier]:
        return [self.match_text(self.ocr(self._preprocess(image, region))) for region in regions]

    def match_text(self, text: str) -> OfferedModifier:
        normalized = normalize_text(text)
        stems = " ".join(w[:4] for w in re.findall("[а-яa-z]{3,}", normalized.replace("ё", "е")))
        candidates = []
        near_matches = []
        values = [float(v.replace(",", ".")) for v in re.findall(r"\d+(?:[.,]\d+)?", text)]
        for modifier in self.catalog:
            variants = (modifier.template, *modifier.aliases)
            confidence = max(
                difflib.SequenceMatcher(None, normalized, normalize_text(variant)).ratio()
                for variant in variants
            )
            expected = self.stems.get(str(modifier.id), "")
            if stems and stems == expected:
                confidence = max(confidence, 0.98)
            low, high = modifier.min_value, modifier.max_value
            if low is None or high is None:
                valid = bool(values and values[0] == 1)
            else:
                valid = bool(values and min(low, high) <= values[0] <= max(low, high))
            if valid and len(values) == 1 and _one_letter_off(stems, expected):
                near_matches.append(modifier)
            candidates.append((confidence, valid, modifier))
        confidence, _, modifier = max(candidates, key=lambda item: item[:2])
        # Highlighted Cyrillic glyphs can differ by one letter (e.g. Дарует → Ларует).
        # Never override a confident match or choose between plausible alternatives.
        if confidence < 0.92 and len(near_matches) == 1:
            modifier = near_matches[0]
            confidence = 0.95
        return OfferedModifier(modifier, values[0] if values else None, confidence, text)

    @staticmethod
    def _preprocess(image: np.ndarray, region: Region) -> np.ndarray:
        crop = image[region.y : region.y + region.height, region.x : region.x + region.width]
        gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY) if crop.ndim == 3 else crop
        gray = cv2.resize(gray, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
        return cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[1]


def load_image(path: Path) -> np.ndarray:
    data = np.fromfile(path, dtype=np.uint8)
    image = cv2.imdecode(data, cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError(f"Cannot decode image: {path}")
    return image


def tesseract_ocr(image: np.ndarray, lang: str = "rus+eng", config: str = "--psm 6") -> str:
    """Run the locally installed Tesseract engine on a prepared ROI."""
    try:
        import pytesseract
    except ImportError as exc:
        raise RuntimeError("Install OCR dependencies with: pip install -e .[ocr]") from exc
    executable = shutil.which("tesseract")
    if executable is None:
        default = Path("C:/Program Files/Tesseract-OCR/tesseract.exe")
        if default.exists():
            executable = str(default)
    if executable is None:
        raise RuntimeError("Tesseract executable was not found; run install.ps1")
    pytesseract.pytesseract.tesseract_cmd = executable
    return pytesseract.image_to_string(image, config=config, lang=lang, timeout=5).strip()


@dataclass(frozen=True, slots=True)
class ScreenMatch:
    state: ScreenState
    confidence: float
    reference: Path | None = None


class ReferenceScreenRecognizer:
    """Resolution-specific visual guard trained from user-supplied golden screenshots.

    This classifier is intentionally conservative. It recognizes only coarse UI states;
    it never authorizes or emits input by itself.
    """

    def __init__(
        self,
        references: dict[ScreenState, list[Path]],
        threshold: float = 0.78,
    ) -> None:
        self.threshold = threshold
        self._references = [
            (state, path, self._feature(load_image(path)))
            for state, paths in references.items()
            for path in paths
        ]
        if not self._references:
            raise ValueError("At least one screen reference is required")

    def recognize(self, image: np.ndarray) -> ScreenMatch:
        feature = self._feature(image)
        ranked = sorted(
            (
                (float(np.dot(feature, reference_feature)), state, path)
                for state, path, reference_feature in self._references
            ),
            reverse=True,
            key=lambda item: item[0],
        )
        score, state, path = ranked[0]
        if score < self.threshold:
            return ScreenMatch(ScreenState.UNKNOWN, score, path)
        return ScreenMatch(state, score, path)

    @staticmethod
    def _feature(image: np.ndarray) -> np.ndarray:
        if image.ndim != 3:
            image = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
        height, width = image.shape[:2]
        regions = (
            image,
            image[:, : width // 2],
            image[:, width * 2 // 3 :],
            image[height // 7 : height * 3 // 4, width // 6 : width // 2],
            image[: height // 3],
            image[height * 17 // 72 : height * 4 // 9, width * 15 // 51 : width * 18 // 51],
            image[height * 17 // 72 : height * 4 // 9, width * 15 // 51 : width * 18 // 51],
        )
        parts: list[np.ndarray] = []
        for region in regions:
            resized = cv2.resize(region, (96, 54), interpolation=cv2.INTER_AREA)
            hsv = cv2.cvtColor(resized, cv2.COLOR_BGR2HSV)
            hist = cv2.calcHist([hsv], [0, 1, 2], None, [12, 4, 4], [0, 180, 0, 256, 0, 256])
            parts.append(hist.ravel())
            gray = cv2.cvtColor(resized, cv2.COLOR_BGR2GRAY)
            parts.append(cv2.Canny(gray, 80, 160).astype(np.float32).ravel() / 255.0)
        feature = np.concatenate(parts).astype(np.float32)
        norm = float(np.linalg.norm(feature))
        return feature / norm if norm else feature
