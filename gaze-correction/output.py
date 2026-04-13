import numpy as np
import pyvirtualcam


class OutputManager:
    """Wraps a pyvirtualcam virtual camera for final output.

    Never drops a frame — if the current frame is None, re-sends the last
    good frame.  The virtual camera is opened once and never closed/reopened
    during a session.
    """

    def __init__(self, width: int, height: int, fps: int, device: str = "Unity Video Capture #2"):
        self.vcam = pyvirtualcam.Camera(
            width=width,
            height=height,
            fps=fps,
            fmt=pyvirtualcam.PixelFormat.BGR,
            backend='unitycapture',
            device=device,
        )
        self._last_good: np.ndarray | None = None
        print(f'[OutputManager] Virtual cam opened: {self.vcam.device}')

    def send(self, frame: np.ndarray | None) -> None:
        if frame is not None:
            self._last_good = frame
            self.vcam.send(frame)
        elif self._last_good is not None:
            self.vcam.send(self._last_good)
        # If both are None (startup edge case), nothing is sent

    def close(self) -> None:
        self.vcam.close()
