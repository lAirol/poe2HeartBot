"""Editors shared by the desktop control panel. No desktop input here."""

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSpinBox,
    QTabBar,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .batch import decide
from .catalog import load_catalog, resale_order
from .controller import SafetyError
from .decision import EXTRA_IDS, paired_with
from .models import AFFIX_GROUPS, STAGE_KIND, CraftContext, OfferedModifier


def label(text, name="hint"):
    w = QLabel(text)
    w.setObjectName(name)
    w.setWordWrap(True)
    w.setTextFormat(Qt.PlainText)
    return w


def button(text, action, name=""):
    w = QPushButton(text)
    w.setObjectName(name)
    w.clicked.connect(action)
    return w


def row(*widgets):
    layout = QHBoxLayout()
    for w in widgets:
        if w is None:
            layout.addStretch()
        else:
            layout.addWidget(w)
    return layout


def spin(low, high, value):
    w = QSpinBox()
    w.setRange(low, high)
    w.setValue(value)
    return w


ROLES = {
    "H": ("Сердца", "С", "#214b48", "#93f4cf"),
    "O": ("Предзнаменования", "П", "#584325", "#ffdb92"),
    "A": ("Оба типа", "А", "#2c405e", "#b8d4ff"),
    ".": ("Не трогать", "·", "#191f29", "#74829a"),
}


class GridEditor(QWidget):
    def __init__(self, default, note):
        super().__init__()
        self.default = default
        self.codes = "H." if set(default) == {"H"} else "HOA."
        self.table = t = QTableWidget(len(default) // 12, 12)
        t.setSelectionMode(QAbstractItemView.NoSelection)
        t.setEditTriggers(QAbstractItemView.NoEditTriggers)
        t.setMinimumSize(410, t.rowCount() * 27 + 38)
        t.setMaximumSize(700, t.rowCount() * 43 + 40)
        for header in (t.horizontalHeader(), t.verticalHeader()):
            header.setMinimumSectionSize(24)
            header.setSectionResizeMode(QHeaderView.Stretch)
            header.setSectionsClickable(True)
        t.verticalHeader().setFixedWidth(35)
        t.verticalHeader().sectionClicked.connect(lambda r: self.paint(range(12 * r, 12 * r + 12)))
        t.horizontalHeader().sectionClicked.connect(
            lambda c: self.paint(range(c, len(default), 12))
        )
        t.cellPressed.connect(lambda r, c: self.paint([12 * r + c]))
        self.brush = QButtonGroup(self)
        controls = QVBoxLayout()
        controls.addWidget(label("Назначение ячеек", "section"))
        for i, code in enumerate(self.codes):
            title, symbol, bg, fg = ROLES[code]
            b = QPushButton(f"{symbol}    {title}")
            b.setCheckable(True)
            b.setStyleSheet(
                f"QPushButton {{text-align:left; background:{bg};color:{fg}}} QPushButton:checked {{border:2px solid {fg}}}"
            )
            self.brush.addButton(b, i)
        self.brush.button(0).setChecked(True)
        for b in self.brush.buttons():
            controls.addWidget(b)
        controls.addWidget(button("Заполнить всю сетку", lambda: self.paint(range(len(default)))))
        controls.addWidget(button("Исходная схема", lambda: self.load(default)))
        self.counts = label("", "section")
        controls.addWidget(self.counts)
        controls.addStretch()
        controls.addWidget(label(note))
        box = QWidget()
        box.setLayout(controls)
        box.setFixedWidth(260)
        layout = QHBoxLayout(self)
        layout.addWidget(t, 1, Qt.AlignTop)
        layout.addWidget(box)
        self.load(default)

    def paint(self, indices):
        for i in indices:
            self.cells[i] = self.codes[self.brush.checkedId()]
            self.render(i)
        self.update_counts()

    def render(self, i):
        title, symbol, bg, fg = ROLES[self.cells[i]]
        item = QTableWidgetItem(symbol)
        item.setTextAlignment(Qt.AlignCenter)
        item.setBackground(QColor(bg))
        item.setForeground(QColor(fg))
        item.setToolTip(f"Ряд {i // 12 + 1}, столбец {i % 12 + 1} · {title}")
        self.table.setItem(i // 12, i % 12, item)

    def load(self, value):
        self.cells = list(value)
        for i in range(len(value)):
            self.render(i)
        self.update_counts()

    def update_counts(self):
        self.counts.setText("   ".join(f"{ROLES[c][1]}  {self.cells.count(c)}" for c in self.codes))

    def value(self):
        return "".join(self.cells)


class Route(QGroupBox):
    def __init__(self, title):
        super().__init__(title)
        self.table = t = QTableWidget(0, 2)
        t.setHorizontalHeaderLabels(["X", "Y"])
        t.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        t.verticalHeader().setDefaultSectionSize(43)
        layout = QVBoxLayout(self)
        layout.addWidget(t)
        layout.addLayout(
            row(
                button("+ Точка", lambda: self.add(0, 0)),
                button("Удалить", self.remove),
                button("↑", lambda: self.shift(-1)),
                button("↓", lambda: self.shift(1)),
            )
        )

    def add(self, x, y):
        t = self.table
        i = t.rowCount()
        t.insertRow(i)
        for j, n in enumerate((x, y)):
            t.setCellWidget(i, j, spin(-165, 165, n))
        t.setCurrentCell(i, 0)

    def remove(self):
        if self.table.currentRow() >= 0:
            self.table.removeRow(self.table.currentRow())

    def shift(self, step):
        i = self.table.currentRow()
        points = self.value()
        j = i + step
        if i >= 0 and 0 <= j < len(points):
            points[i], points[j] = points[j], points[i]
            self.load(points)
            self.table.setCurrentCell(j, 0)

    def value(self):
        return [
            [self.table.cellWidget(i, j).value() for j in range(2)]
            for i in range(self.table.rowCount())
        ]

    def load(self, points):
        self.table.setRowCount(0)
        for x, y in points:
            self.add(x, y)


NAMES = """Усугубление кровотечения атаками
Скорость атаки рядом с редким или уникальным врагом
Броня от нагрудника
Сверхшанс пронзания
Второй оберег без затрат зарядов
Эффект оберегов
Мана при использовании оберега
Порог добивания
Экстра • молния
Экстра • хаос
Экстра • огонь
Экстра • холод
Урон рядом с компаньоном
Эффект восприимчивости
Уклонение от нагрудника
Регенерация здоровья после флакона
Скорость перезарядки умений
Здоровье ледяных кристаллов
Скорость умений
Удачливый урон молнией
Эффективность затрат маны
Регенерация маны при движении
Все максимальные сопротивления стихиям
Энергетический щит от нагрудника
Здоровье приспешников в доп. энергощит
Регенерация здоровья приспешников
Скорость воскрешения приспешников
Мгновенное похищение
Предотвращённый физ. урон в здоровье
Скорость восполнения
Здоровье за убийство отравленного врага
Длительность эффектов умений
Шанс крита шипов
Физический урон шипов от брони
Возврат энергии срабатывающим умениям
Шанс наложения состояний
Порог состояний от энергетического щита
Шанс кровотечения
Шанс отравления
Шанс критического удара
Бонус критического урона
Урон сначала из маны
Ускорение истечения отрицательных эффектов
Состояния наносят урон быстрее
Длительность флаконов
Свирепость при получении удара
Скорость перезарядки умений
Порог стихийных состояний
Скорость атаки
Скорость сотворения чар
Количество зарядов флаконов
Порог оглушения
Затраты маны из здоровья
Полученный урон восполняется здоровьем
Скорость регенерации здоровья
Мана при убийстве
Скорость регенерации маны
Макс. сопротивление холоду
Макс. сопротивление огню
Здоровье при убийстве
Макс. сопротивление молнии
Скорость атаки и чар приспешников
Шанс крита приспешников
Сопротивления приспешников
Снижение физ. урона приспешников
Скорость передвижения
Свирепость от удара в ближнем бою
Длительность эффектов умений
Ослабление замедления от отрицательных эффектов
Шанс критического удара для чар
Бонус критического урона чар
Накопление оглушения
Порог оглушения от энергетического щита""".splitlines()
MODS = {m.id: m for m in load_catalog()}


def title(mid):
    m = MODS[mid]
    unit = "" if mid in (46, 67) else "%"
    limits = "1" if m.min_value is None else f"{m.min_value}–{m.max_value}"
    return f"{NAMES[mid - 1]}   {limits}{unit}   ·  #{mid}"


def mod_item(mid):
    w = QListWidgetItem(title(mid))
    w.setToolTip(title(mid) + "\n" + MODS[mid].template)
    w.setData(Qt.UserRole, mid)
    if mid in EXTRA_IDS:
        w.setForeground(QColor("#ffc268"))
    return w


class Priorities(QWidget):
    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.addWidget(label("Порядок выбора свойств", "gold"))
        layout.addWidget(
            label(
                "Экстра всегда выше остальных свойств. Внутри вкладки поднимай нужные моды стрелками. Двойной клик добавляет или убирает мод."
            )
        )
        self.groups = QTabBar()
        self.groups.addTab("Все свойства")
        for kind, caption in AFFIX_GROUPS.items():
            idx = self.groups.addTab(caption)
            self.groups.setTabData(idx, kind)
        layout.addWidget(self.groups)
        self.prefer_pairs = QCheckBox("После экстра отдавать приоритет совместимым свойствам")
        self.prefer_pairs.setToolTip(
            "Например, после экстра-молнии выше поднимется удачливый урон молнией. Среди нескольких подходящих пар действует твой порядок."
        )
        layout.addWidget(self.prefer_pairs)
        self.higher_extra_first = QCheckBox(
            "Среди экстр брать больший процент, при равенстве — выше в списке"
        )
        layout.addWidget(self.higher_extra_first)
        market = QLabel(
            "Conquerors · 22.12.2026 · Сердца категории Normal · "
            '<a href="https://www.poe2way.com/db/unique/heart-of-the-well/en">медиана 2,47 div</a>'
        )
        market.setOpenExternalLinks(True)
        market.setToolTip(
            "Снимок цен объявлений по всей категории. Стоимость конкретного набора свойств может отличаться."
        )
        layout.addLayout(
            row(
                market,
                None,
                button("Загрузить порядок для продажи", lambda: self.show_order(resale_order())),
            )
        )
        self.search = QLineEdit()
        self.search.setPlaceholderText("Найти свойство в обоих списках по названию или №")
        self.search.setClearButtonEnabled(True)
        layout.addWidget(self.search)
        columns = QHBoxLayout()
        layout.addLayout(columns, 1)
        self.ranked = QListWidget()
        self.ranked.setDragDropMode(QAbstractItemView.InternalMove)
        self.pool = QListWidget()
        self.search.textChanged.connect(self.filter)
        self.ranked.itemDoubleClicked.connect(self.remove)
        self.pool.itemDoubleClicked.connect(self.add)
        self.heading = label("", "section")
        left = QVBoxLayout()
        left.addWidget(self.heading)
        left.addWidget(self.ranked)
        left.addLayout(
            row(
                button("В начало", lambda: self.shift(-100)),
                button("↑", lambda: self.shift(-1)),
                button("↓", lambda: self.shift(1)),
                button("Убрать", self.remove),
            )
        )
        right = QVBoxLayout()
        self.pool_heading = label("", "section")
        right.addWidget(self.pool_heading)
        right.addWidget(self.pool)
        right.addLayout(
            row(
                button("← В приоритеты", self.add),
                button("Вернуть сохранённые", lambda: self.load(self.original)),
            )
        )
        columns.addLayout(left, 1)
        columns.addLayout(right, 1)
        self.ranked.model().rowsMoved.connect(self.filter)
        self.groups.currentChanged.connect(self.filter)

    def value(self):
        return [self.ranked.item(i).data(Qt.UserRole) for i in range(self.ranked.count())]

    def load(self, ids):
        self.original = list(ids)
        self.show_order(ids)

    def show_order(self, ids):
        self.ranked.clear()
        for mid in ids:
            self.ranked.addItem(mod_item(mid))
        self.filter()

    def filter(self):
        self.pool.clear()
        included = set(self.value())
        kind = self.groups.tabData(self.groups.currentIndex())
        query = self.search.text().casefold().strip()

        def matches(mid):
            m = MODS[mid]
            return (kind is None or m.kind == kind) and query in (
                title(mid) + " " + m.template + " " + " ".join(m.aliases)
            ).casefold()

        self.ranked.setDragDropMode(
            QAbstractItemView.NoDragDrop if kind or query else QAbstractItemView.InternalMove
        )
        position = shown = 0
        for i, mid in enumerate(self.value()):
            item = self.ranked.item(i)
            if kind is None or MODS[mid].kind == kind:
                position += 1
                item.setText(f"{position:02}    {title(mid)}")
            visible = matches(mid)
            shown += visible
            item.setHidden(not visible)
        self.heading.setText(f"Приоритеты · {shown} из {position}")
        current = self.ranked.currentItem()
        if current and current.isHidden():
            self.ranked.setCurrentRow(-1)
        for mid in MODS:
            if mid not in included and matches(mid):
                self.pool.addItem(mod_item(mid))
        self.pool.setCurrentRow(0)
        self.pool_heading.setText(f"Доступные свойства · {self.pool.count()}")

    def add(self):
        if self.pool.currentRow() >= 0:
            self.ranked.addItem(self.pool.takeItem(self.pool.currentRow()))
            self.ranked.setCurrentRow(self.ranked.count() - 1)
            self.filter()

    def remove(self):
        if self.ranked.currentRow() >= 0:
            self.ranked.takeItem(self.ranked.currentRow())
            self.filter()

    def shift(self, step):
        i = self.ranked.currentRow()
        kind = self.groups.tabData(self.groups.currentIndex())
        slots = [j for j, mid in enumerate(self.value()) if kind is None or MODS[mid].kind == kind]
        if i not in slots:
            return
        order = self.value()
        visible = [order[j] for j in slots]
        start = slots.index(i)
        end = max(0, min(start + step, len(slots) - 1))
        visible.insert(end, visible.pop(start))
        for j, mid in zip(slots, visible):
            order[j] = mid
        self.show_order(order)
        self.ranked.setCurrentRow(slots[end])


class Preview(QWidget):
    def __init__(self, settings):
        super().__init__()
        self.settings = settings
        self.ctx = CraftContext()
        self.stage = spin(1, 4, 1)
        self.used = QCheckBox("Сброс уже был или недоступен")
        layout = QVBoxLayout(self)
        layout.addWidget(label("Без игры и расхода предметов", "section"))
        layout.addWidget(
            label(
                "Выбери три разных мода и их значения. Проверка использует текущие настройки, даже если они ещё не сохранены. Случайная тройка — только пример, не прогноз выпадения."
            )
        )
        layout.addLayout(
            row(
                QLabel("Этап"),
                self.stage,
                self.used,
                None,
                button("Случайная тройка", self.randomize),
            )
        )
        self.inputs = []
        self.result = label("", "gold")
        self.history = label("")
        self.affix_label = label("", "section")
        layout.addWidget(self.affix_label)
        for i in range(3):
            combo = QComboBox()
            value = QDoubleSpinBox()
            value.setFixedWidth(110)
            self.inputs.append((combo, value))
            combo.currentIndexChanged.connect(lambda _, idx=i: self.update_range(idx))
            value.valueChanged.connect(self.invalidate)
            line = row(QLabel(str(i + 1)), combo, value)
            line.setStretch(1, 1)
            layout.addLayout(line)
        self.populate_stage()
        self.stage.valueChanged.connect(self.reset_history)
        self.used.toggled.connect(self.invalidate)
        layout.addLayout(
            row(
                button("Проверить выбор", self.evaluate, "primary"),
                button("Принять в симуляции", self.advance),
                button("Сначала", self.restart),
            )
        )
        layout.addWidget(self.result)
        layout.addWidget(self.history)
        layout.addStretch()

    def invalidate(self):
        self.result.setText("")

    def populate_stage(self):
        kind = STAGE_KIND[self.stage.value()]
        self.affix_label.setText(
            f"{AFFIX_GROUPS[kind]} · "
            + ("возможна экстра" if kind == "Prefix" else "экстра здесь не выпадает")
        )
        keys = sorted((k for k in MODS if MODS[k].kind == kind), key=lambda k: NAMES[k - 1])
        defaults = (3, 20, 10) if kind == "Prefix" else (58, 69, 70)
        for i, (combo, _) in enumerate(self.inputs):
            current = combo.currentData()
            combo.blockSignals(True)
            combo.clear()
            for k in keys:
                combo.addItem(title(k), k)
            combo.setCurrentIndex(combo.findData(current if current in keys else defaults[i]))
            combo.blockSignals(False)
            self.update_range(i)

    def reset_history(self):
        self.populate_stage()
        self.history.clear()
        self.ctx = CraftContext(self.stage.value())
        self.invalidate()

    def restart(self):
        self.stage.setValue(1)
        self.used.setChecked(False)
        self.reset_history()
        self.randomize()

    def update_range(self, i):
        combo, value = self.inputs[i]
        m = MODS[combo.currentData()]
        low, high = sorted((m.min_value or 1, m.max_value or 1))
        value.setDecimals(1 if m.id == 16 else 0)
        value.setSingleStep(0.1 if m.id == 16 else 1)
        value.setRange(low, high)
        value.setValue(high)
        value.setEnabled(low != high)
        self.invalidate()

    def randomize(self):
        import random

        for (combo, value), mid in zip(
            self.inputs,
            random.sample(
                [k for k, m in MODS.items() if m.kind == STAGE_KIND[self.stage.value()]], 3
            ),
        ):
            combo.setCurrentIndex(combo.findData(mid))
            value.setValue(random.uniform(value.minimum(), value.maximum()))

    def evaluate(self):
        try:
            cfg = self.settings()
            offers = [
                OfferedModifier(MODS[c.currentData()], v.value(), 1, c.currentText())
                for c, v in self.inputs
            ]
            i = decide(cfg, self.ctx, offers, rerolled=self.used.isChecked())
            if i is None:
                self.result.setText("Сбросить один раз — экстра не выпала.")
                return (None, None)
            m = offers[i].modifier
            kind_order = [mid for mid in cfg.priority if MODS[mid].kind == m.kind]
            why = (
                "экстра"
                if m.id in EXTRA_IDS
                else (
                    f"{AFFIX_GROUPS[m.kind]} · №{kind_order.index(m.id) + 1}"
                    if m.id in cfg.priority
                    else "встроенная оценка"
                )
            )
            self.result.setText(f"Строка {i + 1}   ·   {NAMES[m.id - 1]}   ·   {why}")
            partner = paired_with(m.id, [o.modifier.id for o in self.ctx.selected])
            if cfg.prefer_pairs and partner and m.id not in EXTRA_IDS:
                self.result.setText(self.result.text() + f"   ·   В паре с «{NAMES[partner - 1]}»")
            return i, offers[i]
        except (SafetyError, ValueError) as e:
            self.result.setText(str(e))

    def advance(self):
        if len(self.ctx.selected) == 4:
            return
        answer = self.evaluate()
        if answer is None:
            return
        i, offer = answer
        if i is None:
            self.used.setChecked(True)
            self.randomize()
            self.result.setText("Сброс выполнен в симуляции. Проверь новую тройку.")
            return
        ctx = self.ctx
        ctx.selected.append(offer)
        if ctx.stage < 4:
            ctx.stage += 1
            self.stage.setValue(ctx.stage)
            self.ctx = ctx
            self.used.setChecked(False)
            self.randomize()
        else:
            self.result.setText("Симуляция завершена")
        self.history.setText(
            "\n".join(f"✓   {NAMES[o.modifier.id - 1]}   ·   {o.value:g}" for o in ctx.selected)
        )
