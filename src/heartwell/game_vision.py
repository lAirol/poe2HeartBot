"""Local visual checks for the Russian 2560×1440 client."""

from __future__ import annotations

import logging
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np

from .catalog import load_catalog
from .controller import SafetyError
from .display import FULL_HD, REFERENCE, ClientArea, reference_canvas
from .vision import ChoiceRecognizer, load_image, tesseract_ocr

WELL = (836, 489)
# Inside the left padding so the pointer leaves the button label readable.
BUTTON = (746, 1018)
ROWS = (710, 818, 926)
STASH = [(57 + 70 * x, 203 + 70 * y) for y in range(12) for x in range(12)]
PACK = [(1731 + 70 * x, 823 + 70 * y) for y in range(5) for x in range(12)]
FRAMES = Path("docs/screenshots/live_route")
logger = logging.getLogger(__name__)


def require(ok, message):
    if not ok:
        raise SafetyError(message)


def locate(image, template, threshold=0.86):
    if min(np.subtract(image.shape[:2], template.shape[:2])) < 0:
        return None
    scores = cv2.matchTemplate(image, template, cv2.TM_CCOEFF_NORMED)
    _, score, _, point = cv2.minMaxLoc(scores)
    return point if score >= threshold else None


def bands(mask):
    rows = np.flatnonzero(mask.sum(axis=1) > 18)
    return sum(len(group) > 2 for group in np.split(rows, np.flatnonzero(np.diff(rows) > 4) + 1))


def top_tabs(image):
    """Find complete tab lips, excluding the narrow + button and scroll controls."""
    xs = np.flatnonzero(image[130, :875, 1] > 43)
    for group in np.split(xs, np.flatnonzero(np.diff(xs) > 1) + 1):
        if len(group) < 50:
            continue
        left, right = int(group[0]), int(group[-1]) + 1
        # Only the selected tab joins the stash frame without a dark bottom seam.
        lip = image[130, left:right, 1].mean()
        seam = image[163:165, left:right, 1].mean()
        yield left, right, seam > 0.75 * lip


def tab_mask(image, left, right):
    return cv2.inRange(image[134:159, left:right], (70, 130, 155), (220, 255, 255))


class GameVision:
    def __init__(self, folder=FRAMES, *, size=REFERENCE):
        area = ClientArea(0, 0, *size)
        area.check_layout()
        self.full_hd = size == FULL_HD

        def read(n):
            path = next(folder.glob(f"route_{n:02}*.png"), None)
            require(path is not None, f"Отсутствует эталон route_{n:02}")
            image = load_image(path)
            if self.full_hd:
                # Match the bandwidth of the smaller HUD before cropping the template.
                native = cv2.resize(reference_canvas(image), size, interpolation=cv2.INTER_AREA)
                image = area.normalize(native)
            return image

        def crop(n, x, y, w, h):
            return read(n)[y : y + h, x : x + w].copy()

        stash = read(21)
        well = read(6)
        self.stash = stash[75:112, 300:580].copy()
        self.inventory = stash[77:111, 2010:2210].copy()
        self.well = well[280:313, 730:944].copy()
        self.heart = well[466:513, 815:856].copy()
        self.omen = stash[191:229, 35:81].copy()
        self.pointer = stash[160:181, 889:915].copy()
        # Single digits, especially 1, are unreliable in bilingual OCR.
        standard = read(20)
        self.tab_digits = {
            str(i): tab_mask(standard, x - 21, x + 21)[2:-2].copy()
            for i, x in enumerate((96, 177, 257, 337), 1)
        }
        # The player marker overlaps the chest icon when standing next to it.
        # Keep the label above it and the same top-left anchor for navigation.
        self.map = stash[176:192, 1440:1476].copy()
        self.tooltip = crop(9, 1234, 10, 212, 27)
        # A fragment of the orange flavour text immediately below the modifiers.
        self.heart_lore = crop(16, 1398, 294, 136, 23)
        self.empty = crop(8, 785, 420, 102, 135)
        self.reveal = well[1005:1030, 785:887].copy()
        self.confirm = crop(10, 768, 1005, 136, 25)
        self.reset_icon = crop(22, 1138, 995, 43, 46)
        self.well_icon = crop(7, 1486, 206, 99, 107)
        self.stash_label = crop(5, 875, 290, 75, 24)
        self.ocr = ChoiceRecognizer(load_catalog(), tesseract_ocr)

    def panel(self, image):
        if locate(image[65:125, 1980:2240], self.inventory) is not None:
            if locate(image[60:125, 270:610], self.stash) is not None:
                return "stash"
            if locate(image[260:332, 710:965], self.well) is not None:
                return "well"
            if locate(image[:375, 1280:1680], self.map) is not None:
                return "inventory"
            return "unknown"
        return "field" if locate(image[:375, 2150:], self.map) is not None else "unknown"

    def position(self, image, field=False):
        left, center = (2150, 2372) if field else (1280, 1483)
        p = locate(image[:375, left : left + 400], self.map)
        require(p is not None, "Не виден ориентир тайника у Колодца душ")
        return center - left - p[0], 190 - p[1]

    def interaction(self, image, dest):
        template = self.well_icon if dest == "well" else self.stash_label
        p = locate(image[100:1150, 260:2100], template, 0.81)
        if p:
            h, w = template.shape[:2]
            return 260 + p[0] + w // 2, 100 + p[1] + h // 2

    def item(self, image, point):
        x, y = point
        cell = image[y - 34 : y + 34, x - 34 : x + 34]
        if locate(cell, self.heart) is not None:
            return "heart"
        if point == WELL:
            return "empty" if locate(image[390:580, 767:910], self.empty) else "other"
        if locate(cell, self.omen) is not None:
            return "omen"
        if cell[6:-6, 6:-6].max() < 32:
            return "empty"
        return "other"

    def cells(self, image, grid, item):
        return [p for p in grid if self.item(image, p) == item]

    def picked_up_at_cursor(self, before, held, point, kind):
        x, y = point
        # The carried icon can be offset from the mouse hotspot by half a cell.
        area = np.s_[y - 70 : y + 71, x - 70 : x + 71]
        icon = {"heart": self.heart, "omen": self.omen}[kind]
        return locate(held[area], icon) is not None and locate(before[area], icon) is None

    def save_failed_pickup(self, before, held, src, dst, cursor):
        # Columns: source, destination, parked cursor. Rows: before and after the click.
        rows = []
        for image in (before, held):
            rows.append(
                np.hstack([image[y - 44 : y + 44, x - 44 : x + 44] for x, y in (src, dst, cursor)])
            )
        try:
            path = Path("logs/last-pickup-error.png")
            path.parent.mkdir(parents=True, exist_ok=True)
            ok, data = cv2.imencode(".png", np.vstack(rows))
            if ok:
                path.write_bytes(data.tobytes())
                logger.info("Снимок ячеек до и после взятия сохранён в %s", path)
        except (OSError, cv2.error) as exc:
            logger.warning("Не удалось сохранить снимок ячеек: %s", exc)

    def stack(self, image, point):
        require(self.item(image, point) == "omen", "Предзнаменование не найдено")
        x, y = point
        roi = image[y - 32 : y - 11, x - 33 : x - 12]
        gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
        digits = gray >= (165 if self.full_hd else 195)
        if not digits.any():
            return 1
        # A single thin "1" can be read as a seven or blank by Tesseract.
        # Ignore isolated highlights, but never discard the zero of a 10.
        _, _, components, _ = cv2.connectedComponentsWithStats(digits.astype("uint8"))
        glyphs = [c for c in components[1:] if c[4] >= 6]
        if len(glyphs) == 1:
            x0, y0, w, h, _ = glyphs[0]
            glyph = digits[y0 : y0 + h, x0 : x0 + w]
            if w <= 6 and h >= 11 and glyph.sum(axis=0).max() >= h - 1:
                return 1
        mask = np.pad(np.where(digits, 0, 255).astype("uint8"), 5, constant_values=255)
        text = tesseract_ocr(
            cv2.resize(mask, None, fx=4, fy=4),
            "eng",
            "--psm 8 -c tessedit_char_whitelist=0123456789",
        )
        require(text in {str(n) for n in range(1, 11)}, "Не читается размер стопки")
        return int(text)

    def revealed(self, image):
        p = locate(image[:1030], self.tooltip, 0.9)
        require(p is not None, "Нет подсказки Сердца Колодца")
        x, y = p[0] + 106, p[1] - 10
        center = image[:, x - 210 : x + 210]
        lore = locate(center[y + 250 : y + 620], self.heart_lore, 0.88)
        require(lore is not None, "Не видна нижняя граница свойств Сердца")
        bottom = 250 + lore[1]
        b, g, r = cv2.split(center[y + 155 : y + bottom])
        hidden = bands((g > 130) & (b < 70) & (r > 70) & (g > r))
        # Each hidden property occupies 45 px. A revealed property uses one
        # or more 30 px text lines. Check the actual height as well as the ink.
        blue_mask = (b > 200) & (r > 90) & (r < 165) & (g > 90) & (g < 165)
        blue_lines = round((bottom - 174 - 45 * hidden) / 30)
        revealed = 4 - hidden
        require(
            0 <= revealed <= blue_lines
            and (revealed > 0 or blue_lines == 0)
            and abs(bottom - (174 + 45 * hidden + 30 * blue_lines)) <= 4
            and all(blue_mask[i * 30 + 6 : i * 30 + 32].sum() >= 16 for i in range(blue_lines)),
            f"Не удалось пересчитать четыре свойства (скрытых {hidden}, строк {blue_lines}, граница {bottom})",
        )
        return revealed

    def save_failed_tooltip(self, image):
        p = locate(image[:1030], self.tooltip, 0.9)
        if p is None:
            return
        x, y = p[0] + 106, max(0, p[1] - 10)
        crop = image[y : y + 620, max(0, x - 650) : x + 650]
        try:
            ok, data = cv2.imencode(".png", crop)
            if ok:
                path = Path("logs/last-tooltip-error.png")
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data.tobytes())
                logger.info("Снимок непрочитанной подсказки сохранён в %s", path)
        except (OSError, cv2.error) as exc:
            logger.warning("Не удалось сохранить снимок подсказки: %s", exc)

    def side_row(self, image):
        p = locate(image[120:475, 885:917], self.pointer)
        return round((p[1] - 9) / 31.5) if p is not None else None

    def active_tab(self, image):
        row = self.side_row(image)
        if row is not None:
            return row
        active = [((l + r) // 2, 146) for l, r, selected in top_tabs(image) if selected]
        require(len(active) == 1, "Не удалось определить активную верхнюю вкладку")
        return active[0]

    def top_label(self, image, left, right):
        mask = tab_mask(image, left, right)
        x, _, width, _ = cv2.boundingRect(mask)
        if not width or x < 3 or x + width > mask.shape[1] - 3:
            return ""  # Empty or clipped name, not safe to click.
        if width <= 14:
            for digit, reference in self.tab_digits.items():
                if locate(mask, reference, 0.87) is not None:
                    return digit
        return tesseract_ocr(255 - cv2.resize(mask, None, fx=4, fy=4), config="--psm 7")

    def tabs(self, image, names):
        wanted = {name.strip().casefold() for name in names}
        found = {}
        if self.side_row(image) is None:
            for left, right, _ in top_tabs(image):
                key = self.top_label(image, left, right).strip().casefold()
                if key in wanted:
                    require(key not in found, "Повтор названия верхней вкладки")
                    found[key] = ((left + right) // 2, 146)
            missing = wanted - set(found)
            require(not missing, f"Не видны верхние вкладки: {', '.join(sorted(missing))}")
            return [found[n.strip().casefold()] for n in names]
        for i in range(11):
            y = round(124 + i * 31.5)
            region = image[y : y + 29, 918:1035]
            if self.full_hd:
                b, g, r = cv2.split(region.astype("int16"))
                mask = ((r > 135) & (g > 108) & (r > b + 28) & (g > b + 15)).astype("uint8") * 255
            else:
                mask = cv2.inRange(region, (80, 140, 165), (210, 255, 255))
            if mask.sum() < 2000:
                continue
            if self.full_hd:
                label = tesseract_ocr(255 - cv2.resize(mask, None, fx=4, fy=4), config="--psm 7")
            else:
                label = tesseract_ocr(255 - cv2.resize(mask, None, fx=3, fy=3))
            key = re.sub(r"^[^\w]+", "", label).strip().casefold()
            if key in wanted:
                require(key not in found, "Повтор названия вкладки")
                found[key] = i
        require(set(found) == wanted, f"Не найдены вкладки {wanted - set(found)}")
        return [found[n.strip().casefold()] for n in names]

    def button(self, image):
        roi = image[995:1038, 736:935]
        enabled = roi[:, :, 2].mean() - roi[:, :, 0].mean() > 12
        if locate(roi, self.reveal, 0.84) is not None:
            return "reveal", enabled
        if locate(roi, self.confirm, 0.84) is not None:
            return "confirm", enabled
        return "unknown", False

    def selected(self, image):
        result = []
        for i, y in enumerate(ROWS):
            b, g, _ = image[y - 42 : y + 42, 502:1165].mean(axis=(0, 1))
            if g - b > 16:
                result.append(i)
        return result

    def read_row(self, row):
        b, g, r = cv2.split(row.astype("int16"))
        # A highlighted option changes the contrast of the green text.
        for alternate in (False, True):
            floor, green, red = (92, 15, 10) if alternate else (110, 17, 12)
            mask = ((g > floor) & (g - b > green) & (g >= r) & (r - b > red)).astype("uint8") * 255
            lines = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((1, 25), np.uint8))
            mask[lines > 0] = 0
            if alternate:
                text = tesseract_ocr(cv2.resize(255 - mask, None, fx=4, fy=4), "rus")
            else:
                text = tesseract_ocr(cv2.resize(mask, None, fx=3, fy=3))
            offer = self.ocr.match_text(text)
            if offer.confidence >= 0.92 and offer.value is not None:
                if alternate:
                    logger.info("Запасное OCR: мод %s, значение %s", offer.modifier.id, offer.value)
                return offer
        return offer

    def offers(self, image):
        require(self.button(image)[0] == "confirm", "Три варианта ещё не показаны")
        rows = [image[y - 37 : y + 38, 498:1174] for y in ROWS]
        # Tesseract runs out of process. Keep the screen order regardless of completion order.
        with ThreadPoolExecutor(max_workers=3) as pool:
            return list(pool.map(self.read_row, rows))

    def active_omen(self, image, point):
        x, y = point
        b, g, r = cv2.split(image[y - 39 : y + 40, x - 39 : x + 40].astype("int16"))
        border = (r > 120) & (b < 54) & (r > g * 1.6)
        return (
            sum(
                edge.sum() > 50
                for edge in (border[:9, :], border[-9:, :], border[:, :9], border[:, -9:])
            )
            >= 3
        )

    def reroll(self, image):
        require(self.button(image) == ("confirm", False), "Сброс недоступен")
        p = locate(image[982:1052, 1120:1200], self.reset_icon, 0.92)
        require(p is not None, "Кнопка сброса не опознана. Выбор не подтверждён")
        return (1120 + p[0] + 21, 982 + p[1] + 23)
