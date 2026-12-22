"""Run production transfers, decisions and confirmations against a virtual client."""

from dataclasses import replace
from unittest.mock import Mock

import pytest

from heartwell.batch import Settings
from heartwell.catalog import load_catalog
from heartwell.controller import SafetyError
from heartwell.full_cycle import FullCycle
from heartwell.game_vision import BUTTON, PACK, ROWS, STASH, WELL
from heartwell.models import OfferedModifier
from heartwell.party import Trip, plan_load

CFG = Settings("2", "Руны", last_requires_first_extra=False, to_well=[(10, 0)], to_stash=[(0, 0)])
MODS = load_catalog()


def options(*ids):
    return [OfferedModifier(m, m.min_value or 1, 1, m.template) for m in (MODS[i - 1] for i in ids)]


NORMAL = options(3, 8, 7)
SUFFIX = options(49, 58, 70)
EXTRA = options(3, 10, 7)
RESET = options(3, 8, 17)
RESET_POINT = (1159, 1018)


class Client:
    def __init__(self, n=5, held=4):
        self.source = {p: ["heart", 0] for p in STASH[12 : 12 + n]}
        self.destination = {STASH[0]: ["heart", 4]}
        self.pack = {p: ["other", 0] for p in [PACK[1], PACK[13], PACK[25], PACK[37], *PACK[-2:]]}
        if held:
            self.pack[PACK[0]] = ["omen", held]
        self.tab = 1
        self.screen = "stash"
        self.hand = self.offers_now = self.row = self.active = None
        self.x = self.reveals = self.resets = self.consumed = 0
        self.visits, self.choices, self.approvals = [], [], []
        self.show_extra = False

    def grid(self, point):
        if point in STASH:
            assert self.screen == "stash"
            return self.source if self.tab == 1 else self.destination
        return self.pack

    def item(self, frame, point):
        return self.grid(point).get(point, ["empty"])[0]

    def cells(self, frame, grid, kind):
        return [p for p in grid if self.item(frame, p) == kind]

    def stack(self, frame, point):
        return self.grid(point)[point][1]

    def active_omen(self, frame, point):
        return self.active == point

    def frame(self):
        return self

    def tabs(self, frame, names):
        return [1, 10]

    def active_tab(self, frame):
        return self.tab

    def position(self, frame, field=False):
        return self.x, 0

    def panel(self, frame):
        return self.screen

    def walk(self, keys, duration):
        assert self.screen == "field"
        self.x += 10 if keys == "D" else -10

    def interaction(self, frame, dest):
        return dest

    def move(self, point):
        self.pointer = point

    def clear_hover(self):
        pass

    def pause(self, seconds):
        pass

    def approve(self, message):
        self.approvals.append(message)

    def revealed(self, frame):
        return self.grid(self.pointer)[self.pointer][1]

    def button(self, frame):
        if self.offers_now is not None:
            return ("confirm", self.row is not None)
        return ("reveal", WELL in self.pack and self.pack[WELL][1] < 4)

    def offers(self, frame):
        return self.offers_now

    def selected(self, frame):
        return [self.row]

    def reroll(self, frame):
        return RESET_POINT

    def click(self, point, right=False):
        if right:
            assert self.item(self, point) == "omen"
            self.active = point if not self.active else None
        elif point in [(838, 91), (996, 295)]:
            self.screen = "field"
        elif point in ("stash", "well"):
            self.screen = point
            self.visits.append(point)
        elif point[0] == 968:
            self.tab = round((point[1] - 139) / 31.5)
        elif point == BUTTON:
            assert self.screen == "well"
            if self.offers_now is None:
                self.reveals += 1
                if self.pack[WELL][1] in (1, 2):
                    self.offers_now = SUFFIX
                else:
                    self.offers_now = EXTRA if self.show_extra else NORMAL
                if self.active:
                    self.consumed += 1
                    self.pack[self.active][1] -= 1
                    if not self.pack[self.active][1]:
                        del self.pack[self.active]
                        self.active = None
            else:
                assert self.row is not None
                self.pack[WELL][1] += 1
                self.choices.append(self.row)
                self.row = self.offers_now = None
        elif point == RESET_POINT:
            self.resets += 1
            self.offers_now = RESET
        elif point[0] == 835 and point[1] in ROWS:
            self.row = ROWS.index(point[1])
        elif self.hand:
            assert self.item(self, point) == "empty"
            self.grid(point)[point] = self.hand
            self.hand = None
        else:
            self.hand = self.grid(point).pop(point)


def accept(game, stage, offers, suggestion, can_reset):
    return suggestion


def test_next_only_and_quick_transfer_relocates(tmp_path):
    c = Client(0, 1)
    c.screen, c.x = "well", 10
    c.pack[PACK[48]] = ["heart", 4]
    c.pack[PACK[49]] = ["heart", 4]
    c.pack[PACK[3]] = ["heart", 0]
    c.pack[PACK[4]] = ["heart", 0]

    def quick(p):
        c.pack[PACK[0] if p == WELL else WELL] = c.pack.pop(p)

    c.quick_click = Mock(side_effect=quick)
    c.move = Mock(wraps=c.move)
    bot = FullCycle(
        c, replace(CFG, quick_well=True), c, None, tmp_path / "trip.json", automatic=True
    )
    Trip(
        "2", "Руны", 4, False, shortage=3, slots=[48, 2, 3, 4], phase="craft", pending=[2, 3, False]
    ).save(bot.path)
    assert bot.run_next() == 1
    assert c.pack[PACK[0]] == ["heart", 4] and c.pack[PACK[4]] == ["heart", 0]
    assert Trip.read(bot.path, CFG).slots == [48, 49, 0, 4]
    assert c.quick_click.call_count == 2 and c.reveals == 4 and c.resets == 1
    assert c.consumed == 1 and not c.approvals
    moves = [call.args[0] for call in c.move.call_args_list]
    assert WELL not in moves and (1220, 1100) not in moves
    assert [p for p in moves if p in PACK] == [PACK[49], PACK[48], PACK[3], PACK[0]]


def runner(client, tmp_path, cfg=CFG, review=accept):
    return FullCycle(client, cfg, client, review, tmp_path / "trip.json")


def test_single_heart_trial(tmp_path):
    client = Client(0)
    bot = runner(client, tmp_path)
    with pytest.raises(SafetyError, match="сырое Сердце"):
        bot.run_all(single_heart=True)
    assert not bot.path.exists() and not client.visits
    bot.path.write_bytes(b"existing")
    with pytest.raises(SafetyError, match="сохранённую"):
        bot.run_all(single_heart=True)
    assert bot.path.read_bytes() == b"existing"
    single = Client(3)
    assert runner(single, tmp_path / "new").run_all(single_heart=True) == 1
    assert len(single.destination) == 2 and single.reveals == 4
    assert [p for p, item in single.source.items() if item[0] == "heart"] == STASH[13:15]


def test_trial_resume_only_its_own_checkpoint(tmp_path):
    client = Client(2)
    cfg = replace(CFG, resolution="1920x1080")
    bot = runner(client, tmp_path, cfg)
    bot.start()
    before = bot.path.read_bytes()
    with pytest.raises(SafetyError, match="пробному циклу"):
        bot.run_all(resume=True, single_heart=True)
    assert bot.path.read_bytes() == before and not client.visits
    bot.path.unlink()
    bot.start(single_heart=True)
    assert runner(client, tmp_path, cfg).run_all(resume=True, single_heart=True) == 1
    assert client.source[STASH[13]] == ["heart", 0]


@pytest.mark.parametrize("event", ["insert", "quick_insert", "reveal", "confirm"])
def test_first_throw_waits_for_animation_without_repeating_clicks(tmp_path, monkeypatch, event):
    c = Client(2, 2)
    elapsed = hidden_until = 0.0
    click, button = c.click, c.button

    def pause(seconds):
        nonlocal elapsed
        elapsed += seconds

    def animate(point, right=False):
        nonlocal hidden_until
        click(point, right)
        if not hidden_until and (
            (event == "insert" and point == WELL)
            or (event == "reveal" and point == BUTTON and c.reveals == 1)
            or (event == "confirm" and point == BUTTON and len(c.choices) == 1)
        ):
            hidden_until = elapsed + 12

    c.click, c.pause = animate, pause

    def quick_click(point):
        nonlocal hidden_until
        target = next(p for p in PACK if p not in c.pack) if point == WELL else WELL
        c.pack[target] = c.pack.pop(point)
        if target == WELL and not hidden_until:
            hidden_until = elapsed + 12

    c.quick_click = quick_click
    monkeypatch.setattr("heartwell.bot.monotonic", lambda: elapsed)
    c.panel = lambda frame: (
        "inventory" if event in {"insert", "confirm"} and elapsed < hidden_until else c.screen
    )
    item = c.item
    c.item = lambda frame, p: (
        "empty"
        if event == "quick_insert" and p == WELL and elapsed < hidden_until
        else item(frame, p)
    )
    c.button = lambda frame: ("unknown", False) if elapsed < hidden_until else button(frame)
    cfg = replace(CFG, prompt_mode="auto", speed=3, quick_well=event == "quick_insert")
    bot = runner(c, tmp_path, cfg, review=None)
    assert bot.run_all() == 2
    assert hidden_until > 0 and c.reveals == len(c.choices) == 8
    assert len(c.destination) == 3


@pytest.mark.parametrize("heart, expected_timeout", [(1, 15), (2, 1.6)])
def test_missing_well_times_out_according_to_heart(tmp_path, monkeypatch, heart, expected_timeout):
    c = Client(2, 2)
    elapsed, inserted, hidden_since = 0.0, 0, None
    click = c.click

    def pause(seconds):
        nonlocal elapsed
        elapsed += seconds

    def insert(point, right=False):
        nonlocal inserted, hidden_since
        dropping = point == WELL and c.hand is not None
        click(point, right)
        if dropping:
            inserted += 1
            if inserted == heart:
                hidden_since = elapsed

    c.click, c.pause = insert, pause
    c.panel = lambda frame: "inventory" if hidden_since is not None else c.screen
    monkeypatch.setattr("heartwell.bot.monotonic", lambda: elapsed)
    with pytest.raises(SafetyError, match="экран well"):
        runner(c, tmp_path).run_all()
    assert elapsed - hidden_since == pytest.approx(expected_timeout, abs=0.21)
    assert inserted == heart and c.reveals == (heart - 1) * 4


def test_last_reroll_uses_first_choice_of_each_heart_after_resume(tmp_path):
    c = Client(2, 2)
    cfg = Settings("2", "Руны", to_well=CFG.to_well, to_stash=CFG.to_stash)
    click = c.click
    paid = []

    def scripted_click(point, right=False):
        if point == BUTTON and c.offers_now is None:
            # First jewel gets extra at stage 1, second only at stage 4.
            c.show_extra = c.reveals in {0, 7}
            if c.active:
                paid.append(c.reveals + 1)
        click(point, right)

    c.click = scripted_click

    def pause(game, stage, offers, suggestion, can_reset):
        if stage == 2:
            raise SafetyError("pause")
        return suggestion

    with pytest.raises(SafetyError, match="pause"):
        runner(c, tmp_path, cfg, pause).run_all()
    assert runner(c, tmp_path, cfg).run_all(resume=True) == 2
    assert (c.reveals, c.consumed, c.resets) == (8, 1, 1)
    assert paid == [4]


def test_five_hearts_four_omens_manual_override(tmp_path):
    c = Client()
    items = {p: obj for p, obj in c.pack.items() if obj[0] == "other"}

    def override(game, stage, offers, suggestion, can_reset):
        return 2 if stage == 2 else suggestion

    bot = runner(c, tmp_path, review=override)
    assert bot.run_all() == 5
    assert (c.reveals, c.resets, c.consumed) == (20, 4, 4)
    assert c.choices[1::4] == [2] * 5
    assert c.visits == ["well", "stash"]
    assert c.pack == items and not c.source and c.hand is None
    assert list(c.destination.values()) == [["heart", 4]] * 6
    assert not bot.path.exists() and c.tab == 10
    assert "Не хватает 1" in c.approvals[0]
    assert sum("БЕЗ" in msg for msg in c.approvals) == 1


def test_several_trips_with_extra_and_leftovers(tmp_path):
    c = Client(5, 0)
    c.source[STASH[0]] = ["omen", 7]
    c.show_extra = True
    assert runner(c, tmp_path, replace(CFG, batch_size=2)).run_all() == 5
    assert c.visits == ["well", "stash"] * 3
    assert c.choices[::4] == c.choices[3::4] == [1] * 5
    assert c.consumed == 5 and c.resets == 0
    assert c.source == {STASH[0]: ["omen", 2]}
    assert c.active is None and len(c.destination) == 6


def test_custom_cells_in_multiple_trips_and_precise_return(tmp_path):
    c = Client(3, 2)
    c.pack[PACK[3]] = ["heart", 4]
    c.source[STASH[64]] = ["omen", 5]
    cfg = replace(
        CFG,
        source_map="." * 12 + "HH" + "." * 50 + "O" + "." * 79,
        destination_map="." * 142 + "HH",
        pack_map="." * 50 + "OH" + "." * 8,
        quick_well=True,
    )

    def quick(point):
        assert point == PACK[51]
        c.pack[WELL] = c.pack.pop(point)

    c.quick_click = quick
    bot = runner(c, tmp_path, cfg)
    assert bot.run_all() == 2
    assert c.visits == ["well", "stash"] * 2
    assert c.source == {STASH[14]: ["heart", 0], STASH[64]: ["omen", 3]}
    assert c.destination == {STASH[i]: ["heart", 4] for i in [0, 142, 143]}
    assert c.pack[PACK[0]] == ["omen", 2] and c.pack[PACK[3]] == ["heart", 4]
    assert c.resets == 2


def test_no_layout_lock_when_omen_and_heart_need_same_slot(tmp_path):
    c = Client(1, 0)
    c.source[STASH[0]] = ["omen", 1]
    bot = runner(c, tmp_path, replace(CFG, pack_map="A" + "." * 59))
    with pytest.raises(SafetyError, match="места"):
        bot.run_all()
    assert not bot.path.exists() and not c.visits


def test_block_active_reserved_omen(tmp_path):
    c = Client(1, 2)
    c.active = PACK[0]
    with pytest.raises(SafetyError, match="вне рабочей зоны"):
        runner(c, tmp_path, replace(CFG, pack_map="." + "A" * 59)).run_all()
    assert not c.visits and c.active == PACK[0]


@pytest.mark.parametrize(
    "stages", [(False, False, False, False), (False, True, True, False), (True, True, True, True)]
)
def test_individual_resets(tmp_path, stages):
    c = Client(1, 0)
    if any(stages):
        c.source[STASH[0]] = ["omen", sum(stages)]
    cfg = replace(
        CFG,
        reroll_first=stages[0],
        reroll_second=stages[1],
        reroll_third=stages[2],
        reroll_last=stages[3],
    )
    assert runner(c, tmp_path, cfg).run_all() == 1
    assert c.consumed == c.resets == stages[0] + stages[3]


@pytest.mark.parametrize(
    "question,count",
    [
        ("shortage", 1),
        ("reveal", 8),
        ("choice", 9),  # Eight reveals plus one new set after a reroll.
        ("reroll", 1),
        ("confirm", 8),
        ("start", 0),
    ],
)
def test_custom_questions(tmp_path, question, count):
    c = Client(2, 1)
    review = Mock(side_effect=accept)
    cfg = replace(CFG, prompt_mode="custom", questions=[question])
    assert runner(c, tmp_path, cfg, review).run_all() == 2
    assert review.call_count == (count if question == "choice" else 0)
    assert len(c.approvals) == (0 if question == "choice" else count)
    assert c.resets == 1 and len(c.choices) == 8


def test_auto_no_dialogs_and_faster_delay(tmp_path):
    c = Client(2, 1)
    c.pause = Mock()
    c.approve = Mock(side_effect=AssertionError("unexpected question"))
    review = Mock(side_effect=AssertionError("unexpected review"))
    cfg = replace(CFG, prompt_mode="auto", speed=2)
    assert runner(c, tmp_path, cfg, review).run_all() == 2
    assert c.resets == 1 and len(c.choices) == 8
    assert sum(call.args == (0.65,) for call in c.pause.call_args_list) == 9


def test_stop_on_shortage_and_layout_lock(tmp_path):
    c = Client(3, 1)
    bot = runner(c, tmp_path, replace(CFG, stop_on_shortage=True))
    with pytest.raises(SafetyError, match="Не хватает"):
        bot.run_all()
    assert not bot.path.exists() and not c.visits
    bot = runner(c, tmp_path)
    bot.start()
    with pytest.raises(SafetyError, match="раскладку"):
        Trip.read(bot.path, replace(CFG, pack_map="." + "A" * 59))
    assert Trip.read(bot.path, replace(CFG, priority=(49, 56))).remaining == 3


def test_resume_mid_trip_after_reset_without_second_payment(tmp_path):
    c = Client(3, 3)

    def stop(game, stage, offers, suggestion, can_reset):
        if game.reveals == 8 and offers == RESET:
            raise SafetyError("стоп")
        return suggestion

    with pytest.raises(SafetyError, match="стоп"):
        runner(c, tmp_path, review=stop).run_all()
    assert c.reveals == 8 and c.resets == 2 and c.consumed == 2
    assert runner(c, tmp_path).run_all(resume=True) == 3
    assert c.reveals == 12 and c.resets == 3 and c.consumed == 3
    assert len(c.destination) == 4


def test_decline_shortage_does_not_move_items(tmp_path):
    c = Client()
    c.approve = Mock(side_effect=SafetyError("нет"))
    with pytest.raises(SafetyError, match="нет"):
        runner(c, tmp_path).run_all()
    assert not c.visits and len(c.source) == 5 and not c.hand
    assert not (tmp_path / "trip.json").exists()


def test_not_enough_output_space(tmp_path):
    c = Client()
    c.destination = {p: ["other", 0] for p in STASH[:-4]}
    with pytest.raises(SafetyError, match="свободно 4"):
        runner(c, tmp_path).run_all()
    assert not c.visits and len(c.source) == 5


def test_resume_after_partial_unload(tmp_path):
    c = Client(3, 3)
    bot = runner(c, tmp_path)
    real = bot.transfer

    def interrupt(src, dst, kind, panel):
        if dst == STASH[2]:
            raise SafetyError("стоп")
        real(src, dst, kind, panel)

    bot.transfer = interrupt
    with pytest.raises(SafetyError, match="стоп"):
        bot.run_all()
    assert len(c.destination) == 2
    assert runner(c, tmp_path).run_all(True) == 2
    assert c.visits == ["well", "stash"] and len(c.destination) == 4


def test_empty_and_bad_progress(tmp_path):
    c = Client(0)
    bot = runner(c, tmp_path)
    assert bot.run_all() == 0
    assert not c.visits
    Trip("2", "Руны", 3, False, slots=[2, 2]).save(bot.path)
    with pytest.raises(SafetyError):
        bot.run_all(True)
    previous = bot.path.read_bytes()
    assert bot.run_all() == 0
    assert bot.path.read_bytes() == previous


def test_new_session_archives_old_only_after_checks(tmp_path):
    c = Client(1, 0)
    bot = runner(c, tmp_path, replace(CFG, stop_on_shortage=True))
    Trip("Сырьё", "Выход", 3, True).save(bot.path)
    previous = bot.path.read_bytes()
    with pytest.raises(SafetyError, match="Не хватает"):
        bot.run_all()
    assert bot.path.read_bytes() == previous
    assert not (tmp_path / "archive").exists()
    c.source[STASH[0]] = ["omen", 1]
    assert bot.run_all() == 1
    (backup,) = (tmp_path / "archive").glob("trip-*.json")
    assert backup.read_bytes() == previous
    assert not bot.path.exists()


def test_auto_resume_moved_finished_heart(tmp_path):
    c = Client(0, 0)
    c.screen, c.x = "well", 10
    c.pack[PACK[48]] = ["heart", 4]
    for i in [3, 4, 5]:
        c.pack[PACK[i]] = ["heart", 0]
    review = Mock(side_effect=AssertionError("unexpected review"))
    bot = FullCycle(c, CFG, c, review, tmp_path / "trip.json", automatic=True)
    Trip(
        "2", "Руны", 4, False, shortage=3, slots=[2, 3, 4, 5], phase="craft", pending=[2, 4, True]
    ).save(bot.path)
    assert bot.run_all(True) == 4
    assert c.reveals == 12 and len(c.destination) == 5
    assert not c.approvals and not c.resets
    review.assert_not_called()


def test_auto_resume_17_after_highlight_with_transient_failures(tmp_path):
    # Match the saved run: first Heart in the Well with stage two selected,
    # sixteen untouched Hearts, seven omens for the final stages.
    c = Client(0, 7)
    c.screen, c.x = "well", 10
    c.pack[WELL] = ["heart", 1]
    for i in range(3, 19):
        c.pack[PACK[i]] = ["heart", 0]
    c.offers_now, c.row = options(62, 51, 46), 2
    cfg = replace(CFG, prompt_mode="auto", speed=3, priority=[46, 51], quick_well=True)
    bot = runner(c, tmp_path, cfg)
    Trip(
        "2",
        "Руны",
        17,
        False,
        shortage=10,
        slots=list(range(2, 19)),
        phase="craft",
        pending=[2, 2, False],
    ).save(bot.path)
    failures = {"highlight": 2, "panel": 3, "reset": 1}
    original_panel, original_offers = c.panel, c.offers

    def panel(frame):
        if c.choices and failures["panel"]:
            failures["panel"] -= 1
            return "unknown"
        return original_panel(frame)

    def offers(frame):
        items = original_offers(frame)
        if c.row is not None and failures["highlight"]:
            failures["highlight"] -= 1
            return [*items[:2], replace(items[2], confidence=0.5)]
        if c.resets and failures["reset"]:
            failures["reset"] -= 1
            return NORMAL  # The animation still shows the pre-reset set.
        return items

    def quick(src):
        dst = next(p for p in PACK if p not in c.pack) if src == WELL else WELL
        assert dst not in c.pack
        c.pack[dst] = c.pack.pop(src)

    c.panel, c.offers, c.quick_click = panel, offers, quick
    c.click = Mock(wraps=c.click)
    assert bot.run_all(resume=True) == 17
    assert not any(failures.values()) and not c.approvals
    assert c.choices[0] == 2 and len(c.choices) == 67 and c.reveals == 66
    assert c.consumed == c.resets == 7
    assert sum(call.args[0] == BUTTON for call in c.click.call_args_list) == 133
    assert len(c.destination) == 18 and not bot.path.exists()
    assert all(item == ["heart", 4] for item in c.destination.values())


@pytest.mark.parametrize("failure", ["invalid", "changed", "other_row", "stop"])
def test_no_confirmation_on_unverified_highlight(tmp_path, failure):
    c = Client(1, 1)
    bot = runner(c, tmp_path, replace(CFG, prompt_mode="auto"))
    original = c.offers
    reads = []

    def offers(frame):
        if c.row is None:
            return original(frame)
        reads.append(c.row)
        if failure == "changed":
            return EXTRA
        if failure == "other_row":
            c.row = (c.row + 1) % 3
        if failure == "stop":
            c.pause = Mock(side_effect=SafetyError("F8"))
        return [replace(NORMAL[0], value=None), *NORMAL[1:]]

    c.offers = offers
    with pytest.raises(
        SafetyError,
        match={
            "invalid": "5 чтений",
            "changed": "изменились",
            "other_row": "Другая строка",
            "stop": "F8",
        }[failure],
    ):
        bot.run_all()
    assert len(reads) == (5 if failure == "invalid" else 1)
    assert c.reveals == 1 and not c.choices and c.resets == 0
    assert Trip.read(bot.path, bot.cfg).pending[1:] == [1, False]


def test_resume_with_highlight_allows_changing_choice(tmp_path):
    c = Client(1, 1)
    original = c.approve

    def decline(message):
        if "Закрепить" in message:
            raise SafetyError("отмена")
        original(message)

    c.approve = decline
    with pytest.raises(SafetyError, match="отмена"):
        runner(c, tmp_path).run_all()
    assert c.row == 0 and not c.choices
    c.approve = original

    def change(game, stage, offers, suggestion, can_reset):
        return 1 if stage == 1 else suggestion

    assert runner(c, tmp_path, review=change).run_all(True) == 1
    assert c.choices[0] == 1 and c.reveals == 4


def test_plan_stock_and_bag_limits():
    assert plan_load(CFG, 5, 10, 4, {}, True) == (5, [])
    assert plan_load(CFG, 5, 10, 4, {}, False) == (4, [])
    assert plan_load(CFG, 50, 5, 0, {1: 1, 2: 8}, True) == (4, [2])
    assert plan_load(CFG, 50, 5, 5, {1: 10}, False) == (5, [])
    with pytest.raises(SafetyError):
        plan_load(CFG, 5, 0, 4, {}, True)


def test_resume_after_player_manually_advanced(tmp_path):
    c = Client(1, 1)

    def pause(game, stage, offers, suggestion, can_reset):
        if stage == 2:
            raise SafetyError("пауза")
        return suggestion

    with pytest.raises(SafetyError, match="пауза"):
        runner(c, tmp_path, review=pause).run_all()
    c.click((835, ROWS[1]))
    c.click(BUTTON)
    c.click(BUTTON)
    assert runner(c, tmp_path).run_all(True) == 1
    assert c.reveals == 4 and c.choices[1] == 1


def test_resume_on_walk_and_after_drop(tmp_path):
    c = Client(2, 2)
    bot = runner(c, tmp_path)
    bot.open_panel = Mock(side_effect=SafetyError("выход"))
    with pytest.raises(SafetyError, match="выход"):
        bot.run_all()
    assert c.screen == "field" and c.x == 10
    assert Trip.read(bot.path, CFG).next_point == 1
    bot = runner(c, tmp_path)
    bot.deposit_done = Mock(side_effect=SafetyError("после переноса"))
    with pytest.raises(SafetyError, match="после переноса"):
        bot.run_all(True)
    assert c.reveals == 8 and len(c.destination) == 2
    assert runner(c, tmp_path).run_all(True) == 2
    assert c.visits == ["well", "stash"] and len(c.destination) == 3


def test_no_automatic_reroll_if_player_picks_row(tmp_path):
    c = Client(1, 1)

    def override(game, stage, offers, suggestion, can_reset):
        if stage == 4:
            assert suggestion is None and can_reset
            return 2
        return suggestion

    assert runner(c, tmp_path, review=override).run_all() == 1
    assert c.choices[-1] == 2 and c.resets == 0 and c.consumed == 1


def test_cancel_review_and_resume_with_current_offers(tmp_path):
    c = Client(1, 0)
    with pytest.raises(SafetyError, match="отмена"):
        runner(c, tmp_path, review=Mock(side_effect=SafetyError("отмена"))).run_all()
    assert c.reveals == 1 and not c.choices
    assert runner(c, tmp_path).run_all(True) == 1
    assert c.reveals == 4 and len(c.choices) == 4 and c.resets == 0


def test_regular_and_first_stage_single_remaining_omen(tmp_path):
    c = Client(1, 1)
    assert runner(c, tmp_path, replace(CFG, reroll_first=True)).run_all() == 1
    assert c.resets == 1 and c.consumed == 1
    assert "Этап 1" in c.approvals[1] and "БЕЗ" in c.approvals[1]
    assert any("Этап 4" in text and "Активировать" in text for text in c.approvals)


def test_capacity_with_a_full_tab(tmp_path):
    c = Client(132, 0)
    for p in STASH[:12]:
        c.source[p] = ["omen", 10]
    bot = runner(c, tmp_path)
    assert bot.run_all() == 132
    assert len(c.destination) == 133 and not c.source
    assert c.reveals == 528 and c.consumed == c.resets == 120
    assert c.visits == ["well", "stash"] * 3
