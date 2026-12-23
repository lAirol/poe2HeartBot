"""Replay reduced QHD examples; native calibration is a separate acceptance test."""

from unittest.mock import Mock

import cv2
import numpy as np
import pytest

from heartwell.batch import Settings
from heartwell.controller import SafetyError
from heartwell.diagnostics import inspect_frame
from heartwell.display import FULL_HD, REFERENCE, ClientArea, reference_canvas
from heartwell.game_vision import FRAMES, PACK, STASH, WELL, GameVision, load_image
from heartwell.windows import WindowsGame


@pytest.fixture(scope="module")
def eyes():
    return GameVision(size=FULL_HD)


def reduced(n):
    source = load_image(next(FRAMES.glob(f"route_{n:02}*.png")))
    native = cv2.resize(reference_canvas(source), FULL_HD, interpolation=cv2.INTER_AREA)
    return ClientArea(0, 0, *FULL_HD).normalize(native)


def test_windowed_capture_and_clicks(monkeypatch):
    area = ClientArea(-2000, 72, *FULL_HD)
    game = WindowsGame.__new__(WindowsGame)
    game.area = area
    game.check = game.pause = Mock()
    game.api = Mock()
    pos = [area.screen_point((30, 40))]
    game.cursor = lambda: pos[0]

    def set_cursor(x, y):
        pos[0] = (x, y)
        return True

    game.api.SetCursorPos.side_effect = set_cursor
    grab = Mock(return_value=cv2.resize(reduced(21), FULL_HD))
    monkeypatch.setattr("heartwell.windows.capture_region", grab)
    assert game.frame().shape[1::-1] == REFERENCE
    grab.assert_called_once_with({"left": -2000, "top": 72, "width": 1920, "height": 1080})
    for point in (WELL, STASH[0], STASH[-1], PACK[0], PACK[-1], (2559, 1439)):
        game.click(point)
        x, y = pos[0]
        assert abs((x - area.left) - point[0] * 0.75) <= 1
        assert abs((y - area.top) - point[1] * 0.75) <= 1
        assert area.screen_point(area.reference_point(pos[0])) == pos[0]
    game.api.GetAsyncKeyState.return_value = 0x8000
    game.quick_click(WELL)
    assert pos[0] == area.screen_point(WELL)


def test_focus_resize_and_move_stop_before_input():
    game = WindowsGame.__new__(WindowsGame)
    game.api = Mock()
    game.stop_check = Mock()
    game.window = game.api.GetForegroundWindow.return_value = 123
    game.resolution = "1920x1080"
    game.area = ClientArea(420, 120, *FULL_HD)
    for area in (ClientArea(0, 0, *REFERENCE), ClientArea(421, 120, *FULL_HD)):
        game.client_area = Mock(return_value=area)
        with pytest.raises(SafetyError):
            game.click(WELL)
    game.api.GetForegroundWindow.return_value = 5
    with pytest.raises(SafetyError, match="фокус"):
        game.click(WELL)
    game.api.SetCursorPos.assert_not_called()
    game.api.mouse_event.assert_not_called()


def test_reduced_stash_and_route(eyes):
    stash = reduced(21)
    assert eyes.panel(stash) == "stash"
    assert eyes.tabs(reduced(20), ["1", "2", "Руны"]) == [0, 1, 10]
    assert eyes.position(stash) == (43, 14)
    assert eyes.stack(stash, STASH[0]) == 5
    assert len(eyes.cells(stash, STASH, "heart")) == 6
    assert len(eyes.cells(stash, PACK, "empty")) == 58
    field = reduced(7)
    assert eyes.panel(field) == "field"
    assert eyes.position(field, True) == pytest.approx((137, -92), abs=1)
    assert eyes.interaction(field, "well") == pytest.approx((1535, 259), abs=1)
    assert eyes.interaction(reduced(5), "stash") == pytest.approx((912, 302), abs=1)


def test_reduced_well(eyes):
    assert eyes.item(reduced(8), WELL) == "empty"
    assert eyes.item(reduced(6), WELL) == "heart"
    for count, n in enumerate((9, 11, 13, 15, 16)):
        assert eyes.revealed(reduced(n)) == count
    frame = reduced(22)
    assert eyes.reroll(frame) == pytest.approx((1159, 1018), abs=1)
    assert eyes.active_omen(frame, PACK[12])
    assert eyes.stack(frame, PACK[12]) == 4


@pytest.mark.parametrize(
    ("n", "expected"),
    [
        (10, [(3, 40), (20, 15), (10, 12)]),
        (12, [(58, 1), (69, 10), (70, 7)]),
        (14, [(37, 8), (58, 1), (49, 3)]),
        (15, [(24, 45), (12, 14), (25, 12)]),
    ],
)
def test_reduced_live_ocr(eyes, n, expected):
    offers = eyes.offers(reduced(n))
    assert [(o.modifier.id, o.value) for o in offers] == expected
    assert min(o.confidence for o in offers) >= 0.92


@pytest.mark.parametrize("size", [(1920, 1200), (2560, 1600)])
def test_unmapped_layout_measures_anchors_without_enabling_clicks(size, capsys):
    source = load_image(next(FRAMES.glob("route_21*.png")))
    w, h = size
    content_h = w * 9 // 16
    native = np.zeros((h, w, 3), dtype=np.uint8)
    top = (h - content_h) // 2
    native[top : top + content_h] = cv2.resize(source, (w, content_h), interpolation=cv2.INTER_AREA)
    with pytest.raises(SafetyError, match="калибровка"):
        inspect_frame(native, Settings("1", "2"))
    report = capsys.readouterr().out
    assert "Тайник (" in report and "Инвентарь (" in report
    with pytest.raises(SafetyError, match="калибровка"):
        ClientArea(0, 0, *size).screen_point(WELL)
