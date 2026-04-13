import numpy as np


class FrameSmoother:
    """Exponential moving average on output frames.

    Reduces single-frame pops at the cost of ~1 frame of trailing.
    blend_factor=0.85 means 85% current frame, 15% previous.
    """

    def __init__(self, blend_factor: float = 0.85):
        self.factor = blend_factor
        self._prev: np.ndarray | None = None

    def smooth(self, frame: np.ndarray) -> np.ndarray:
        if self._prev is None:
            self._prev = frame.astype(np.float32)
            return frame
        self._prev = self._prev * (1.0 - self.factor) + frame.astype(np.float32) * self.factor
        return self._prev.astype(np.uint8)
