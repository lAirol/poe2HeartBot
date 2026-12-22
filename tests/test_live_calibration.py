from pathlib import Path

import pytest

from heartwell.calibration import load_profile
from heartwell.catalog import load_catalog
from heartwell.models import ScreenState
from heartwell.vision import ChoiceRecognizer, ReferenceScreenRecognizer, load_image, tesseract_ocr

ROOT = Path(__file__).resolve().parents[1]
PROFILE = ROOT / "config" / "poe2_ru_2560x1440.json"


def test_profile_uses_zone_as_primary_start_and_all_references_exist():
    profile = load_profile(PROFILE)
    assert profile.resolution == (2560, 1440)
    assert profile.start_state is ScreenState.ZONE_READY
    assert all(path.exists() for paths in profile.references.values() for path in paths)
    assert len(profile.regions) == 8


def test_golden_route_states_are_recognized():
    profile = load_profile(PROFILE)
    recognizer = ReferenceScreenRecognizer(profile.references)
    samples = {
        "route_18.png": ScreenState.LOCAL_STASH_OPEN,
        "route_20_stash_full.png": ScreenState.LOCAL_STASH_OPEN,
        "route_13.png": ScreenState.HEART_TOOLTIP,
        "route_17.png": ScreenState.WELL_EMPTY,
        "route_14.png": ScreenState.CHOICES_VISIBLE,
        "route_19.png": ScreenState.TELEPORT,
    }
    for filename, expected in samples.items():
        image = load_image(ROOT / "docs" / "screenshots" / "live_route" / filename)
        match = recognizer.recognize(image)
        assert match.state is expected, (filename, match)
        assert match.confidence >= 0.78


@pytest.mark.parametrize(
    ("filename", "expected_ids", "expected_values"),
    [
        ("route_10.png", [3, 20, 10], [40, 15, 12]),
        ("route_12.png", [58, 69, 70], [1, 10, 7]),
        ("route_14.png", [37, 58, 49], [8, 1, 3]),
        ("route_15.png", [24, 12, 25], [45, 14, 12]),
    ],
)
def test_all_reveals_russian_ocr_match_catalog(filename, expected_ids, expected_values):
    profile = load_profile(PROFILE)
    image = load_image(ROOT / "docs" / "screenshots" / "live_route" / filename)
    recognizer = ChoiceRecognizer(load_catalog(), tesseract_ocr)
    offers = recognizer.recognize(
        image,
        [profile.regions[f"choice_{number}"] for number in range(1, 4)],
    )
    assert [offer.modifier.id for offer in offers] == expected_ids
    assert [offer.value for offer in offers] == expected_values
    assert min(offer.confidence for offer in offers) > 0.9
