"""Supervised trips until all Hearts found at startup have been deposited."""

from __future__ import annotations

import logging
import shutil
from datetime import datetime
from pathlib import Path

from .batch import allowed
from .bot import Bot, signature
from .game_vision import PACK, STASH, WELL, require
from .party import Trip, plan_load

logger = logging.getLogger(__name__)


class FullCycle(Bot):
    def __init__(
        self, game, settings, vision, review, path=Path("logs/trip.json"), *, automatic=False
    ):
        super().__init__(game, settings, vision)
        self.prompts = frozenset() if automatic else settings.prompts
        self.automatic = self.prompts.isdisjoint({"choice", "reveal", "confirm", "reroll"})
        self.review = review if "choice" in self.prompts else None
        self.path = path
        self.trip: Trip
        self.current = None
        self.raw = allowed(STASH, settings.source_map, "H")
        self.stock_cells = allowed(STASH, settings.source_map, "O")
        self.output = allowed(STASH, settings.destination_map, "H")
        self.hearts = allowed(PACK, settings.pack_map, "H")
        self.omens = allowed(PACK, settings.pack_map, "O")

    @property
    def quick_return(self):
        return self.cfg.quick_well and len(self.hearts) == len(PACK)

    def omen_cells(self, frame):
        cells = self.v.cells(frame, PACK, "omen")
        require(
            not any(self.v.active_omen(frame, p) for p in cells if p not in self.omens),
            "Отключите активное предзнаменование вне рабочей зоны",
        )
        return [p for p in cells if p in self.omens]

    def save(self):
        self.trip.save(self.path)

    def start(self, *, single_heart=False):
        if self.v.panel(self.game.frame()) == "field":
            self.open_panel("stash")
        output = self.tab(True)
        capacity = len(self.v.cells(output, self.output, "empty"))
        frame = self.tab(False)
        require(
            not self.v.cells(frame, self.hearts, "heart"),
            "Уберите Сердца из рабочей зоны инвентаря",
        )
        raw = self.v.cells(frame, self.raw, "heart")
        trial_slot = None
        if single_heart:
            require(raw, "Для калибровки нужно сырое Сердце в исходной рабочей зоне")
            raw = raw[:1]
            self.raw = raw
            trial_slot = STASH.index(raw[0])
        count = len(raw)
        require(capacity >= count, f"Нужно {count} мест для готовых Сердец, свободно {capacity}")
        self.trip = Trip(
            self.cfg.source,
            self.cfg.destination,
            count,
            self.cfg.reroll_first,
            layout=self.cfg.layout,
            trial_source_slot=trial_slot,
        )
        if not count:
            logger.info("В рабочей зоне нет Сердец. Новая партия не создана.")
            return
        held = sum(self.supplies(frame).values())
        stacks = self.stash_stacks(frame)
        stock = held + sum(stacks.values())
        missing = max(0, count * sum(self.cfg.stages) - stock)
        require(
            not missing or not self.cfg.stop_on_shortage, f"Не хватает предзнаменований: {missing}"
        )
        # A bad layout must be fixable without leaving a locked, unstarted trip.
        self.allocate(frame, count, held, stacks, bool(missing))
        logger.info("В партии %d Сердец, запас %d, дефицит %d", count, stock, missing)
        if missing:
            self.request_action(
                "shortage",
                f"Сердец — {count}, предзнаменований — {stock}. Не хватает {missing}.\n"
                f"Разрешить {missing} раскрытий без запланированной возможности сброса?\n"
                "Чтобы пополнить запас, выберите «Нет».",
            )
            self.clear()
            self.trip.shortage = missing
        # Leave the old checkpoint in place until Trip.save atomically replaces it.
        if self.path.exists():
            archive = self.path.parent / "archive"
            archive.mkdir(exist_ok=True)
            backup = archive / f"trip-{datetime.now():%Y%m%d-%H%M%S-%f}.json"
            with self.path.open("rb") as src, backup.open("xb") as dst:
                shutil.copyfileobj(src, dst)
            logger.info("Предыдущая партия сохранена в %s", backup)
        self.save()

    def stash_stacks(self, frame):
        return {p: self.v.stack(frame, p) for p in self.v.cells(frame, self.stock_cells, "omen")}

    def allocate(self, frame, wanted, held, stacks, allow_short):
        empty = self.v.cells(frame, self.hearts, "empty")
        supply_slots = self.v.cells(frame, self.omens, "empty")
        supply_slots.sort(key=lambda p: p in self.hearts)
        n, sources = plan_load(
            self.cfg,
            wanted,
            len(set(empty) | set(supply_slots)),
            held,
            stacks,
            allow_short,
            heart_slots=len(empty),
            omen_slots=len(supply_slots),
        )
        supply_slots = supply_slots[: len(sources)]
        targets = [p for p in empty if p not in supply_slots][:n]
        return targets, list(zip(sources, supply_slots, strict=True))

    def check_pack(self, frame):
        points = [PACK[i] for i in self.trip.slots]
        actual = self.v.cells(frame, self.hearts, "heart")
        require(set(actual) <= set(points), "В инвентаре есть Сердце вне текущего рейса")
        return [p for p in points if p not in actual]

    def load(self):
        frame = self.tab(False)
        raw = self.v.cells(frame, self.raw, "heart")
        missing = self.check_pack(frame)
        loaded = [i for i in self.trip.slots if PACK[i] not in missing]
        require(len(raw) + len(loaded) == self.trip.remaining, "Запас Сердец изменился")
        if loaded:
            # An interruption during pickup may leave a shorter but valid trip.
            self.trip.slots = loaded
        else:
            held = sum(self.supplies(frame).values())
            stacks = self.stash_stacks(frame)
            require(
                held + sum(stacks.values()) + self.trip.shortage >= len(raw) * sum(self.cfg.stages),
                "Запас предзнаменований изменился",
            )
            targets, transfers = self.allocate(
                frame, len(raw), held, stacks, self.trip.shortage > 0
            )
            self.trip.slots = [PACK.index(p) for p in targets]
            self.save()
            for src, dst in transfers:
                self.transfer(src, dst, "omen", "stash")
            for src, dst in zip(raw, targets):
                self.transfer(src, dst, "heart", "stash")
        loaded_frame = self.screen("stash")
        require(not self.check_pack(loaded_frame), "Партия загружена не полностью")
        self.check_stock(len(self.trip.slots) * sum(self.cfg.stages), self.supplies(loaded_frame))
        self.trip.next_point = 0
        self.trip.phase = "craft"
        self.save()
        logger.info("Загружено %d, всего осталось %d", len(self.trip.slots), self.trip.remaining)

    def check_stock(self, needed, stock):
        available = sum(stock.values())
        missing = needed - available
        require(not self.cfg.stop_on_shortage or missing <= 0, "Не хватает предзнаменований")
        if missing > self.trip.shortage:
            self.request_action(
                "shortage",
                f"В инвентаре предзнаменований — {available}. Для этого рейса нужно {needed}.\n"
                f"Продолжить и разрешить {missing} раскрытий без запланированного сброса?",
            )
            self.clear()
            self.trip.shortage = missing
            self.save()

    def use_omen(self, stage, stock):
        if not self.cfg.needs_omen(stage, self.first_extra):
            return False
        reserved = sum(
            self.cfg.needs_omen(i, stage == 1 or self.first_extra) for i in range(stage, 5)
        )
        if self.trip.pending != [self.current, stage, False]:
            later = len(self.trip.slots) - self.trip.slots.index(self.current) - 1
            self.check_stock(later * sum(self.cfg.stages) + reserved, stock)
        if sum(stock.values()) >= reserved:
            return True
        require(
            self.trip.shortage > 0 or self.trip.pending == [self.current, stage, False],
            "Запас неожиданно закончился",
        )
        return False

    def record_choice(self, stage, mid):
        super().record_choice(stage, mid)
        self.trip.first_extra = self.first_extra
        self.trip.previous_ids = list(self.previous_ids)
        self.save()

    def record_reveal(self, stage, use):
        super().record_reveal(stage, use)
        pending = [self.current, stage, use]
        if (
            self.cfg.needs_omen(stage, self.first_extra)
            and not use
            and pending != self.trip.pending
        ):
            self.trip.shortage -= 1
        self.trip.first_extra = self.first_extra
        self.trip.pending = pending
        self.trip.previous_ids = list(self.previous_ids)
        self.trip.before_reset = []
        self.save()

    def record_reset(self, offers):
        super().record_reset(offers)
        self.trip.before_reset = signature(offers)
        self.save()

    def choose(self, ctx, offers):
        pending = self.trip.pending
        if pending[:2] == [self.current, ctx.stage - 1] and not self.cfg.needs_omen(
            ctx.stage, self.first_extra
        ):
            # resume_item obtained the current stage from the item tooltip.
            # A manual reveal is safe to adopt only without a possible paid reset.
            logger.info("Ручной переход на этап %d, повторное раскрытие не требуется", ctx.stage)
            self.record_reveal(ctx.stage, False)
            pending = self.trip.pending
        require(pending[:2] == [self.current, ctx.stage], "Этап не совпадает с сохранением")
        if self.trip.before_reset:
            require(
                signature(offers) != self.trip.before_reset,
                "Сброс не подтверждён. Проверьте варианты вручную",
            )
        self.reset_available = pending[2] and not self.trip.before_reset
        super().choose(ctx, offers)

    def transfer(self, src, dst, kind, panel):
        if not (self.cfg.quick_well and panel == "well" and kind == "heart") or (
            src == WELL and not self.quick_return
        ):
            return super().transfer(src, dst, kind, panel)
        frame = self.screen(panel)
        require(
            self.v.item(frame, src) == "heart" and self.v.item(frame, dst) == "empty",
            "Ячейки для быстрого переноса изменились",
        )
        previous = set(self.v.cells(frame, PACK, "heart"))
        free = set(self.v.cells(frame, PACK, "empty"))
        require(
            (src == WELL and dst in free) or (dst == WELL and src in previous),
            "Неизвестное направление быстрого переноса",
        )
        logger.info("Ctrl+ЛКМ по %s", src)
        self.game.quick_click(src)
        self.clear()
        for _ in self.well_polls(6, 0.18, allow_animation=dst == WELL):
            after = self.screen(panel)
            actual = set(self.v.cells(after, PACK, "heart"))
            if self.v.item(after, src) == "empty":
                if (
                    dst == WELL
                    and self.v.item(after, WELL) == "heart"
                    and actual == previous - {src}
                ):
                    logger.info("Сердце помещено в Колодец")
                    return
                if src == WELL and previous < actual and len(actual - previous) == 1:
                    target = (actual - previous).pop()
                    require(target in free, "Занятая ячейка изменилась")
                    self.count(target, expected=4)
                    self.trip.slots[self.trip.slots.index(PACK.index(dst))] = PACK.index(target)
                    self.trip.pending = []
                    self.trip.before_reset = []
                    self.save()
                    logger.info("Готовое Сердце возвращено в %s", target)
                    return
        raise RuntimeError("Быстрый перенос не подтверждён, повторного клика не было")

    def process(self, *, one=False):
        frame = self.screen("well")
        verified = set()
        # A player can return the finished jewel to another free cell while paused.
        if self.trip.pending and self.v.item(frame, WELL) == "empty":
            old = self.trip.pending[0]
            actual = {PACK.index(p) for p in self.v.cells(frame, self.hearts, "heart")}
            expected = set(self.trip.slots)
            extra = actual - expected
            if (
                expected - actual == {old}
                and len(extra) == 1
                and self.v.item(frame, PACK[old]) == "empty"
            ):
                new = extra.pop()
                require(self.count(PACK[new]) == 4, "Перемещённое Сердце не готово")
                verified.add(new)
                self.trip.slots[self.trip.slots.index(old)] = new
                self.trip.pending = []
                self.trip.before_reset = []
                self.save()
                logger.info("Готовое Сердце перемещено игроком из %s в %s", old, new)
                frame = self.screen("well")
        missing = self.check_pack(frame)
        if self.v.item(frame, WELL) == "heart":
            require(len(missing) == 1, "Не удалось сопоставить Сердце с местом в инвентаре")
            self.current = PACK.index(missing[0])
            self.first_extra = self.trip.pending[:1] == [self.current] and self.trip.first_extra
            self.previous_ids = (
                tuple(self.trip.previous_ids) if self.trip.pending[:1] == [self.current] else ()
            )
            self.resume_item(missing[0])
            if one:
                return True
        else:
            require(not missing and self.v.item(frame, WELL) == "empty", "Проверьте ячейку Колодца")
        for idx in self.trip.slots:
            point = PACK[idx]
            if point in missing or idx in verified:
                continue
            self.current = idx
            completed = self.count(point)
            if completed == 4:
                continue
            require(completed == 0, "В инвентаре частично раскрытое Сердце")
            self.craft(point, checked_raw=True)
            if one:
                return True
        if one:
            return False
        self.trip.next_point = 0
        self.trip.phase = "unload"
        self.trip.pending = []
        self.trip.before_reset = []
        self.save()

    def deposit_done(self):
        self.trip.slots.pop(0)
        self.trip.remaining -= 1
        self.trip.depositing = None
        self.save()
        logger.info("Выгружено Сердце, осталось %d", self.trip.remaining)

    def unload(self):
        self.set_omen(self.screen("stash"), False, at_stash=True)
        out = self.tab(True)
        if self.trip.depositing is not None:
            src = PACK[self.trip.slots[0]]
            dst = STASH[self.trip.depositing]
            if self.v.item(out, src) == "empty":
                require(
                    self.v.item(out, dst) == "heart" and self.count(dst) == 4,
                    "Последняя выгрузка не подтверждена. Проверьте курсор и ячейки",
                )
                self.deposit_done()
        require(not self.check_pack(out), "Не все готовые Сердца в инвентаре")
        slots = self.v.cells(out, self.output, "empty")
        require(len(slots) >= len(self.trip.slots), "Недостаточно места в приёмной вкладке")
        for dst in slots[: len(self.trip.slots)]:
            src = PACK[self.trip.slots[0]]
            require(self.count(src) == 4, "Выгрузка нераскрытого Сердца отменена")
            require(
                self.v.active_tab(self.screen("stash")) == self.v.active_tab(out),
                "Приёмная вкладка изменилась",
            )
            self.trip.depositing = STASH.index(dst)
            self.save()
            self.transfer(src, dst, "heart", "stash")
            self.deposit_done()
        self.trip.phase = "loading"
        self.save()

    def return_supplies(self):
        frame = self.tab(False)
        require(not self.v.cells(frame, self.raw, "heart"), "В рабочей зоне остались Сердца")
        self.set_omen(frame, False, at_stash=True)
        frame = self.screen("stash")
        leftovers = self.omen_cells(frame)
        slots = self.v.cells(frame, self.stock_cells, "empty")
        require(len(slots) >= len(leftovers), "Освободите место в зоне предзнаменований")
        for src, dst in zip(leftovers, slots):
            self.transfer(src, dst, "omen", "stash")
        require(not self.omen_cells(self.screen("stash")), "Остались предзнаменования")
        self.tab(True)

    def waypoint(self, index):
        self.trip.next_point = index
        self.save()

    def go(self, dest):
        panel = self.v.panel(self.game.frame())
        if panel == dest:
            return
        if panel == "stash":
            require(not self.check_pack(self.screen("stash")), "Проверьте загруженную партию")
        self.travel(
            dest,
            from_field=panel == "field",
            next_point=self.trip.next_point if panel == "field" else 0,
            checkpoint=self.waypoint,
        )

    def run_all(self, resume=False, *, single_heart=False):
        if single_heart and not resume:
            require(not self.path.exists(), "Сначала завершите сохранённую партию")
        if resume:
            self.trip = Trip.read(self.path, self.cfg)
            if single_heart:
                require(
                    self.trip.trial_source_slot is not None,
                    "Сохранение не относится к пробному циклу",
                )
            if self.trip.trial_source_slot is not None:
                self.raw = [STASH[self.trip.trial_source_slot]]
        self.clear()
        if not resume:
            self.start(single_heart=single_heart)
            if not self.trip.remaining:
                return 0
        total = self.trip.remaining
        while self.trip.remaining:
            if self.trip.phase == "loading":
                self.load()
            if self.trip.phase == "craft":
                self.go("well")
                self.process()
            if self.trip.phase == "unload":
                self.go("stash")
                self.unload()
        self.return_supplies()
        self.path.unlink()
        return total

    def run_next(self):
        self.trip = Trip.read(self.path, self.cfg)
        require(self.trip.phase == "craft", "Для одного Сердца нужна партия у Колодца")
        self.clear()
        return int(self.process(one=True))
