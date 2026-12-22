from itertools import pairwise
from unittest.mock import Mock

import pytest

from heartwell.controller import SafetyError
from heartwell.display import REFERENCE, ClientArea
from heartwell.windows import WindowsGame, cursor_path, hover_exit


def test_local_hover_exit():
    assert hover_exit((403, 146)) == (403, 85)
    assert hover_exit((968, 170)) == (1055, 170)
    assert hover_exit((1731, 823)) == (1731, 773)
    assert hover_exit((2011, 1103)) == (2011, 1153)
    assert hover_exit((836, 489)) == (936, 489)
    assert hover_exit((1440, 670)) == (1440, 670)


@pytest.mark.parametrize("target", [(1, 0), (0, 1), (2559, 1439), (835, 1018), (1731, 823)])
def test_motion_ends_exactly(target):
    samples = list(cursor_path((1220, 1100), target))
    assert samples[-1][1] == target
    assert 0 < samples[-1][0] <= 0.52
    assert all(t < t2 and p != p2 for (t, p), (t2, p2) in pairwise(samples))
    assert all(0 <= x < 2560 and 0 <= y < 1440 for _, (x, y) in samples)


def test_curve_and_short_moves():
    assert all(y <= 1439 for _, (_, y) in cursor_path((0, 1439), (2559, 1439)))
    assert not list(cursor_path((0, 0), (0, 0)))
    assert list(cursor_path((0, 0), (1, 0)))[-1][1] == (1, 0)
    points = list(cursor_path((500, 300), (1500, 300)))
    assert max(abs(y - 300) for _, (_, y) in points) > 0


def test_interrupted_move_does_not_click():
    game = WindowsGame.__new__(WindowsGame)
    game.area = ClientArea(0, 0, *REFERENCE)
    game.api = Mock()
    game.check = game.pause = Mock()
    game.cursor = Mock(side_effect=[(0, 0), (0, 0), (20, 550)])
    with pytest.raises(SafetyError, match="Курсор"):
        game.click((835, 1018))
    game.api.SetCursorPos.assert_called_once()
    game.api.mouse_event.assert_not_called()


def test_ctrl_released_when_stopped():
    game = WindowsGame.__new__(WindowsGame)
    game.api = Mock()
    game.check = game.move = Mock()
    game.pause = Mock(side_effect=SafetyError("стоп"))
    with pytest.raises(SafetyError):
        game.quick_click((836, 489))
    assert [c.args[2] for c in game.api.keybd_event.call_args_list] == [0, 2]
    assert not game.ctrl_held
    game.api.mouse_event.assert_not_called()
