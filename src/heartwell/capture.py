from __future__ import annotations

import numpy as np
from mss import mss


def capture_region(region: dict[str, int]) -> np.ndarray:
    with mss() as grabber:
        frame = np.asarray(grabber.grab(region))
    return frame[:, :, :3]


def capture_monitor(monitor_index: int = 1) -> np.ndarray:
    """Capture one complete monitor as BGR pixels for OpenCV."""
    with mss() as grabber:
        if monitor_index < 1 or monitor_index >= len(grabber.monitors):
            raise ValueError(f"Monitor {monitor_index} is not available")
        frame = np.asarray(grabber.grab(grabber.monitors[monitor_index]))
    return frame[:, :, :3]
