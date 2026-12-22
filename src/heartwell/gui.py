"""Heartwell desktop panel. Only an explicit launch starts the live CLI."""

from __future__ import annotations

import codecs
import json
import sys
from dataclasses import asdict
from pathlib import Path
from uuid import uuid4

from PySide6.QtCore import QLockFile, QProcess, QProcessEnvironment, Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSlider,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from .batch import (
    DESTINATION,
    INVENTORY,
    LIVE_RESOLUTION,
    PROMPT_MODES,
    QUESTIONS,
    RESOLUTIONS,
    SOURCE,
    Settings,
)
from .editors import GridEditor, Preview, Priorities, Route, button, label, row, spin
from .party import Trip

STYLE = """
QWidget {background:#10151e;color:#e4ebf7;font:10pt "Segoe UI"}
QLabel {background:transparent}
#brand {font:700 19pt "Segoe UI";color:#76e4bf}
#section {font:600 11pt "Segoe UI";color:#d9e7f7}
#hint {color:#a2b3c9}
#gold {color:#ffd18b;font:600 11pt "Segoe UI"}
#status {color:#70ddba}
QGroupBox {border:1px solid #2d394c;border-radius:9px;margin-top:13px;padding:15px 6px 6px;font-weight:600}
QGroupBox::title {subcontrol-origin:margin;left:12px;padding:0 6px;color:#89cbdc}
QTabWidget::pane {border:1px solid #2d394c;border-radius:6px;padding:7px}
QTabBar::tab {padding:10px 14px;color:#acbdd3;background:#151d29;border-bottom:2px solid #263246}
QTabBar::tab:selected {color:#80edc7;background:#1a2d34;border-bottom:2px solid #69d9b4}
QTabBar::tab:hover {background:#203344}
QPushButton,QLineEdit,QSpinBox,QDoubleSpinBox,QComboBox {background:#1c2736;border:1px solid #36455c;border-radius:6px;padding:6px 9px;min-height:19px}
QPushButton {font-weight:600}
QPushButton:hover {background:#29394d;border-color:#70d9bc}
QPushButton:pressed {background:#31475c}
QPushButton:checked {background:#215448;color:#a7fce0;border:1px solid #6cddbb}
QSlider::groove:horizontal {height:6px;border-radius:3px;background:#30445b}
QSlider::sub-page:horizontal {background:#55b99c;border-radius:3px}
QSlider::handle:horizontal {width:16px;margin:-5px 0;border-radius:8px;background:#80edc7}
QPushButton#primary {color:#0b211e;background:#6cddbb;border-color:#6cddbb}
QPushButton#primary:hover {background:#99f6d6}
QPushButton#stop {color:#ffa598;border-color:#914a4a}
QPushButton:disabled,QPushButton#stop:disabled,QPushButton#primary:disabled {color:#61738b;border-color:#253044;background:#17202b}
QLineEdit:focus,QSpinBox:focus,QComboBox:focus {border-color:#7dddbd}
QListWidget,QTableWidget,QPlainTextEdit {border:1px solid #303e51;border-radius:6px;background:#0b1018;gridline-color:#10151e;selection-background-color:#24584e;selection-color:#effff9}
QListWidget::item {padding:6px;border-bottom:1px solid #192330}
QListWidget::item:hover {background:#213047}
QListWidget::item:selected {background:#235348}
QPlainTextEdit {padding:8px;font:10pt "Consolas"}
QHeaderView::section,QTableCornerButton::section {background:#202c3b;color:#b1c4dc;border:1px solid #151b27;padding:3px}
QHeaderView::section:hover {background:#376056}
QCheckBox {spacing:8px;padding:3px}
QToolTip {background:#293549;color:white;padding:4px}
QScrollArea {border:none}
"""

ERRORS = (OSError, ValueError, TypeError, RuntimeError)


def write_settings(path, cfg):
    tmp = path.with_name(path.name + "." + uuid4().hex + ".tmp")
    tmp.write_text(json.dumps(asdict(cfg), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def live_args(mode, automatic, config, *, custom=False):
    args = ["-X", "utf8", "-u", "-m", "heartwell.cli", "--live", "--settings", str(config)]
    args += [["--all"], ["--resume-batch"], ["--resume-batch", "--next"]][mode]
    return args + (["--auto"] if automatic else ["--custom"] if custom else [])


class MainWindow(QMainWindow):
    def __init__(self, root):
        super().__init__()
        self.base = Path(root).resolve()
        self.config = self.base / "config/bot.json"
        self.trip = self.base / "logs/trip.json"
        self.process = None
        self.setWindowTitle("Heartwell  ·  Колодец душ")
        self.resize(1130, 820)
        self.setStyleSheet(STYLE)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        self.setCentralWidget(scroll)
        body = QWidget()
        scroll.setWidget(body)
        main = QVBoxLayout(body)
        main.setContentsMargins(20, 14, 20, 14)
        main.setSpacing(12)
        self.status = label("", "status")
        self.actions = QWidget()
        self.actions.setLayout(
            row(
                button("Открыть профиль", self.import_file),
                button("Экспорт", self.export_file),
                button("Сохранить", self.save, "primary"),
            )
        )
        main.addLayout(row(label("HEARTWELL", "brand"), None, self.actions))
        self.tabs = QTabWidget()
        main.addWidget(self.tabs, 1)
        self.tabs.addTab(self.dashboard(), "Запуск")
        self.tabs.addTab(self.layouts(), "Ячейки")
        self.priority = Priorities()
        self.tabs.addTab(self.priority, "Приоритеты")
        self.preview = Preview(self.settings)
        self.tabs.addTab(self.preview, "Проверка выбора")
        self.tabs.addTab(self.routes(), "Маршрут WASD")
        self.tabs.currentChanged.connect(self.tab_changed)
        self.stop_btn = button("Стоп  ·  F8", self.stop, "stop")
        self.stop_btn.setFixedWidth(150)
        self.stop_btn.setEnabled(False)
        main.addLayout(row(self.status, self.stop_btn))
        QShortcut(QKeySequence.Save, self, activated=self.save)
        QShortcut(QKeySequence("F8"), self, activated=self.stop)
        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self.refresh)
        self.mode.setCurrentIndex(int(self.trip.exists()))
        try:
            self.load(Settings.load(self.config))
            self.status.setText("Настройки загружены  ·  Бот остановлен")
        except ERRORS as e:
            self.load(Settings("2", "Руны"))
            self.status.setText(f"Не удалось загрузить профиль. {e}")
        self.refresh()

    def dashboard(self):
        page = QWidget()
        columns = QHBoxLayout(page)
        left = QVBoxLayout()
        columns.addLayout(left, 4)
        group = QGroupBox("Партия")
        form = QFormLayout(group)
        form.setVerticalSpacing(9)
        self.source = QLineEdit()
        self.destination = QLineEdit()
        self.batch_size = spin(1, 50, 50)
        self.batch_size.setSuffix("  Сердец")
        form.addRow("Откуда брать", self.source)
        form.addRow("Куда класть", self.destination)
        form.addRow("Лимит за рейс", self.batch_size)
        self.quick = QCheckBox("Ctrl + ЛКМ у Колодца")
        form.addRow(self.quick)
        form.addRow(
            label(
                "Для точной раскладки возврат идёт по ячейкам. Лимит за рейс не ограничивает всю партию."
            )
        )
        left.addWidget(group)
        group = QGroupBox("Предзнаменования")
        options = QVBoxLayout(group)
        options.addWidget(label("Этапы со сбросом, если нет экстра"))
        self.stages = [QCheckBox(str(i)) for i in range(1, 5)]
        options.addLayout(row(*self.stages))
        for i in (1, 2):
            self.stages[i].setEnabled(False)
        options.addWidget(
            label("Экстра возможна на 1-м и 4-м. На 2-м и 3-м раскрываются суффиксы.")
        )
        self.last_requires_first_extra = QCheckBox("Сброс на 4-м только при экстре на 1-м")
        options.addWidget(self.last_requires_first_extra)
        self.strict = QCheckBox("Стоп при нехватке запаса")
        options.addWidget(self.strict)
        self.cost = label("", "gold")
        options.addWidget(self.cost)
        for w in self.stages:
            w.toggled.connect(self.update_cost)
        options.addWidget(
            label(
                "Предзнаменование активируется до раскрытия. Стоп при нехватке действует в любом режиме."
            )
        )
        left.addWidget(group)
        speed_group = QGroupBox("Скорость действий")
        speed_layout = QVBoxLayout(speed_group)
        self.speed = QSlider(Qt.Horizontal)
        self.speed.setRange(5, 30)
        self.speed.setPageStep(5)
        self.speed_label = label("", "gold")
        self.speed_label.setFixedWidth(58)
        self.speed.valueChanged.connect(lambda n: self.speed_label.setText(f"×{n / 10:.1f}"))
        speed_layout.addLayout(row(self.speed, self.speed_label))
        presets = QHBoxLayout()
        for n in (10, 15, 20, 30):
            presets.addWidget(
                button(f"×{n / 10:g}", lambda checked=False, n=n: self.speed.setValue(n))
            )
        speed_layout.addLayout(presets)
        speed_layout.addWidget(label("Мышь и паузы от ×0,5 до ×3. Скорость WASD не меняется."))
        left.addWidget(speed_group)
        left.addStretch()
        right = QVBoxLayout()
        columns.addLayout(right, 6)
        self.progress = label("", "gold")
        right.addWidget(self.progress)
        self.mode = QComboBox()
        self.mode.addItems(
            [
                "Новая партия из тайника",
                "Продолжить партию до выгрузки",
                "Одно Сердце у Колодца • из сохранения",
            ]
        )
        right.addWidget(self.mode)
        self.controls = QGroupBox("Режим работы")
        controls = QVBoxLayout(self.controls)
        display = QFormLayout()
        self.resolution = QComboBox()
        for key, caption in RESOLUTIONS.items():
            suffix = "" if key == LIVE_RESOLUTION else " · ожидает калибровки"
            self.resolution.addItem(caption + suffix, key)
        display.addRow("Разрешение игры", self.resolution)
        controls.addLayout(display)
        modes = QHBoxLayout()
        self.prompt_group = QButtonGroup(self)
        for i, caption in enumerate(
            ("С подтверждением", "Сам · без вопросов", "Настроить вопросы")
        ):
            option = QPushButton(caption)
            option.setCheckable(True)
            self.prompt_group.addButton(option, i)
            modes.addWidget(option)
        controls.addLayout(modes)
        self.custom_box = QWidget()
        checks = QGridLayout(self.custom_box)
        checks.setContentsMargins(0, 0, 0, 0)
        self.questions = {}
        captions = ("Старт", "Нехватка запаса", "Раскрытие", "Выбор мода", "Реролл", "Закрепление")
        for i, (key, caption) in enumerate(zip(QUESTIONS, captions, strict=True)):
            check = QCheckBox(caption)
            self.questions[key] = check
            checks.addWidget(check, i // 3, i % 3)
            check.toggled.connect(self.update_prompts)
        controls.addWidget(self.custom_box)
        self.prompt_hint = label("", "gold")
        controls.addWidget(self.prompt_hint)
        right.addWidget(self.controls)
        right.addWidget(
            label(
                "После старта переключись в игру за 15 секунд. Для одного Сердца нужен открытый Колодец. F8 или Esc в игре — остановка."
            )
        )
        self.start_btn = button("Запустить в игре", self.launch, "primary")
        self.resolution.currentIndexChanged.connect(self.update_prompts)
        self.prompt_group.idClicked.connect(self.update_prompts)
        right.addWidget(self.start_btn)
        right.addLayout(
            row(label("Журнал", "section"), None, button("Последний запуск", self.tail))
        )
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(600)
        self.log.setPlaceholderText("Здесь появятся этапы, решения и причины остановки.")
        right.addWidget(self.log, 1)
        return page

    def update_prompts(self):
        index = self.prompt_group.checkedId()
        custom = index == 2
        self.custom_box.setVisible(custom)
        silent = index == 1 or (custom and not any(w.isChecked() for w in self.questions.values()))
        if silent:
            hint = "Бот сам выбирает и закрепляет свойства. Выбор необратим."
        elif custom:
            hint = "Спрашивать только об отмеченных действиях. Остальное — автоматически."
        else:
            hint = "Спрашивать перед каждым этапом и показывать выбор мода."
        self.prompt_hint.setText(hint)
        direct = silent or (custom and not self.questions["start"].isChecked())
        self.start_btn.setText(
            "Запустить сразу · без вопросов"
            if silent
            else "Запустить сразу · свои вопросы"
            if direct
            else "Запустить в игре"
        )
        if self.resolution.currentData() != LIVE_RESOLUTION:
            self.start_btn.setText("Для запуска нужна калибровка разрешения")
        self.start_btn.setEnabled(
            self.process is None and self.resolution.currentData() == LIVE_RESOLUTION
        )

    def update_cost(self):
        self.cost.setText(f"На одно Сердце  ·  до {sum(w.isChecked() for w in self.stages)} шт.")

    def layouts(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.addWidget(
            label(
                "Выбери назначение справа, нажми на ячейку или номер ряда / столбца. Обход слева направо, сверху вниз."
            )
        )
        tabs = QTabWidget()
        layout.addWidget(tabs)
        self.source_map = GridEditor(
            SOURCE,
            "Отсюда забираются закрытые Сердца и стопки. Остатки вернутся в свободные ячейки П или А.",
        )
        self.pack_map = GridEditor(
            INVENTORY,
            "Места П заполняются раньше общих. Готовое Сердце возвращается на место сырого при ограниченной сетке.",
        )
        self.destination_map = GridEditor(
            DESTINATION,
            "Сюда бот кладёт готовые Сердца. До запуска должно хватать пустых мест на всю партию.",
        )
        tabs.addTab(self.source_map, "Сырьё  ·  12 × 12")
        tabs.addTab(self.pack_map, "Инвентарь  ·  12 × 5")
        tabs.addTab(self.destination_map, "Готовые  ·  12 × 12")
        layout.addLayout(
            row(
                button("Шаблон • ряд в тайнике, 5 мест в инвентаре", self.preset),
                button("Вернуть сохранённые сетки", self.restore_grids),
                None,
            )
        )
        return page

    def preset(self):
        self.source_map.load("O" * 12 + "H" * 132)
        self.pack_map.load("O" * 5 + "H" * 55)
        self.status.setText("Шаблон применён к сырью и инвентарю. Сетка выгрузки не менялась.")

    def restore_grids(self):
        try:
            cfg = Settings.load(self.config)
            self.source_map.load(cfg.source_map)
            self.pack_map.load(cfg.pack_map)
            self.destination_map.load(cfg.destination_map)
            self.status.setText("Восстановлены сетки из config/bot.json")
        except ERRORS as e:
            QMessageBox.warning(self, "Ошибка чтения", str(e))

    def routes(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.addWidget(
            label(
                "Координаты мини-карты относительно ориентира, от −165 до 165. Это не пиксели экрана. Меняй только для проверенного маршрута."
            )
        )
        self.to_well = Route("Тайник → Колодец")
        self.to_stash = Route("Колодец → Тайник")
        layout.addLayout(row(self.to_well, self.to_stash))
        return page

    def tab_changed(self, index):
        if index == 0:
            self.refresh()
        self.preview.invalidate()

    def load(self, cfg):
        self.source.setText(cfg.source)
        self.destination.setText(cfg.destination)
        self.batch_size.setValue(cfg.batch_size)
        self.quick.setChecked(cfg.quick_well)
        self.priority.prefer_pairs.setChecked(cfg.prefer_pairs)
        self.priority.higher_extra_first.setChecked(cfg.higher_extra_first)
        self.last_requires_first_extra.setChecked(cfg.last_requires_first_extra)
        self.strict.setChecked(cfg.stop_on_shortage)
        for w, v in zip(self.stages, cfg.stages):
            w.setChecked(v)
        self.update_cost()
        for key in ("source_map", "destination_map", "pack_map", "to_well", "to_stash", "priority"):
            getattr(self, key).load(getattr(cfg, key))
        self.preview.invalidate()
        self.speed.setValue(round(cfg.speed * 10))
        self.resolution.setCurrentIndex(self.resolution.findData(cfg.resolution))
        self.prompt_group.button(PROMPT_MODES.index(cfg.prompt_mode)).setChecked(True)
        for key, check in self.questions.items():
            check.setChecked(key in cfg.questions)
        self.update_prompts()

    def settings(self):
        a, b, c, d = [w.isChecked() for w in self.stages]
        return Settings(
            self.source.text().strip(),
            self.destination.text().strip(),
            batch_size=self.batch_size.value(),
            priority=self.priority.value(),
            prefer_pairs=self.priority.prefer_pairs.isChecked(),
            higher_extra_first=self.priority.higher_extra_first.isChecked(),
            reroll_first=a,
            reroll_second=b,
            reroll_third=c,
            reroll_last=d,
            last_requires_first_extra=self.last_requires_first_extra.isChecked(),
            quick_well=self.quick.isChecked(),
            stop_on_shortage=self.strict.isChecked(),
            speed=self.speed.value() / 10,
            resolution=self.resolution.currentData(),
            prompt_mode=PROMPT_MODES[self.prompt_group.checkedId()],
            questions=tuple(k for k, w in self.questions.items() if w.isChecked()),
            source_map=self.source_map.value(),
            pack_map=self.pack_map.value(),
            destination_map=self.destination_map.value(),
            to_well=self.to_well.value(),
            to_stash=self.to_stash.value(),
        )

    def refresh(self):
        if not self.trip.exists():
            self.progress.setText("Нет активной партии")
            return
        try:
            data = json.loads(self.trip.read_text(encoding="utf-8"))
            phase = {"craft": "Колодец", "loading": "Загрузка", "unload": "Выгрузка"}[data["phase"]]
            pending = data.get("pending")
            stage = f"  ·  этап {pending[1]}/4" if pending else ""
            self.progress.setText(
                f"{data['source']} → {data['destination']}   ·   {phase}{stage}   ·   осталось выгрузить {data['remaining']}"
            )
        except (*ERRORS, KeyError, IndexError):
            self.progress.setText("Не удалось прочитать сохранение")

    def tail(self):
        try:
            with (self.base / "logs/live.log").open("rb") as f:
                f.seek(max(0, f.seek(0, 2) - 50000))
                lines = f.read().decode("utf-8", errors="replace").splitlines()
            self.log.setPlainText("\n".join(lines[-140:]))
            self.log.verticalScrollBar().setValue(self.log.verticalScrollBar().maximum())
        except OSError as e:
            self.log.appendPlainText(str(e))

    def import_file(self):
        name, _ = QFileDialog.getOpenFileName(
            self, "Открыть профиль", str(self.config.parent), "JSON (*.json)"
        )
        if name:
            try:
                self.load(Settings.load(Path(name)))
                self.status.setText("Профиль открыт. Для применения сохрани его.")
            except ERRORS as e:
                QMessageBox.warning(self, "Профиль не открыт", str(e))

    def export_file(self):
        name, _ = QFileDialog.getSaveFileName(
            self, "Экспорт", str(self.config.with_name("profile.json")), "JSON (*.json)"
        )
        if name:
            try:
                path = Path(name).resolve()
                if path in (self.config, self.trip) or path.is_relative_to(self.trip.parent):
                    raise ValueError("Выбери отдельный профиль вне журнала и основного конфига")
                write_settings(path, self.settings())
                self.status.setText(f"Экспортировано в {path.name}")
            except ERRORS as e:
                QMessageBox.warning(self, "Ошибка экспорта", str(e))

    def save(self):
        if self.process is not None:
            return
        try:
            cfg = self.settings()
            if self.mode.currentIndex() != 0 and self.trip.exists():
                Trip.read(self.trip, cfg)
            if not cfg.to_stash or not cfg.to_well:
                raise ValueError("Задай оба маршрута на вкладке WASD")
            write_settings(self.config, cfg)
            self.priority.original = list(cfg.priority)
            self.status.setText("Сохранено  ·  config/bot.json")
            return cfg
        except ERRORS as e:
            QMessageBox.warning(
                self, "Настройки не сохранены", str(e) + "\nМожно экспортировать отдельный профиль."
            )

    def launch(self):
        if self.process is not None or self.resolution.currentData() != LIVE_RESOLUTION:
            return
        mode = self.mode.currentIndex()
        try:
            cfg = self.settings()
            if mode:
                trip = Trip.read(self.trip, cfg)
                if mode == 2 and trip.phase != "craft":
                    raise ValueError("Партия не у Колодца. Выбери продолжение всей партии.")
            if not cfg.to_stash or not cfg.to_well:
                raise ValueError("Задай оба маршрута")
        except ERRORS as e:
            QMessageBox.warning(self, "Запуск отменён", str(e))
            return
        detail = self.prompt_hint.text()
        if mode == 0 and self.trip.exists():
            detail += "\nПосле проверки новая партия заменит старую. Копия — в logs/archive."
        if "start" in cfg.prompts and (
            QMessageBox.question(
                self,
                "Живой запуск",
                f"{self.mode.currentText()}\n{cfg.source} → {cfg.destination}  ·  до {cfg.batch_size} за рейс\n"
                f"{detail}\nСохранить настройки и начать ввод в игре?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            != QMessageBox.Yes
        ):
            return
        if not self.save():
            return
        try:
            self.trip.parent.mkdir(exist_ok=True)
        except OSError as e:
            QMessageBox.warning(self, "Нет доступа к журналу", str(e))
            return
        self.stop_file = self.trip.with_name(f"stop-{uuid4().hex}.flag")
        proc = self.process = QProcess(self)
        env = QProcessEnvironment.systemEnvironment()
        env.insert("HEARTWELL_STOP_FILE", str(self.stop_file))
        proc.setProcessEnvironment(env)
        proc.setWorkingDirectory(str(self.base))
        proc.setProcessChannelMode(QProcess.MergedChannels)
        self.decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        proc.readyReadStandardOutput.connect(self.output)
        proc.finished.connect(self.finished)
        proc.errorOccurred.connect(self.process_error)
        self.actions.setEnabled(False)
        for i in range(1, self.tabs.count()):
            self.tabs.setTabEnabled(i, False)
        for widget in (
            self.source,
            self.destination,
            self.batch_size,
            self.quick,
            self.strict,
            self.last_requires_first_extra,
            self.stages[0],
            self.stages[3],
            self.mode,
            self.controls,
            self.speed.parentWidget(),
            self.start_btn,
        ):
            widget.setEnabled(False)
        self.stop_btn.setEnabled(True)
        self.status.setText("Переключись в игру за 15 секунд   ·   F8 для остановки")
        self.log.clear()
        self.timer.start()
        args = live_args(
            mode, cfg.prompt_mode == "auto", self.config, custom=cfg.prompt_mode == "custom"
        )
        proc.start(sys.executable, args)

    def output(self):
        chunk = self.decoder.decode(bytes(self.process.readAllStandardOutput()))
        self.log.moveCursor(self.log.textCursor().MoveOperation.End)
        self.log.insertPlainText(chunk)
        self.log.ensureCursorVisible()

    def process_error(self, error):
        if error == QProcess.FailedToStart:
            self.log.appendPlainText(self.process.errorString())
            self.finished(-1)

    def finished(self, code):
        self.timer.stop()
        self.output()
        self.process.deleteLater()
        self.process = None
        self.stop_file.unlink(missing_ok=True)
        self.actions.setEnabled(True)
        for i in range(1, self.tabs.count()):
            self.tabs.setTabEnabled(i, True)
        for widget in (
            self.source,
            self.destination,
            self.batch_size,
            self.quick,
            self.strict,
            self.last_requires_first_extra,
            self.stages[0],
            self.stages[3],
            self.mode,
            self.controls,
            self.speed.parentWidget(),
            self.start_btn,
        ):
            widget.setEnabled(True)
        self.stop_btn.setEnabled(False)
        if not self.trip.exists() or not self.mode.currentIndex():
            self.mode.setCurrentIndex(int(self.trip.exists()))
        self.refresh()
        self.status.setText(
            "Запуск завершён" if code == 0 else "Остановлено  ·  подробности в журнале"
        )

    def stop(self):
        if self.process is not None:
            try:
                self.stop_file.touch()
                self.status.setText("Стоп запрошен. Если открыто окно выбора, нажми «Отмена».")
            except OSError:
                self.status.setText("Не удалось передать стоп. Нажми F8 в игре.")

    def closeEvent(self, event):
        if self.process is not None:
            self.stop()
            event.ignore()
        else:
            event.accept()


def main():
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    root = Path.cwd()
    if not (root / "config/bot.json").is_file():
        QMessageBox.warning(None, "Heartwell", "Запусти gui.cmd из папки проекта.")
        return 1
    lock = QLockFile(str(root / "config/heartwell.lock"))
    if not lock.tryLock(0):
        QMessageBox.warning(
            None, "Heartwell", "Панель уже открыта или папка недоступна для записи."
        )
        return 1
    window = MainWindow(root)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
