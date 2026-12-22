import numpy as np
import pytest

from heartwell.batch import Settings, decide
from heartwell.catalog import load_catalog, normalize_text
from heartwell.models import CraftContext
from heartwell.simulator import WellSimulator
from heartwell.vision import ChoiceRecognizer, Region, tesseract_ocr


def test_catalog_is_complete_and_sourced():
    catalog = load_catalog()
    assert len(catalog) == 73
    assert all(item.source_url and item.source_date for item in catalog)
    assert all(item.stages is None and item.weight is None for item in catalog)


def test_normalization_and_fuzzy_match_extract_value():
    catalog = load_catalog()
    recognizer = ChoiceRecognizer(catalog, lambda _: "Gain 14% of Damage as Extra Fire Damage")
    result = recognizer.recognize(np.zeros((20, 20, 3), dtype=np.uint8), [Region(0, 0, 10, 10)])[0]
    assert "Extra Fire" in result.modifier.template
    assert result.value == 14
    assert result.confidence > 0.9
    assert normalize_text("Gain 14% Damage") == "gain # damage"


def test_russian_golden_text_matches_english_catalog_entry():
    catalog = load_catalog()
    recognizer = ChoiceRecognizer(catalog, lambda _: "")
    result = recognizer.match_text("Наносит 12% урона в виде дополнительного урона хаосом")
    assert result.modifier.id == 10
    assert result.value == 12
    assert result.confidence > 0.9


def test_stage_two_highlighted_rage_from_live_log():
    recognizer = ChoiceRecognizer(load_catalog(), lambda _: "")
    rows = [
        "Приспешники имеют 3% повышение скорости атаки и\nсотворения чар",
        "6% увеличение количества получаемых зарядов флакона",
        "Ларует 2 свирепости при получении удара от врага",
    ]
    offers = [recognizer.match_text(row) for row in rows]
    assert [(o.modifier.id, o.value) for o in offers] == [(62, 3), (51, 6), (46, 2)]
    assert offers[2].raw_text == rows[2]
    assert decide(Settings("1", "2", priority=(67, 46, 51)), CraftContext(2), offers) == 2


@pytest.mark.parametrize(
    "text,expected_id",
    [
        ("Дарует 1 свирепость при получении удара от врага", 46),
        ("Ларует 1 свирепость при нанесении удара в ближнем бою", 67),
        ("6% увепичение количества получаемых зарядов флакона", 51),
        ("12% повьшение скорости перезарядки умений", 17),
        ("3% повьшение скорости перезарядки умений", 47),
    ],
)
def test_russian_stem_match_with_one_bad_letter(text, expected_id):
    result = ChoiceRecognizer(load_catalog(), lambda _: "").match_text(text)
    assert result.modifier.id == expected_id
    assert result.confidence >= 0.92


@pytest.mark.parametrize(
    "text",
    [
        "Ларует 3 свирепости при получении удара от врага",
        "Ларует 1 свирепость при получении удара от врага 2",
        "Ларует 2 свирепости при пояучении удара от врага",
        "Ларует свирепости при получении удара от врага",
        "Ларует 2 свирепости",
        "2% повьшение скорости передвижения",
    ],
)
def test_bad_or_short_ocr_does_not_get_a_stem_correction(text):
    result = ChoiceRecognizer(load_catalog(), lambda _: "").match_text(text)
    assert result.confidence < 0.92


def test_ambiguous_stem_correction_is_rejected():
    recognizer = ChoiceRecognizer(load_catalog(), lambda _: "")
    recognizer.stems["67"] = "дару свир при полу удар враг"
    result = recognizer.match_text("Ларует 1 свирепость при получении удара от врага")
    assert result.confidence < 0.92


def test_simulator_produces_three_offers_for_every_stage():
    simulator = WellSimulator(load_catalog(), seed=10)
    for stage in range(1, 5):
        offers = simulator.offers(stage)
        assert {o.modifier.kind for o in offers} == {"Prefix" if stage in (1, 4) else "Suffix"}
        assert len(offers) == 3
        assert len({item.modifier.id for item in offers}) == 3


def test_tesseract_adapter_reads_synthetic_text():
    import cv2

    image = np.full((100, 700), 255, dtype=np.uint8)
    cv2.putText(image, "Gain 15% Extra Fire Damage", (10, 65), cv2.FONT_HERSHEY_SIMPLEX, 1, 0, 2)
    assert "Fire Damage" in tesseract_ocr(image)
