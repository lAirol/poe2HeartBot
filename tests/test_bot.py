from dataclasses import replace
from unittest.mock import Mock

import pytest

from heartwell.batch import Settings, decide
from heartwell.bot import TRANSFER_PARK, Bot
from heartwell.catalog import load_catalog
from heartwell.controller import SafetyError
from heartwell.game_vision import BUTTON, FRAMES, PACK, STASH, WELL, GameVision, load_image
from heartwell.models import CraftContext, OfferedModifier


def read(n):
    return load_image(next(FRAMES.glob(f"route_{n:02}*.png")))


CFG = Settings("2", "Руны", last_requires_first_extra=False)
MODS = load_catalog()


def offer(n, value=None):
    m = MODS[n - 1]
    return OfferedModifier(m, value or m.min_value or 1, 1, m.template)


NORMAL = [offer(3), offer(8), offer(7)]


def test_live_priorities():
    cfg = replace(CFG, priority=[10, 56, 67, 49, 57, 59, 46])
    for ids, expected in [
        ([3, 21, 10], 2),
        ([49, 60, 56], 2),
        ([46, 67, 70], 1),
        ([62, 49, 66], 1),
        ([54, 57, 69], 1),
        ([61, 59, 58], 1),
        ([51, 62, 46], 2),
    ]:
        stage = 1 if offer(ids[0]).modifier.kind == "Prefix" else 2
        assert decide(cfg, CraftContext(stage), [offer(mid) for mid in ids]) == expected


@pytest.fixture(scope="module")
def eyes():
    return GameVision()


def test_limited_supplies_and_names():
    assert CFG.plan(132, 120, 144) == (50, 5)
    assert CFG.plan(6, 5, 144) == (5, 1)
    assert replace(CFG, reroll_first=True).plan(6, 5, 144) == (2, 1)
    assert CFG.plan(40, 40, 9) == (9, 1)
    with pytest.raises(ValueError):
        Settings("руны", " Руны ")
    with pytest.raises(SafetyError):
        CFG.plan(5, 0, 10)


def test_resale_extra_roll_and_element_tiebreak():
    cfg = replace(CFG, priority=[9, 12, 11, 10, 56, 49], higher_extra_first=True, prefer_pairs=True)
    rows = [offer(9, 9), offer(12, 15), offer(11, 15)]
    assert decide(cfg, CraftContext(1), rows) == 1
    assert decide(replace(cfg, higher_extra_first=False), CraftContext(1), rows) == 0
    assert (
        decide(
            replace(cfg, priority=[49, 56]),
            CraftContext(2, [offer(12)]),
            [offer(49), offer(56), offer(60)],
        )
        == 1
    )


@pytest.mark.parametrize("extra", [9, 10, 11, 12])
def test_any_extra_on_fourth_even_with_custom_priority(extra):
    cfg = replace(CFG, priority=[3])
    ctx = CraftContext(4, [offer(10)])
    assert decide(cfg, ctx, [*NORMAL[:2], offer(extra)]) == 2
    assert decide(cfg, ctx, NORMAL) is None
    assert decide(cfg, ctx, NORMAL, rerolled=True) == 0


def test_pair_prefers_lightning_luck_only_with_lightning_extra():
    cfg = replace(CFG, priority=[24, 20], prefer_pairs=True, reroll_last=False)
    rows = [offer(24), offer(20), offer(3)]
    assert decide(cfg, CraftContext(4, [offer(9)]), rows) == 1
    assert decide(cfg, CraftContext(4, [offer(12)]), rows) == 0
    assert decide(cfg, CraftContext(4, [offer(9)]), [*rows[:2], offer(11)]) == 2


@pytest.mark.parametrize("stage", [2, 3])
def test_suffix_stage_rejects_extra_and_retries_without_clicking(stage):
    suffixes = [offer(56), offer(49), offer(70)]
    impossible = [offer(10), *suffixes[1:]]
    cfg = replace(CFG, reroll_second=True, reroll_third=True)
    with pytest.raises(SafetyError, match="суффиксы"):
        decide(cfg, CraftContext(stage), impossible)
    game, vision = Mock(), Mock()
    bot = Bot(game, cfg, vision)
    bot.choice_stage = stage
    bot.ready = Mock()
    vision.offers.side_effect = [impossible, suffixes]
    assert bot.read_options() == suffixes
    game.click.assert_not_called()


def test_only_first_and_last():
    for stage in range(1, 5):
        ctx = CraftContext(stage)
        rows = NORMAL if stage in (1, 4) else [offer(49), offer(58), offer(70)]
        assert (decide(CFG, ctx, rows) is None) == (stage == 4)
        assert (decide(replace(CFG, reroll_first=True), ctx, rows) is None) == (stage in (1, 4))
    with pytest.raises(SafetyError):
        decide(CFG, ctx, [*NORMAL[:2], offer(58, 8)])
    with pytest.raises(SafetyError):
        decide(CFG, ctx, [*NORMAL[:2], replace(offer(10), confidence=0.90)])
    assert decide(CFG, ctx, [offer(10, 9), offer(12, 14), offer(3)]) == 1


def test_stash_and_route(eyes):
    frame = read(21)
    assert eyes.panel(frame) == "stash"
    assert eyes.position(frame) == (43, 14)
    assert eyes.active_tab(frame) == 1
    assert eyes.stack(frame, STASH[0]) == 5
    assert len(eyes.cells(frame, STASH, "heart")) == 6
    assert len(eyes.cells(frame, PACK, "empty")) == 58
    assert eyes.tabs(read(20), ["2", "Руны"]) == [1, 10]
    assert eyes.interaction(read(5), "stash") == (912, 302)
    assert eyes.interaction(read(7), "well") == (1535, 259)
    assert eyes.position(read(7), True) == (137, -92)
    with pytest.raises(SafetyError):
        eyes.position(read(1))


def test_upper_tabs_without_side_list(eyes):
    # The first four buttons are fully visible on route 20. Simulate a centred
    # strip with no list, and use the selected "2" from route 21 after clicking.
    before = read(20)
    strip = before[125:165, 60:375].copy()
    before[125:165, :880] = 0
    before[125:165, 286:601] = strip
    before[120:475, 885:1036] = 0
    after = before.copy()
    after[160:165, 290:355] = 0
    after[125:165, 371:436] = read(21)[125:165, 65:130]
    assert eyes.tabs(before, ["1", "2", "3", "4"]) == [
        (323, 146),
        (403, 146),
        (483, 146),
        (563, 146),
    ]
    assert eyes.active_tab(before) == (323, 146)
    assert eyes.active_tab(after) == (403, 146)
    game = Mock()
    bot = Bot(game, Settings("1", "2"), eyes)
    game.frame.side_effect = [before, after, after, after]
    bot.tab(True)
    bot.tab(True)
    game.click.assert_called_once_with((403, 146))
    game.frame.side_effect = [before, before]
    with pytest.raises(SafetyError, match="не подтверждена"):
        bot.tab(True)
    with pytest.raises(SafetyError, match="Не видны"):
        eyes.tabs(before, ["1", "Руны"])
    after[125:165, 370:436] = before[125:165, 290:356]
    with pytest.raises(SafetyError, match="Повтор"):
        eyes.tabs(after, ["1", "2"])
    after[160:165, 290:355] = before[160:165, 290:355]
    with pytest.raises(SafetyError, match="активную"):
        eyes.active_tab(after)


def test_well_states(eyes):
    assert eyes.item(read(8), WELL) == "empty"
    assert eyes.item(read(6), WELL) == "heart"
    for n, kind, enabled in [
        (8, "reveal", False),
        (6, "reveal", True),
        (10, "confirm", False),
        (14, "confirm", True),
        (16, "reveal", False),
    ]:
        assert eyes.button(read(n)) == (kind, enabled)
    assert eyes.selected(read(14)) == [0]
    assert eyes.selected(read(10)) == []
    for i, n in enumerate([9, 11, 13, 15, 16]):
        assert eyes.revealed(read(n)) == i
    assert eyes.revealed(read(17)) == 4
    with pytest.raises(SafetyError):
        eyes.revealed(read(8))


@pytest.mark.parametrize(("frame_id", "count", "line_y"), [(13, 2, 188), (17, 4, 552)])
def test_wrapped_property_in_tooltip(eyes, frame_id, count, line_y):
    frame = read(frame_id)
    # Insert another physical line in the blue text, keeping the footer
    # and the remaining veiled properties together.
    frame[line_y + 30 :] = frame[line_y:-30].copy()
    frame[line_y : line_y + 30] = frame[line_y - 30 : line_y].copy()
    assert eyes.revealed(frame) == count
    frame[line_y : line_y + 30] = 0
    with pytest.raises(SafetyError):
        eyes.revealed(frame)


def test_no_input_after_denial(eyes):
    game = Mock()
    game.frame.return_value = read(6)
    game.approve.side_effect = SafetyError("Нет")
    with pytest.raises(SafetyError, match="Нет"):
        Bot(game, CFG, eyes).reveal(1)
    game.click.assert_not_called()


@pytest.mark.parametrize("state", ["delayed", "highlight", "missed", "foreign", "occupied"])
def test_stash_pickup_checked_before_deposit(eyes, state, tmp_path, monkeypatch):
    before = read(21)
    monkeypatch.chdir(tmp_path)
    src, dst = PACK[2], STASH[1]

    def paint(frame, point, pixels):
        x, y = point
        frame[y - 34 : y + 34, x - 34 : x + 34] = pixels

    def icon(frame, point, template):
        x, y = point
        h, w = template.shape[:2]
        frame[y : y + h, x : x + w] = template

    paint(before, src, 0)
    paint(before, dst, 0)
    icon(before, (src[0] - 20, src[1] - 22), eyes.heart)
    held = before.copy()
    paint(held, src, 0 if state == "delayed" else 45)
    if state in ("highlight", "occupied", "foreign"):
        icon(held, TRANSFER_PARK, eyes.omen if state == "foreign" else eyes.heart)
    if state == "occupied":
        icon(held, (dst[0] - 20, dst[1] - 22), eyes.heart)
    after = before.copy()
    paint(after, src, 0)
    icon(after, (dst[0] - 20, dst[1] - 22), eyes.heart)
    game = Mock()
    game.frame.side_effect = (
        [before, before, held, after]
        if state in ("delayed", "highlight")
        else [before] + [held] * 7
    )
    bot = Bot(game, CFG, eyes)
    if state in ("delayed", "highlight"):
        bot.transfer(src, dst, "heart", "stash")
        assert [c.args for c in game.click.call_args_list] == [(src,), (dst,)]
        game.pause.assert_called_once_with(0.2)
    else:
        with pytest.raises(SafetyError, match="Взятие предмета не подтверждено"):
            bot.transfer(src, dst, "heart", "stash")
        game.click.assert_called_once_with(src)
        assert (tmp_path / "logs/last-pickup-error.png").is_file()
    game.move.assert_called_once_with(TRANSFER_PARK)


def test_tooltip_retry_waits_for_current_stage_without_clicking():
    v, game = Mock(), Mock()
    v.revealed.side_effect = [SafetyError("Нет подсказки"), 0, 1]
    assert Bot(game, CFG, v).count(WELL, expected=1) == 1
    game.click.assert_not_called()


def test_stalled_path_stops_before_interaction(eyes):
    game = Mock()
    game.frame.side_effect = [read(21)] + [read(5)] * 5
    with pytest.raises(SafetyError, match="заблокирован"):
        Bot(game, replace(CFG, to_well=[(81, -25)]), eyes).travel("well")
    assert game.walk.call_count == 3
    game.click.assert_called_once_with((838, 91))


def test_no_reroll_if_button_missing(eyes):
    game = Mock()
    game.frame.return_value = read(12)
    with pytest.raises(SafetyError):
        Bot(game, CFG, eyes).choose(CraftContext(4), NORMAL)
    game.click.assert_not_called()


def test_single_reroll_and_separate_approval():
    v, game = Mock(), Mock()
    v.panel.return_value = "well"
    v.item.return_value = "heart"
    v.reroll.return_value = (720, 1040)
    v.selected.return_value = [0]
    v.button.side_effect = [("confirm", False)] * 4 + [("confirm", True)] * 3
    new = [offer(10), offer(8), offer(7)]
    v.offers.side_effect = [NORMAL, new, new, new, new]
    v.revealed.return_value = 4
    ctx = CraftContext(4)
    Bot(game, CFG, v).choose(ctx, NORMAL)
    assert [a.args[0] for a in game.click.call_args_list] == [(720, 1040), (835, 710), BUTTON]
    assert game.approve.call_count == 2
    assert ctx.selected == [new[0]]


def test_live_ocr_preprocessing(eyes):
    for n, ids in [(10, [3, 20, 10]), (12, [58, 69, 70]), (14, [37, 58, 49]), (15, [24, 12, 25])]:
        offers = eyes.offers(read(n))
        assert [o.modifier.id for o in offers] == ids
        assert all(o.confidence >= 0.92 for o in offers)


def test_resume_pending_does_not_reveal_again():
    v, game = Mock(), Mock()
    bot = Bot(game, CFG, v)
    bot.read_options = Mock(return_value=NORMAL)
    bot.choose = Mock(side_effect=SafetyError("выбор"))
    bot.reveal = Mock()
    with pytest.raises(SafetyError, match="выбор"):
        bot.finish(PACK[0], 3, True)
    bot.reveal.assert_not_called()
    game.click.assert_not_called()


def test_wait_for_text_does_not_click():
    game, v = Mock(), Mock()
    bot = Bot(game, CFG, v)
    bot.ready = Mock()
    v.offers.side_effect = [[replace(o, confidence=0.1) for o in NORMAL], NORMAL]
    assert bot.read_options() == NORMAL
    game.click.assert_not_called()


def test_well_panel_retry_is_bounded_and_stops_on_focus_loss():
    v, game = Mock(), Mock()
    v.panel.return_value = "unknown"
    bot = Bot(game, CFG, v)
    with pytest.raises(SafetyError, match="экран well"):
        bot.screen("well")
    assert game.frame.call_count == 9
    game.frame.reset_mock()
    game.frame.side_effect = SafetyError("фокус")
    with pytest.raises(SafetyError, match="фокус"):
        bot.screen("well")
    game.frame.assert_called_once()
    game.click.assert_not_called()


def test_fallback_ocr_on_selected_row(eyes, monkeypatch):
    from heartwell import game_vision

    recognize = game_vision.tesseract_ocr

    def obscure_first_pass(mask, lang="rus+eng", config="--psm 6"):
        return "" if lang == "rus+eng" else recognize(mask, lang, config)

    monkeypatch.setattr(game_vision, "tesseract_ocr", obscure_first_pass)
    result = eyes.offers(read(14))
    assert [(o.modifier.id, o.value) for o in result] == [(37, 8), (58, 1), (49, 3)]
    assert all(o.confidence >= 0.92 for o in result)


def test_last_stage_omen_and_reset(eyes):
    frame = read(22)
    assert eyes.reroll(frame) == (1159, 1018)
    assert eyes.stack(frame, PACK[12]) == 4
    assert eyes.active_omen(frame, PACK[12])
    assert not eyes.active_omen(read(21), STASH[0])
    assert decide(CFG, CraftContext(4), eyes.offers(frame)) is None
    game = Mock()
    Bot(game, CFG, eyes).set_omen(frame, True)
    game.click.assert_not_called()
    with pytest.raises(SafetyError):
        eyes.reroll(read(12))


def test_single_omen_with_glints(eyes):
    frame = read(22)
    x, y = PACK[12]
    roi = frame[y - 32 : y - 11, x - 33 : x - 12]
    roi[:] = 0
    roi[3:16, 8:10] = 255
    roi[4, 6:8] = 255
    roi[13, 12] = roi[15, 14] = 255
    assert eyes.stack(frame, PACK[12]) == 1
