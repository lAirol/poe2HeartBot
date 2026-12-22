"""No real game, config, logs or keyboard input."""

import os
import sys

import pytest

pytest.importorskip("PySide6")
from PySide6.QtWidgets import QApplication, QMessageBox

from heartwell import gui
from heartwell.batch import Settings
from heartwell.editors import MODS
from heartwell.models import OfferedModifier
from heartwell.review import ReviewDialog


@pytest.fixture(scope="module")
def app():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    return QApplication.instance() or QApplication([])


@pytest.fixture
def panel(app, tmp_path):
    (tmp_path / "config").mkdir()
    gui.write_settings(
        tmp_path / "config/bot.json",
        Settings("2", "Руны", priority=[56, 60, 49], to_stash=[[1, 1]], to_well=[[2, 3]]),
    )
    w = gui.MainWindow(tmp_path)
    yield w
    w.close()


def test_edit_save_reload(panel):
    w = panel
    grid = w.pack_map
    grid.brush.button(1).click()
    grid.table.verticalHeader().sectionClicked.emit(0)
    grid.brush.button(3).click()
    grid.table.horizontalHeader().sectionClicked.emit(11)
    grid.table.cellPressed.emit(0, 0)
    assert grid.value() == ("." + "O" * 10 + "." + ("A" * 11 + ".") * 4)
    w.to_well.add(5, 7)
    w.to_well.shift(-1)
    w.source.setText("Сердца")
    assert not w.stages[1].isEnabled()
    w.stages[0].click()
    w.priority.ranked.setCurrentRow(2)
    w.priority.shift(-100)
    w.priority.search.setText("свирепость при")
    w.priority.add()
    assert w.save()
    config = Settings.load(w.config)
    assert config.source == "Сердца"
    assert config.stages == (True, False, False, True)
    assert config.priority == [49, 56, 60, 46]
    assert config.to_well == [[5, 7], [2, 3]]
    assert config.pack_map == grid.value()
    w.load(config)
    assert w.settings() == config


def test_preview_and_priority(panel):
    preview = panel.preview
    assert preview.evaluate()[0] == 2
    preview.stage.setValue(2)
    for (c, _), mid in zip(preview.inputs, [60, 56, 49]):
        assert c.findData(10) == -1
        c.setCurrentIndex(c.findData(mid))
    assert preview.evaluate()[0] == 1
    preview.stage.setValue(4)
    for (c, _), mid in zip(preview.inputs, [3, 20, 7]):
        assert c.findData(56) == -1
        c.setCurrentIndex(c.findData(mid))
    expected = preview.evaluate()[0]
    assert expected is not None
    panel.last_requires_first_extra.click()
    assert preview.evaluate() == (None, None)
    preview.used.setChecked(True)
    assert preview.evaluate()[0] == expected
    preview.restart()
    for _ in range(5):
        preview.advance()
    assert len(preview.ctx.selected) == 4
    assert panel.process is None


def test_affix_tabs_move_only_visible_priorities(panel):
    p = panel.priority
    p.load([3, 56, 9, 60])
    p.groups.setCurrentIndex(1)
    assert p.ranked.item(1).isHidden()
    assert all(
        MODS[p.pool.item(i).data(gui.Qt.UserRole)].kind == "Prefix" for i in range(p.pool.count())
    )
    p.ranked.setCurrentRow(2)
    p.shift(-1)
    assert p.value() == [9, 56, 3, 60]
    p.groups.setCurrentIndex(2)
    assert p.ranked.item(0).isHidden()
    p.prefer_pairs.setChecked(True)
    assert panel.settings().prefer_pairs


def test_complete_resale_order_is_searchable_and_editable(panel):
    from heartwell.catalog import resale_order

    p = panel.priority
    order = resale_order()
    assert len(order) == len(set(order)) == len(MODS)
    assert {MODS[mid].kind for mid in order[:35]} == {"Prefix"}
    assert {MODS[mid].kind for mid in order[35:]} == {"Suffix"}
    p.show_order(order)
    p.groups.setCurrentIndex(2)
    p.search.setText("#49")
    i = p.value().index(49)
    assert not p.ranked.item(i).isHidden() and p.ranked.item(i).text().startswith("03 ")
    p.ranked.setCurrentRow(i)
    p.shift(-100)
    assert p.value()[35] == 49 and p.value()[:35] == order[:35]
    p.higher_extra_first.setChecked(True)
    assert panel.save() and Settings.load(panel.config).higher_extra_first


def test_review_groups_keep_original_game_row(app):
    offers = [OfferedModifier(MODS[mid], 1, 1, MODS[mid].template) for mid in (49, 20, 70)]
    dialog = ReviewDialog(3, offers, 1, False, (9,))
    assert dialog.layout().indexOf(dialog.buttons[1]) < dialog.layout().indexOf(dialog.buttons[0])
    assert "В паре" in dialog.buttons[1].accessibleName()
    dialog.buttons[0].click()
    assert dialog.choice == 0
    dialog.close()


def test_launch_command():
    args = gui.live_args(2, True, "profile.json")
    assert args[-3:] == ["--resume-batch", "--next", "--auto"]
    assert gui.live_args(0, False, "profile.json")[-1] == "--all"
    assert gui.live_args(0, False, "profile.json", custom=True)[-1] == "--custom"


@pytest.mark.parametrize("size", ["1920x1080", "1920x1200", "2560x1600"])
def test_resolution_preference_can_be_saved_before_calibration(panel, size):
    assert panel.resolution.currentData() == "2560x1440"
    panel.resolution.setCurrentIndex(panel.resolution.findData(size))
    panel.prompt_group.button(1).click()
    assert not panel.start_btn.isEnabled()
    assert panel.save()
    cfg = Settings.load(panel.config)
    assert cfg.resolution == size
    panel.resolution.setCurrentIndex(panel.resolution.findData("2560x1440"))
    assert panel.start_btn.isEnabled()
    panel.load(cfg)
    assert panel.resolution.currentData() == size and not panel.start_btn.isEnabled()


@pytest.mark.parametrize("index,flag", [(1, "--auto"), (2, "--custom")])
def test_direct_launch_remembers_mode_and_speed(panel, monkeypatch, index, flag):
    def unexpected(*args):
        pytest.fail(str(args))

    def dry_start(process, program, args):
        assert flag in args
        assert program == sys.executable

    monkeypatch.setattr(QMessageBox, "question", unexpected)
    monkeypatch.setattr(QMessageBox, "warning", unexpected)
    monkeypatch.setattr(gui.QProcess, "start", dry_start)
    panel.prompt_group.button(index).click()
    for key, check in panel.questions.items():
        check.setChecked(key == "choice")
    panel.speed.setValue(20)
    panel.launch()
    assert panel.process is not None
    panel.finished(0)
    cfg = Settings.load(panel.config)
    assert cfg.speed == 2
    assert cfg.prompts == ({"choice"} if index == 2 else set())
    assert panel.settings() == cfg


def test_child_log_no_game(panel, monkeypatch):
    gui.Trip("Старое", "Готово", 2, True).save(panel.trip)
    panel.mode.setCurrentIndex(0)
    panel.preset()
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: pytest.fail(str(args[-1])))
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.Yes)
    monkeypatch.setattr(
        gui, "live_args", lambda *args, **kwargs: ["-X", "utf8", "-c", "print('Проверка окна')"]
    )
    assert sys.executable
    panel.launch()
    process = panel.process
    assert process.waitForFinished(5000)
    assert panel.process is None
    assert "Проверка окна" in panel.log.toPlainText()
    assert panel.start_btn.isEnabled()
