"""Map between physical client pixels and the 2560×1440 route references."""

from dataclasses import dataclass

import cv2

from .controller import SafetyError

REFERENCE = (2560, 1440)
FULL_HD = (1920, 1080)


def reference_canvas(image):
    """Old route captures omit up to five rightmost columns and eight bottom rows."""
    w, h = image.shape[1::-1]
    right, bottom = REFERENCE[0] - w, REFERENCE[1] - h
    if not (0 <= right <= 5 and 0 <= bottom <= 8):
        raise SafetyError(f"Размер {w}×{h} не соответствует эталонному кадру")
    if right or bottom:
        return cv2.copyMakeBorder(image, 0, bottom, 0, right, cv2.BORDER_CONSTANT)
    return image


@dataclass(frozen=True)
class ClientArea:
    left: int
    top: int
    width: int
    height: int

    @property
    def size(self):
        return self.width, self.height

    def check_layout(self):
        if self.size not in (REFERENCE, FULL_HD):
            raise SafetyError(
                f"Для клиента {self.width}×{self.height} нужна калибровка привязок UI"
            )

    def screen_point(self, point):
        self.check_layout()
        x, y = point
        if not (0 <= x < REFERENCE[0] and 0 <= y < REFERENCE[1]):
            raise SafetyError(f"Точка {point} за пределами эталонного кадра")
        return (
            self.left + round(x * (self.width - 1) / (REFERENCE[0] - 1)),
            self.top + round(y * (self.height - 1) / (REFERENCE[1] - 1)),
        )

    def reference_point(self, point):
        self.check_layout()
        x, y = point[0] - self.left, point[1] - self.top
        if not (0 <= x < self.width and 0 <= y < self.height):
            raise SafetyError("Курсор за пределами игрового окна")
        return (
            round(x * (REFERENCE[0] - 1) / (self.width - 1)),
            round(y * (REFERENCE[1] - 1) / (self.height - 1)),
        )

    def normalize(self, image):
        self.check_layout()
        if image.shape[1::-1] != self.size:
            raise SafetyError("Размер кадра отличается от размера клиента")
        if self.size == REFERENCE:
            return image
        return cv2.resize(image, REFERENCE, interpolation=cv2.INTER_CUBIC)
