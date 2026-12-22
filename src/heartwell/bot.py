"""One local stash, one Well, no waypoint or hideout fallback."""

from __future__ import annotations

import logging
from itertools import count
from math import hypot
from time import monotonic

from .batch import QUESTIONS, Settings, decide, validate_offers
from .controller import SafetyError
from .decision import EXTRA_IDS
from .game_vision import BUTTON, PACK, ROWS, STASH, WELL, GameVision, require
from .models import CraftContext
from .party import plan_load

logger = logging.getLogger(__name__)
FIRST_THROW_TIMEOUT = 15.0
# Clear of both grids, the Well controls and the equipment slots above the backpack.
TRANSFER_PARK = (1430, 1050)


def signature(offers):
    return [[o.modifier.id, o.value] for o in offers]


class Bot:
    def __init__(self, game, settings: Settings, vision=None):
        self.game = game
        self.cfg = settings
        self.v = vision or GameVision()
        self.first_extra = False
        self.previous_ids = ()
        self.choice_stage = None
        self.review = None
        self.reset_available = True
        self.automatic = False
        self.prompts = frozenset(QUESTIONS)
        self.first_heart_at_well = True
        self.waiting_first_throw = False

    def well_polls(self, attempts, interval, *, allow_animation=True):
        """Keep normal retries, with a real-time grace period for the first throw."""
        extended = allow_animation and self.waiting_first_throw
        deadline = monotonic() + FIRST_THROW_TIMEOUT if extended else 0
        for attempt in count():
            last = attempt + 1 >= attempts and (not extended or monotonic() >= deadline)
            yield attempt, last
            if last:
                return
            if extended and attempt + 1 == attempts:
                logger.info("Жду окончания анимации первого Сердца у Колодца")
            self.game.pause(interval)

    def request_action(self, kind, message):
        if kind not in self.prompts:
            logger.info("Авто. %s", message)
        else:
            self.game.approve(message)

    def screen(self, panel):
        # A transition can hide the Well title for a few frames. Only sample again;
        # never catch failures from the input/focus guard or replay the last action.
        attempts = 9 if panel == "well" else 1
        for attempt, last in self.well_polls(attempts, 0.2, allow_animation=panel == "well"):
            frame = self.game.frame()
            actual = self.v.panel(frame)
            if actual == panel:
                self.v.position(frame, field=panel == "field")
                if attempt:
                    logger.info("Экран %s восстановился после %d пропусков", panel, attempt)
                return frame
            if actual == "stash" or last:
                raise SafetyError(f"Не найден ожидаемый экран {panel}, виден {actual}")
            if attempt == 0:
                logger.warning("Вместо %s виден %s. Жду без повторного клика", panel, actual)

    def clear(self):
        self.game.clear_hover()

    def transfer(self, src, dst, kind, panel):
        logger.info("Перенос %s %s → %s", kind, src, dst)
        before = self.screen(panel)
        require(
            self.v.item(before, src) == kind and self.v.item(before, dst) == "empty",
            f"Нельзя перенести {src} → {dst}",
        )
        self.game.click(src)
        self.game.move(TRANSFER_PARK)
        for attempt in range(7):
            held = self.screen(panel)
            source, target = self.v.item(held, src), self.v.item(held, dst)
            if source == target == "empty":
                break
            if (
                source == "other"
                and target == "empty"
                and self.v.picked_up_at_cursor(before, held, TRANSFER_PARK, kind)
            ):
                logger.info("Взятие подтверждено по значку предмета на курсоре")
                break
            if (
                attempt == 6
                or target in ("heart", "omen")
                or source not in (kind, "other", "empty")
            ):
                if isinstance(self.v, GameVision):
                    self.v.save_failed_pickup(before, held, src, dst, TRANSFER_PARK)
                raise SafetyError(
                    f"Взятие предмета не подтверждено: исходная {src} — {source}, "
                    f"целевая {dst} — {target}. Если предмет на курсоре, верните его "
                    f"в исходную ячейку перед продолжением."
                )
            if attempt == 0:
                logger.info("Жду обновления ячеек после взятия: %s → %s", source, target)
            self.game.pause(0.2)
        if panel == "stash":
            require(
                self.v.active_tab(held) == self.v.active_tab(before),
                "Вкладка изменилась во время переноса",
            )
        self.game.click(dst)
        self.clear()
        for _, last in self.well_polls(1, 0.2, allow_animation=dst == WELL):
            after = self.screen(panel)
            source, target = self.v.item(after, src), self.v.item(after, dst)
            if source == "empty" and target == kind:
                return
            require(
                not last and source == target == "empty",
                "Перенос не подтверждён, проверьте курсор",
            )

    def tab(self, destination):
        frame = self.screen("stash")
        names = [self.cfg.source, self.cfg.destination]
        tabs = self.v.tabs(frame, names)
        target = tabs[int(destination)]
        upper = isinstance(target, tuple)
        logger.info("Вкладки %s: %s", "сверху" if upper else "справа", tabs)
        if self.v.active_tab(frame) != target:
            self.game.click(target if upper else (968, round(139 + 31.5 * target)))
            self.clear()
        frame = self.screen("stash")
        require(
            self.v.active_tab(frame) == target and self.v.tabs(frame, names) == tabs,
            "Вкладка не подтверждена",
        )
        return frame

    def travel(self, dest, *, from_field=False, next_point=0, checkpoint=None):
        starting, close, points = (
            ("stash", (838, 91), self.cfg.to_well)
            if dest == "well"
            else ("well", (996, 295), self.cfg.to_stash)
        )
        require(points, "Не задан маршрут")
        require(0 <= next_point <= len(points), "Точка маршрута не найдена")
        if from_field:
            self.screen("field")
        elif dest != "stash" or self.v.panel(self.game.frame()) != "inventory":
            self.screen(starting)
            self.game.click(close)
            self.clear()
        if dest == "stash" and self.v.panel(self.game.frame()) == "inventory":
            self.screen("inventory")
            self.game.click((2515, 91))
            self.clear()
        for index, (tx, ty) in enumerate(points[next_point:], start=next_point):
            stalled = 0
            last = None
            for _ in range(35):
                frame = self.screen("field")
                x, y = self.v.position(frame, True)
                logger.info("Маршрут %s позиция %s цель %s", dest, (x, y), (tx, ty))
                dx, dy = tx - x, ty - y
                if max(abs(dx), abs(dy)) <= 6:
                    if checkpoint:
                        checkpoint(index + 1)
                    break
                distance = hypot(dx, dy)
                stalled = stalled + 1 if last is not None and distance >= last - 0.5 else 0
                require(stalled < 3, f"Маршрут заблокирован у {(x, y)}")
                last = distance
                keys = ""
                if abs(dx) > 5:
                    keys += "D" if dx > 0 else "A"
                if abs(dy) > 5:
                    keys += "S" if dy > 0 else "W"
                self.game.walk(keys, min(0.26, 0.018 * distance))
            else:
                raise SafetyError("Не удалось дойти до точки маршрута")
        self.open_panel(dest)

    def open_panel(self, dest):
        target = self.v.interaction(self.screen("field"), dest)
        logger.info("Объект %s %s", dest, target)
        require(target is not None, f"Не вижу объект {dest}")
        self.game.click(target)
        self.clear()
        for _ in range(25):
            if self.v.panel(self.game.frame()) == dest:
                self.screen(dest)
                if dest == "well":
                    self.first_heart_at_well = True
                return
            self.game.pause(0.15)
        raise SafetyError("Окно не открылось")

    def count(self, p, expected=None):
        self.game.move(p)
        self.game.pause(0.4 / self.cfg.speed)
        for _, last in self.well_polls(7, 0.18, allow_animation=p == WELL):
            frame = self.game.frame()
            try:
                number = self.v.revealed(frame)
            except SafetyError:
                if last:
                    if isinstance(self.v, GameVision):
                        self.v.save_failed_tooltip(frame)
                    raise
            else:
                if expected is None or number == expected:
                    break
                if last:
                    raise SafetyError(f"Ожидалось свойств {expected}, прочитано {number}")
        logger.info("Закреплено свойств %s", number)
        self.clear()
        return number

    def omen_cells(self, frame):
        return self.v.cells(frame, PACK, "omen")

    def supplies(self, frame):
        return {p: self.v.stack(frame, p) for p in self.omen_cells(frame)}

    def prepare(self, limit, prepared):
        output = self.tab(True)
        free = self.v.cells(output, STASH, "empty")
        require(free, "Вкладка готовых заполнена")
        frame = self.tab(False)
        loaded = self.v.cells(frame, PACK, "heart")
        held = self.supplies(frame)
        require(bool(loaded) == prepared, "Проверьте Сердца в инвентаре и параметр --prepared")
        if prepared:
            require(len(loaded) <= limit, "В инвентаре больше Сердец, чем разрешено")
            count, _ = self.cfg.plan(len(loaded), sum(held.values()), len(free))
            require(count == len(loaded), "Не хватает места или предзнаменований для партии")
            return loaded
        raw = self.v.cells(frame, STASH[12:], "heart")
        if not raw:
            return []
        stacks = {p: self.v.stack(frame, p) for p in self.v.cells(frame, STASH[:12], "omen")}
        slots = self.v.cells(frame, PACK, "empty")
        n, sources = plan_load(
            self.cfg, min(len(raw), limit, len(free)), len(slots), sum(held.values()), stacks, False
        )
        for src in sources:
            self.transfer(src, slots.pop(0), "omen", "stash")
        for src, dst in zip(raw[:n], slots):
            self.transfer(src, dst, "heart", "stash")
        return slots[:n]

    def ready(self, button, enabled):
        for attempt, _ in self.well_polls(15, 0.22):
            frame = self.screen("well")
            if self.v.item(frame, WELL) == "heart" and self.v.button(frame) == (button, enabled):
                return frame
            if attempt == 1:
                self.clear()
        raise SafetyError(
            f"Ожидалось {(button, enabled)}, видно {self.v.button(frame)} и {self.v.item(frame, WELL)}"
        )

    def checked_options(self, *, index=None, expected=None, previous=None, frame=None):
        """Retry only unreadable frames. A real change must never be accepted."""
        initial_read = index is None and expected is None and previous is None
        for attempt, last in self.well_polls(5, 0.35, allow_animation=initial_read):
            if frame is None or attempt:
                frame = self.ready("confirm", index is not None)
            if index is not None:
                require(self.v.selected(frame) == [index], "Другая строка выделена")
            offers = self.v.offers(frame)
            try:
                validate_offers(offers, self.choice_stage)
            except SafetyError as exc:
                logger.warning(
                    "OCR, попытка %d, выделение %s: %s. Строки %s",
                    attempt + 1,
                    index + 1 if index is not None else "нет",
                    exc,
                    [(o.modifier.id, o.value, round(o.confidence, 3), o.raw_text) for o in offers],
                )
                if last:
                    raise SafetyError(f"После {attempt + 1} чтений: {exc}") from exc
                continue
            if expected is not None:
                require(signature(offers) == signature(expected), "Варианты изменились")
            if previous is not None and signature(offers) == signature(previous):
                logger.info("Ещё видны варианты до сброса. Жду без повторного сброса")
                continue
            if attempt:
                logger.info("Варианты подтверждены с попытки %d", attempt + 1)
            return frame, offers
        raise SafetyError("После сброса варианты не изменились")

    def read_options(self, *, previous=None):
        # The button becomes visible before the animation finishes drawing the text.
        self.game.pause(0.45 / self.cfg.speed)
        return self.checked_options(previous=previous)[1]

    def set_omen(self, frame, use, *, at_stash=False):
        omens = self.omen_cells(frame)
        active = [p for p in omens if self.v.active_omen(frame, p)]
        require(len(active) <= 1, "Активны несколько предзнаменований")
        if bool(active) == use:
            return
        require(omens, "Нет предзнаменований")
        p = active[0] if active else omens[0]
        self.game.click(p, right=True)
        self.clear()
        for _ in range(6):
            check = self.screen("stash") if at_stash else self.ready("reveal", True)
            if self.v.item(check, p) == "omen" and self.v.active_omen(check, p) == use:
                return
            self.game.pause(0.2)
        raise SafetyError("Не удалось проверить оранжевую рамку предзнаменования")

    def use_omen(self, stage, stock):
        return self.cfg.needs_omen(stage, self.first_extra)

    def record_reveal(self, stage, use):
        self.reset_available = use

    def record_reset(self, offers):
        self.reset_available = False

    def reveal(self, stage):
        self.choice_stage = stage
        needs = self.cfg.needs_omen(stage, self.first_extra)
        frame = self.ready("reveal", True)
        stock = self.supplies(frame) if needs else {}
        use = self.use_omen(stage, stock)
        require(not use or stock, "Нет предзнаменований")
        note = (
            "Активировать одно предзнаменование и раскрыть"
            if use
            else "Раскрыть без предзнаменования"
        )
        if needs and not use:
            note = "Раскрыть БЕЗ предзнаменования. Сброс будет недоступен"
        self.request_action("reveal", f"Этап {stage} из 4. {note}.")
        if "reveal" in self.prompts:
            require(self.count(WELL) == stage - 1, "Этап изменился")
        frame = self.ready("reveal", True)
        if needs:
            require(self.supplies(frame) == stock, "Запас изменился")
        self.set_omen(frame, use)
        self.record_reveal(stage, use)
        self.game.click(BUTTON)
        self.game.pause(1.3 / self.cfg.speed)
        return self.read_options()

    def recommend(self, ctx, offers, can_reset):
        suggested = decide(
            self.cfg,
            ctx,
            offers,
            rerolled=not can_reset,
            first_extra=self.first_extra,
            previous_ids=self.previous_ids,
        )
        if self.review is None:
            return suggested
        idx = self.review(self.game, ctx.stage, offers, suggested, suggested is None)
        require((idx is None and suggested is None) or idx in (0, 1, 2), "Неверный выбор")
        self.clear()
        logger.info("Рекомендация %s, выбор игрока %s", suggested, idx)
        return idx

    def choose(self, ctx, offers):
        self.choice_stage = ctx.stage
        logger.info(
            "Этап %d, варианты %s",
            ctx.stage,
            [(o.modifier.id, o.value, o.confidence) for o in offers],
        )
        can_reset = self.reset_available and self.cfg.needs_omen(ctx.stage, self.first_extra)
        idx = self.recommend(ctx, offers, can_reset)
        if idx is None:
            require(can_reset, "Сброс уже использован или недоступен")
            frame = self.ready("confirm", False)
            p = self.v.reroll(frame)
            self.request_action(
                "reroll", f"Этап {ctx.stage}. Экстры нет. Один раз сбросить варианты."
            )
            if "reroll" in self.prompts:
                self.clear()
            frame, _ = self.checked_options(expected=offers)
            require(self.v.reroll(frame) == p, "Перед сбросом изменилась кнопка")
            self.record_reset(offers)
            self.game.click(p)
            self.clear()
            self.game.pause(1.3 / self.cfg.speed)
            offers = self.read_options(previous=offers)
            idx = self.recommend(ctx, offers, False)
        require(idx is not None, "Повторный сброс недопустим")
        if not self.automatic:
            current = self.read_options()
            decide(self.cfg, ctx, current, rerolled=True)
            require(signature(current) == signature(offers), "Варианты изменились")
        else:
            self.ready("confirm", False)
        self.game.click((835, ROWS[idx]))
        # Move directly toward the next action, out of the three OCR rows.
        self.game.move(BUTTON)
        self.game.pause(0.15 / self.cfg.speed)
        frame = self.ready("confirm", True)
        require(self.v.selected(frame) == [idx], "Другая строка выделена")
        self.confirm(ctx, offers, idx)

    def confirm(self, ctx, offers, idx):
        self.checked_options(index=idx, expected=offers)
        self.request_action(
            "confirm", f"Этап {ctx.stage}. Закрепить строку {idx + 1}?\n{offers[idx].raw_text}"
        )
        if "confirm" in self.prompts:
            self.clear()
            self.checked_options(index=idx, expected=offers)
        else:
            frame = self.ready("confirm", True)
            require(self.v.selected(frame) == [idx], "Выбор изменился перед подтверждением")
        self.game.click(BUTTON)
        self.game.pause(0.45 / self.cfg.speed)
        if self.automatic:
            self.ready("reveal", ctx.stage < 4)
            logger.info("Подтверждён переход после этапа %d", ctx.stage)
        else:
            self.count(WELL, expected=ctx.stage)
        self.record_choice(ctx.stage, offers[idx].modifier.id)
        ctx.selected.append(offers[idx])

    def record_choice(self, stage, mid):
        if stage == 1:
            self.waiting_first_throw = False
            self.first_extra = mid in EXTRA_IDS
            self.previous_ids = ()
        self.previous_ids += (mid,)

    def craft(self, point, *, checked_raw=False):
        self.waiting_first_throw = self.first_heart_at_well
        self.first_heart_at_well = False
        self.transfer(point, WELL, "heart", "well")
        if not (checked_raw and self.automatic):
            require(self.count(WELL) == 0, "Сердце уже раскрывалось")
        self.finish(point, 0, False)

    def finish(self, point, completed, pending):
        if completed == 0:
            self.first_extra = False
            self.previous_ids = ()
        ctx = CraftContext()
        for stage in range(completed + 1, 5):
            self.choice_stage = ctx.stage = stage
            offers = self.read_options() if pending else self.reveal(stage)
            pending = False
            self.choose(ctx, offers)
        self.ready("reveal", False)
        if self.automatic and not self.quick_return:
            self.count(WELL, expected=4)
        self.transfer(WELL, point, "heart", "well")

    @property
    def quick_return(self):
        return False

    def resume_item(self, point):
        self.waiting_first_throw = self.first_heart_at_well
        self.first_heart_at_well = False
        completed = self.count(WELL)
        if completed:
            self.waiting_first_throw = False
        self.choice_stage = completed + 1 if completed < 4 else None
        state = self.v.button(self.screen("well"))
        require(
            state[0] == "confirm" or state == ("reveal", completed < 4),
            "Не опознана кнопка Колодца",
        )
        require(completed < 4 or state == ("reveal", False), "Неверное состояние Колодца")
        if state == ("confirm", True):
            frame = self.ready("confirm", True)
            indices = self.v.selected(frame)
            require(len(indices) == 1, "Неоднозначное выделение строки")
            ctx = CraftContext(completed + 1)
            idx = indices[0]
            _, offers = self.checked_options(index=idx, frame=frame)
            if self.review is not None or "choice" not in self.prompts:
                # The player may have changed the highlight while paused.
                # Never interpret a highlighted row as permission to commit it.
                idx = self.recommend(ctx, offers, False)
                self.checked_options(index=indices[0], expected=offers)
                if idx != indices[0]:
                    self.game.click((835, ROWS[idx]))
                    self.clear()
                    require(
                        self.v.selected(self.ready("confirm", True)) == [idx],
                        "Не удалось изменить выделенную строку",
                    )
            self.confirm(ctx, offers, idx)
            completed += 1
            state = ("reveal", completed < 4)
        self.finish(point, completed, state[0] == "confirm")

    def run(self, limit=1, prepared=False, resume=False):
        require(limit >= 1, "Положительный лимит обязателен")
        self.clear()
        if resume and self.v.panel(self.game.frame()) == "inventory":
            require(limit == 1 and not prepared, "Можно вернуть только одно Сердце")
            frame = self.screen("inventory")
            require(
                self.v.item(frame, PACK[0]) == "heart" and self.count(PACK[0]) == 4,
                "В первой ячейке нет готового Сердца",
            )
        elif resume:
            require(limit == 1 and not prepared, "Продолжать можно одно Сердце в Колодце")
            frame = self.screen("well")
            require(self.v.item(frame, WELL) == "heart", "Колодец пуст")
            require(self.v.item(frame, PACK[0]) == "empty", "Освободите первую ячейку инвентаря")
            self.resume_item(PACK[0])
        elif self.v.panel(self.game.frame()) == "field":
            self.open_panel("stash")
        total = 0
        while total < limit:
            if resume:
                points = [PACK[0]]
            else:
                points = self.prepare(limit - total, prepared)
                if not points:
                    break
                prepared = False
                self.travel("well")
                for point in points:
                    self.craft(point)
            self.travel("stash")
            self.set_omen(self.screen("stash"), False, at_stash=True)
            out = self.tab(True)
            slots = self.v.cells(out, STASH, "empty")
            require(len(slots) >= len(points), "Недостаточно места в приёмной вкладке")
            for src, dst in zip(points, slots):
                require(self.count(src) == 4, "Выгрузка нераскрытого Сердца отменена")
                require(
                    self.v.active_tab(self.screen("stash")) == self.v.active_tab(out),
                    "Вкладка изменилась",
                )
                self.transfer(src, dst, "heart", "stash")
                total += 1
                print(f"Выгружено {total} из {limit}", flush=True)
        return total
