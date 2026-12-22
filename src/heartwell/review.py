"""One supervised choice. No input is sent to the game by this window."""

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QApplication, QDialog, QLabel, QPushButton, QVBoxLayout

from .controller import SafetyError
from .decision import paired_with
from .editors import NAMES
from .models import AFFIX_GROUPS


class ReviewDialog(QDialog):
    def __init__(self, stage, offers, suggestion, can_reset, previous_ids=()):
        super().__init__()
        self.choice = None
        self.setWindowTitle("Колодец душ · Выбор свойства")
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint)
        self.setFixedWidth(590)
        self.setStyleSheet("""
            QDialog { background: #161c24; }
            QLabel { color: #d6dfeb; font: 10pt 'Segoe UI'; }
            QLabel#heading { font: bold 15pt 'Segoe UI'; color: #ffffff; }
            QLabel#group { font: bold 10pt 'Segoe UI'; color: #a9bfd5; }
            QLabel#row { font: 9pt 'Segoe UI'; color: #c3d1db; }
            QPushButton { text-align: left; background: #262f3e; color: #edf2fb;
                          padding: 12px; border: 1px solid #495669; border-radius: 6px;
                          font: 10pt 'Segoe UI'; }
            QPushButton#suggested { background: #153d3a; border-color: #54c9a5; }
            QPushButton:hover { border-color: #ffffff; }
        """)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 20)
        layout.setSpacing(10)
        heading = QLabel(f"Раскрытие {stage} из 4")
        heading.setObjectName("heading")
        layout.addWidget(heading)
        self.buttons = []
        for i, offer in enumerate(offers):
            button = QPushButton()
            inner = QVBoxLayout(button)
            inner.setContentsMargins(14, 8, 14, 8)
            inner.setSpacing(3)
            caption = f"Строка {i + 1}"
            if i == suggestion:
                caption += "   ·   Выбор бота"
                button.setObjectName("suggested")
            partner = paired_with(offer.modifier.id, previous_ids)
            if partner:
                caption += f"   ·   В паре с «{NAMES[partner - 1]}»"
            row_label = QLabel(caption)
            row_label.setObjectName("row")
            row_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            inner.addWidget(row_label)
            label = QLabel(" ".join(offer.raw_text.split()))
            label.setWordWrap(True)
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            inner.addWidget(label)
            button.setAccessibleName(f"{caption}. {label.text()}")
            button.setMinimumHeight(label.heightForWidth(490) + row_label.sizeHint().height() + 28)
            button.clicked.connect(lambda checked=False, row=i: self.pick(row))
            self.buttons.append(button)
        for kind, caption in AFFIX_GROUPS.items():
            rows = [i for i, offer in enumerate(offers) if offer.modifier.kind == kind]
            if rows:
                heading = QLabel(caption)
                heading.setObjectName("group")
                layout.addWidget(heading)
                for i in rows:
                    layout.addWidget(self.buttons[i])
        if can_reset:
            reset = QPushButton(
                "Сбросить варианты один раз   ·   Выбор бота"
                if suggestion is None
                else "Сбросить варианты один раз"
            )
            if suggestion is None:
                reset.setObjectName("suggested")
            reset.clicked.connect(lambda: self.pick(None))
            self.buttons.append(reset)
            layout.addWidget(reset)
        stop = QPushButton("Остановить партию")
        stop.clicked.connect(self.reject)
        layout.addWidget(stop)
        for button in [*self.buttons, stop]:
            button.setAutoDefault(False)
        stop.setFocus()
        area = QApplication.primaryScreen().availableGeometry()
        self.move(area.right() - self.width() - 34, area.top() + 60)

    def pick(self, row):
        self.choice = row
        self.accept()


def review(game, stage, offers, suggestion, can_reset, *, previous_ids=()):
    game.check()
    app = QApplication.instance() or QApplication([])
    dialog = ReviewDialog(stage, offers, suggestion, can_reset, previous_ids)

    def poll():
        try:
            game.stop_check()
        except SafetyError:
            dialog.reject()

    timer = QTimer(dialog)
    timer.timeout.connect(poll)
    timer.start(50)
    accepted = dialog.exec()
    timer.stop()
    dialog.deleteLater()
    app.processEvents()
    if not accepted:
        raise SafetyError("Игрок остановил выбор")
    game.wait_for_game()
    return dialog.choice
