"""Foreground-only Windows input for the explicit --live command."""

import ctypes
import logging
import os
import random
import time
from ctypes import wintypes
from math import hypot, sin, tau

from .capture import capture_region
from .controller import SafetyError
from .display import REFERENCE, ClientArea
from .game_vision import require

logger = logging.getLogger(__name__)
REFERENCE_AREA = ClientArea(0, 0, *REFERENCE)


def cursor_path(start, target, rng=random, *, area=REFERENCE_AREA):
    """Vary the curve and speed while keeping both endpoints exact."""
    x, y = start
    dx, dy = target[0] - x, target[1] - y
    distance = hypot(dx, dy)
    if not distance:
        return
    duration = min(0.52, (0.075 + distance**0.5 * 0.008) * rng.uniform(0.82, 1.17))
    steps = max(2, round(duration * 90))
    bend = rng.choice((-1, 1)) * min(rng.uniform(0.022, 0.064), 42 / distance)
    phase = rng.uniform(0, tau)
    drift = rng.uniform(-0.15, 0.15)
    wobble = min(0.015, 6 / distance)
    last = start
    for i in range(1, steps + 1):
        t = i / steps
        t += drift * t * (1 - t)
        s = t**3 * (10 - 15 * t + 6 * t * t)
        arc = 4 * s * (1 - s) * (bend * (0.7 + 0.6 * t) + wobble * sin(2 * tau * t + phase))
        point = (
            min(area.left + area.width - 1, max(area.left, round(x + dx * s - dy * arc))),
            min(area.top + area.height - 1, max(area.top, round(y + dy * s + dx * arc))),
        )
        if point != last:
            yield duration * t, point
            last = point


def hover_exit(point):
    """Choose a nearby margin to dismiss item tooltips and expose text."""
    x, y = point
    if 20 <= x <= 870 and 125 <= y < 158:
        return (x, 85)
    if 918 <= x <= 1035 and 120 <= y <= 475:
        return (1055, y)
    if 1680 <= x <= 2559 and 780 <= y <= 1148:
        return min(((1650, y), (x, 773), (x, 1153)), key=lambda p: hypot(p[0] - x, p[1] - y))
    if 10 <= x <= 875 and 158 <= y <= 1015:
        if 760 <= x <= 912 and 340 <= y <= 640:
            return (736 if x < 836 else 936, y)
        if 490 <= x <= 875 and 645 <= y <= 980:
            return (x, 1049)
        return min(((x, 1034), (878, y)), key=lambda p: hypot(p[0] - x, p[1] - y))
    if 875 < x <= 1188 and 640 <= y <= 1045:
        return (1204, y)
    if 715 <= x <= 953 and 985 <= y <= 1045:
        return (x, 1062)
    if 1680 <= x <= 2559 and 120 <= y < 780:
        return (1650, y)
    return point


class MonitorInfo(ctypes.Structure):
    _fields_ = [
        ("size", wintypes.DWORD),
        ("monitor", wintypes.RECT),
        ("work", wintypes.RECT),
        ("flags", wintypes.DWORD),
    ]


class WindowsGame:
    speed = 1.0

    def __init__(self, *, speed=1.0, resolution="2560x1440"):
        self.speed = speed
        self.resolution = resolution
        self.area = None
        self.api = ctypes.WinDLL("user32", use_last_error=True)
        u = self.api
        if hasattr(u, "SetThreadDpiAwarenessContext"):
            require(
                u.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4)), "Не задан DPI игрового окна"
            )
        else:
            u.SetProcessDPIAware()
        u.GetForegroundWindow.restype = wintypes.HWND
        u.SetForegroundWindow.argtypes = [wintypes.HWND]
        u.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        u.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        u.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
        u.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
        u.MonitorFromWindow.restype = wintypes.HANDLE
        u.GetMonitorInfoW.argtypes = [wintypes.HANDLE, ctypes.POINTER(MonitorInfo)]
        u.GetAsyncKeyState.restype = ctypes.c_short
        for key in (0x77, 0x1B):
            u.GetAsyncKeyState(key)
        self.window = None
        self.ctrl_held = False
        self.wait_for_game()

    def wait_for_game(self):
        if self.window and self.api.GetForegroundWindow() != self.window:
            # A confirmed dialog can leave the console in front of the client.
            # Request focus only on return from our dialogs, never during gameplay.
            self.stop_check()
            self.api.SetForegroundWindow(self.window)
        print("Переключитесь в Path of Exile 2 в течение 15 секунд. F8 — стоп.", flush=True)
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            self.stop_check()
            h = self.api.GetForegroundWindow()
            title = ctypes.create_unicode_buffer(256)
            self.api.GetWindowTextW(h, title, 256)
            if title.value == "Path of Exile 2" and (not self.window or self.window == h):
                self.window = h
                if self.resolution is None:  # Native screenshot, no mouse or keyboard actions.
                    self.check()
                    return
                # Let the user finish releasing the dialog button before a new move.
                for _ in range(20):
                    pos = self.cursor()
                    self.pause(0.45)
                    if self.cursor() == pos and not any(
                        self.api.GetAsyncKeyState(k) & 0x8000 for k in (1, 2)
                    ):
                        return
                raise SafetyError("Мышь не освободилась после диалога")
            time.sleep(0.05)
        raise SafetyError("Игра не в фокусе")

    def stop_check(self):
        flag = os.environ.get("HEARTWELL_STOP_FILE")
        if flag and os.path.isfile(flag):
            raise SafetyError("Стоп из панели управления")
        if any(self.api.GetAsyncKeyState(key) & 0x8001 for key in (0x77, 0x1B)):
            raise SafetyError("Остановлено игроком")

    def client_area(self):
        u = self.api
        rect, origin = wintypes.RECT(), wintypes.POINT()
        require(
            u.GetClientRect(self.window, ctypes.byref(rect))
            and u.ClientToScreen(self.window, ctypes.byref(origin)),
            "Не удалось определить границы клиента",
        )
        area = ClientArea(origin.x, origin.y, rect.right, rect.bottom)
        info = MonitorInfo()
        info.size = ctypes.sizeof(info)
        require(
            u.GetMonitorInfoW(u.MonitorFromWindow(self.window, 0), ctypes.byref(info))
            and info.monitor.left <= area.left < area.left + area.width <= info.monitor.right
            and info.monitor.top <= area.top < area.top + area.height <= info.monitor.bottom,
            "Игровой клиент должен быть полностью виден на одном мониторе",
        )
        return area

    def check(self):
        self.stop_check()
        u = self.api
        require(u.GetForegroundWindow() == self.window, "Игра потеряла фокус")
        area = self.client_area()
        actual = f"{area.width}x{area.height}"
        require(
            self.resolution is None or actual == self.resolution,
            f"Выбрано {self.resolution}, фактический размер клиента {actual}",
        )
        require(self.area in (None, area), "Игровое окно переместилось или изменило размер")
        self.area = area
        if self.resolution is None:
            return
        require(
            not any(
                u.GetAsyncKeyState(k) & 0x8000
                for k in (16, 17, 18, 91, 92)
                if k != 17 or not self.ctrl_held
            ),
            "Отпустите клавиши-модификаторы",
        )

    def pause(self, seconds):
        end = time.monotonic() + seconds
        while True:
            self.check()
            left = end - time.monotonic()
            if left <= 0:
                return
            time.sleep(min(0.025, left))

    def native_frame(self):
        self.check()
        a = self.area
        image = capture_region({"left": a.left, "top": a.top, "width": a.width, "height": a.height})
        self.check()
        return image

    def frame(self):
        image = self.native_frame()
        return self.area.normalize(image)

    def cursor(self):
        pos = wintypes.POINT()
        require(self.api.GetCursorPos(ctypes.byref(pos)), "Не удалось прочитать положение курсора")
        return pos.x, pos.y

    def clear_hover(self):
        self.check()
        point = self.area.reference_point(self.cursor())
        target = hover_exit(point)
        if point != target:
            self.move(target)
            self.pause(0.18 / self.speed)

    def move(self, p):
        self.check()
        p = self.area.screen_point(p)
        last = self.cursor()
        self.area.reference_point(last)
        started = time.monotonic()
        for offset, point in cursor_path(last, p, area=self.area):
            self.pause(started + offset / self.speed - time.monotonic())
            require(self.cursor() == last, "Курсор был перемещён во время движения")
            require(self.api.SetCursorPos(*point), "Не удалось переместить курсор")
            last = point
        self.pause(0.08 / self.speed)
        require(self.cursor() == p, "Курсор был перемещён")

    def quick_click(self, p):
        self.move(p)
        self.check()
        scan = self.api.MapVirtualKeyW(17, 0)
        self.ctrl_held = True
        try:
            self.api.keybd_event(17, scan, 0, 0)
            self.pause(0.045)
            require(
                self.api.GetAsyncKeyState(17) & 0x8000
                and self.cursor() == self.area.screen_point(p),
                "Ctrl или положение курсора не подтверждены",
            )
            self.press_mouse(False)
        finally:
            self.api.keybd_event(17, scan, 2, 0)
            self.ctrl_held = False
        self.pause(max(0.1, 0.24 / self.speed))

    def click(self, p, right=False):
        self.move(p)
        require(self.cursor() == self.area.screen_point(p), "Курсор был перемещён")
        self.press_mouse(right)
        self.pause(max(0.1, 0.24 / self.speed))

    def press_mouse(self, right):
        down, up = (8, 16) if right else (2, 4)
        self.check()
        self.api.mouse_event(down, 0, 0, 0, 0)
        try:
            self.pause(0.055)
        finally:
            self.api.mouse_event(up, 0, 0, 0, 0)

    def walk(self, keys, duration):
        pressed = []
        try:
            for k in keys:
                self.check()
                vk = ord(k)
                scan = self.api.MapVirtualKeyW(vk, 0)
                self.api.keybd_event(vk, scan, 0, 0)
                pressed.append((vk, scan))
            self.pause(duration)
        finally:
            for vk, scan in reversed(pressed):
                self.api.keybd_event(vk, scan, 2, 0)
        self.pause(0.18)

    def approve(self, message):
        self.check()
        logger.info("Запрос подтверждения. %s", message)
        print(message, flush=True)
        # Yes/No, default No. The user must review each action separately.
        result = self.api.MessageBoxW(
            None, message + "\n\nРазрешить это действие?", "Колодец душ", 0x50000 | 0x100 | 0x24
        )
        require(result == 6, "Игрок отменил действие")
        self.wait_for_game()
