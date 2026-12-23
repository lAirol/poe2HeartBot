"""Read-only checks on a native screenshot from the Russian client."""

import cv2

from .batch import validate_offers
from .controller import SafetyError
from .display import FULL_HD, REFERENCE, ClientArea
from .game_vision import BUTTON, PACK, STASH, WELL, GameVision


def inspect_frame(native, cfg):
    width, height = native.shape[1::-1]
    area = ClientArea(0, 0, width, height)
    print(f"Клиент {width}×{height}")
    if area.size not in (REFERENCE, FULL_HD):
        if area.size in ((1920, 1200), (2560, 1600)):
            report_anchors(native)
        area.check_layout()
    vision = GameVision(size=area.size)
    frame = area.normalize(native)
    panel = vision.panel(frame)
    print("Окно", panel)
    try:
        revealed = vision.revealed(frame)
    except SafetyError:
        revealed = None
    else:
        print("Раскрытых свойств", revealed)
    if panel == "stash":
        print("Положение на мини-карте", vision.position(frame))
        for label, grid in (("Тайник", STASH), ("Инвентарь", PACK)):
            hearts = vision.cells(frame, grid, "heart")
            stacks = vision.cells(frame, grid, "omen")
            print(label, "Сердца (пиксели клиента)", [area.screen_point(p) for p in hearts])
            print(label, "стопки", [(area.screen_point(p), vision.stack(frame, p)) for p in stacks])
        print("Вкладки", vision.tabs(frame, (cfg.source, cfg.destination)))
    elif panel == "field":
        print("Положение на мини-карте", vision.position(frame, field=True))
        for dest in ("well", "stash"):
            p = vision.interaction(frame, dest)
            print("Объект", dest, area.screen_point(p) if p else "не виден")
    elif panel == "well" or (panel == "unknown" and vision.button(frame)[0] == "confirm"):
        button, enabled = vision.button(frame)
        print("Ячейка Колодца", area.screen_point(WELL), vision.item(frame, WELL))
        print("Кнопка", area.screen_point(BUTTON), button, "активна" if enabled else "неактивна")
        if button == "confirm":
            offers = vision.offers(frame)
            for offer in offers:
                print(
                    f"{offer.raw_text!r} → мод {offer.modifier.id}, "
                    f"значение {offer.value}, совпадение {offer.confidence:.2f}"
                )
            validate_offers(offers)
    elif panel == "inventory":
        print("Положение на мини-карте", vision.position(frame))
    elif revealed is None:
        raise SafetyError("Не опознаны панель и подсказка Сердца")


def report_anchors(frame):
    """Measure native HUD positions under width- and height-based scaling hypotheses."""
    v = GameVision()
    height, width = frame.shape[:2]
    scales = {width / REFERENCE[0], height / REFERENCE[1]}
    print("Поиск ориентиров 16:10. Координаты отсчитаны от левого верхнего угла клиента.")
    for label, template in (
        ("Тайник", v.stash),
        ("Инвентарь", v.inventory),
        ("Колодец", v.well),
        ("Метка мини-карты", v.map),
    ):
        best = (0, 0, (0, 0))
        for scale in scales:
            sample = cv2.resize(template, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
            scores = cv2.matchTemplate(frame, sample, cv2.TM_CCOEFF_NORMED)
            _, score, _, point = cv2.minMaxLoc(scores)
            best = max(best, (score, scale, point))
        score, scale, point = best
        if score >= 0.86:
            print(f"{label} {point}, масштаб {scale:.3f}, совпадение {score:.2f}")
        else:
            print(f"{label} не опознан")
