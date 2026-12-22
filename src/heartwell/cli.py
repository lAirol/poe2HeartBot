from __future__ import annotations

import argparse
import logging
import sys
import time
from dataclasses import replace
from pathlib import Path

import cv2

from .calibration import load_profile
from .capture import capture_monitor
from .catalog import load_catalog
from .controller import CraftController
from .decision import DecisionEngine
from .display import FULL_HD, REFERENCE, ClientArea, reference_canvas
from .observer import ScreenObserver
from .simulator import WellSimulator

logger = logging.getLogger(__name__)


def simulate(seed: int) -> int:
    catalog = load_catalog()
    simulator = WellSimulator(catalog, seed)
    controller = CraftController(DecisionEngine())
    controller.start()
    for stage in range(1, 5):
        offers = simulator.offers(stage)
        choice = controller.ingest(offers)
        assert choice is not None
        print(f"Stage {stage}: {choice.offer.modifier.template} | {choice.explanation}")
        controller.confirm()
    print("Simulation complete; no mouse or keyboard commands were sent.")
    return 0


def observe(
    profile_path: Path,
    monitor: int,
    once: bool,
    interval: float,
    save_frame: Path | None = None,
) -> int:
    profile = load_profile(profile_path)
    observer = ScreenObserver(profile)
    previous = None
    print("Observer started in read-only mode; no mouse or keyboard commands will be sent.")
    try:
        while True:
            frame = capture_monitor(monitor)
            if save_frame is not None:
                save_frame.parent.mkdir(parents=True, exist_ok=True)
                success, encoded = cv2.imencode(save_frame.suffix or ".png", frame)
                if not success:
                    raise RuntimeError(f"Cannot encode frame: {save_frame}")
                encoded.tofile(save_frame)
                print(f"Saved frame: {save_frame}")
                save_frame = None
            result = observer.observe(frame)
            signature = (result.screen.state, result.action, result.message)
            if signature != previous:
                print(
                    f"[{result.screen.state.name} {result.screen.confidence:.2f}] "
                    f"{result.action.name}: {result.message}"
                )
                if result.choice is not None:
                    print(
                        f"  Suggested: {result.choice.offer.raw_text} ({result.choice.explanation})"
                    )
                previous = signature
            if once:
                return 0
            time.sleep(interval)
    except KeyboardInterrupt:
        print("Observer stopped.")
        return 0


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Heart of the Well")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--simulate", action="store_true", help="run a four-stage simulation")
    mode.add_argument("--observe", action="store_true", help="observe the live screen read-only")
    mode.add_argument("--live", action="store_true", help="send real input, ask before rolls")
    mode.add_argument("--check-file", type=Path, help="check a saved stash frame without input")
    mode.add_argument("--inspect-frame", type=Path, help="diagnose a native game screenshot")
    mode.add_argument(
        "--capture-client",
        type=Path,
        metavar="PNG",
        help="save the focused game client without input",
    )
    parser.add_argument("--settings", type=Path, default=Path("config/bot.json"))
    live_mode = parser.add_mutually_exclusive_group()
    parser.add_argument(
        "--trial-full-hd", action="store_true", help="calibration cycle on one Heart at 1920×1080"
    )
    live_mode.add_argument(
        "--all", action="store_true", help="process the whole source tab with review"
    )
    live_mode.add_argument(
        "--resume-batch", action="store_true", help="resume saved supervised trips"
    )
    live_mode.add_argument(
        "--prepared", action="store_true", help="start with supplies in backpack"
    )
    live_mode.add_argument(
        "--resume-well", action="store_true", help="continue one Heart in the Well"
    )
    parser.add_argument("--limit", type=int, help="total number of Hearts")
    prompts = parser.add_mutually_exclusive_group()
    prompts.add_argument("--auto", action="store_true", help="run this live batch without dialogs")
    prompts.add_argument("--custom", action="store_true", help="ask only the configured questions")
    parser.add_argument("--next", action="store_true", help="stop after one Heart at the Well")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--profile", type=Path, default=Path("config/poe2_ru_2560x1440.json"))
    parser.add_argument("--monitor", type=int, default=1)
    parser.add_argument("--once", action="store_true", help="capture and classify one frame")
    parser.add_argument("--interval", type=float, default=0.75)
    parser.add_argument("--save-frame", type=Path, help="save the next captured frame")
    args = parser.parse_args()
    batch = args.all or args.resume_batch or args.trial_full_hd
    if args.trial_full_hd and (
        not args.live
        or args.auto
        or args.custom
        or args.all
        or args.prepared
        or args.resume_well
        or args.next
    ):
        parser.error("--trial-full-hd requires --live and only supports --resume-batch")
    if args.next and not args.resume_batch:
        parser.error("--next requires --live --resume-batch")
    if (args.auto or args.custom) and not batch:
        parser.error("--auto/--custom require --live and either --all or --resume-batch")
    if batch and (not args.live or args.limit is not None):
        parser.error("--all and --resume-batch require --live without --limit")
    if args.limit is None:
        args.limit = 1
    if args.live or args.check_file or args.inspect_frame or args.capture_client:
        from .batch import LIVE_RESOLUTION, Settings
        from .bot import Bot
        from .game_vision import PACK, STASH, GameVision, load_image, require

        try:
            if args.capture_client:
                from .windows import WindowsGame

                if sys.platform != "win32" or args.capture_client.suffix.lower() != ".png":
                    parser.error("--capture-client requires Windows and a .png output path")
                frame = WindowsGame(resolution=None).native_frame()
                ok, data = cv2.imencode(".png", frame)
                require(ok, "Не удалось записать PNG")
                args.capture_client.parent.mkdir(parents=True, exist_ok=True)
                with args.capture_client.open("xb") as output:
                    output.write(data.tobytes())
                print(
                    f"Снимок клиента {frame.shape[1]}×{frame.shape[0]} сохранён в {args.capture_client}"
                )
                return 0
            cfg = Settings.load(args.settings)
            if args.inspect_frame:
                from .diagnostics import inspect_frame

                inspect_frame(load_image(args.inspect_frame), cfg)
                return 0
            if args.trial_full_hd:
                cfg = replace(cfg, resolution="1920x1080")
            elif args.live and cfg.resolution != LIVE_RESOLUTION:
                raise ValueError(
                    f"Для запуска в {cfg.resolution} нужна калибровка. Доступно 2560×1440."
                )
            if args.check_file:
                frame = load_image(args.check_file)
                if frame.shape[1::-1] not in (FULL_HD, REFERENCE):
                    frame = reference_canvas(frame)
                area = ClientArea(0, 0, *frame.shape[1::-1])
                frame = area.normalize(frame)
                vision = GameVision(size=area.size)
                require(vision.panel(frame) == "stash", "Нужен снимок открытого тайника")
                print("Положение", vision.position(frame))
                for name, grid in (("Тайник", STASH), ("Инвентарь", PACK)):
                    stacks = vision.cells(frame, grid, "omen")
                    print(
                        name,
                        "Сердец",
                        len(vision.cells(frame, grid, "heart")),
                        "предзнаменований",
                        sum(vision.stack(frame, p) for p in stacks),
                        "пустых ячеек",
                        len(vision.cells(frame, grid, "empty")),
                    )
                return 0
            if sys.platform != "win32" or args.limit < 1:
                parser.error("--live requires Windows and --limit >= 1")
            from .windows import WindowsGame

            vision = GameVision(size=FULL_HD) if args.trial_full_hd else GameVision()

            Path("logs").mkdir(exist_ok=True)
            logging.basicConfig(
                handlers=[
                    logging.FileHandler("logs/live.log", encoding="utf-8"),
                    logging.StreamHandler(),
                ],
                format="%(asctime)s %(message)s",
                level=logging.INFO,
            )
            if batch:
                # Console launches without an explicit mode still require confirmation.
                mode = "auto" if args.auto else "custom" if args.custom else "manual"
                cfg = replace(cfg, prompt_mode=mode)
                from .full_cycle import FullCycle

                review = None
                if "choice" in cfg.prompts:
                    try:
                        from .review import review as open_review
                    except ImportError as exc:
                        raise RuntimeError("Установите PySide6 для окна выбора") from exc

                    def review(game, stage, offers, suggestion, can_reset):
                        return open_review(
                            game,
                            stage,
                            offers,
                            suggestion,
                            can_reset,
                            previous_ids=bot.previous_ids if cfg.prefer_pairs else (),
                        )

                logger.info(
                    "Полный цикл. Продолжение %s, режим %s, скорость ×%g, вопросы %s",
                    args.resume_batch,
                    mode,
                    cfg.speed,
                    sorted(cfg.prompts),
                )
                bot = FullCycle(
                    WindowsGame(speed=cfg.speed, resolution=cfg.resolution), cfg, vision, review
                )
                if args.next:
                    done = bot.run_next()
                    logger.info("Обработано у Колодца %d", done)
                    print("Обработано у Колодца", done)
                    return 0
                done = bot.run_all(args.resume_batch, single_heart=args.trial_full_hd)
            else:
                require(
                    cfg.layout == Settings(cfg.source, cfg.destination).layout,
                    "Для своей раскладки и этапов используйте панель или --all / --resume-batch",
                )
                require(
                    not Path("logs/trip.json").exists(),
                    "Сначала завершите партию через --resume-batch",
                )
                logger.info("Запуск. Лимит %s, подготовлено %s", args.limit, args.prepared)
                done = Bot(WindowsGame(), cfg, vision).run(
                    args.limit, args.prepared, args.resume_well
                )
            logger.info("Выгружено %s", done)
            print("Готовых Сердец выгружено", done)
            return 0
        except (RuntimeError, ValueError, OSError, KeyboardInterrupt) as exc:
            if args.live:
                logger.error("Остановлено. %s", exc)
            print(f"Остановлено. {exc}", file=sys.stderr)
            return 1
    if args.simulate:
        return simulate(args.seed)
    if args.observe:
        return observe(args.profile, args.monitor, args.once, args.interval, args.save_frame)
    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
