import cv2
import numpy as np


class RegionBlender:
    """Eye-region-only blending.

    Generates a soft mask covering both eye areas, then blends original
    and broadcast frames only within that mask.  Full-frame blending is
    intentionally avoided to prevent ghosting from Broadcast's spatial shift.
    """

    def __init__(self, config):
        self.config = config
        self._mask: np.ndarray | None = None  # cached, reused each frame

    def create_eye_mask(
        self,
        shape: tuple,
        left_eye: np.ndarray,
        right_eye: np.ndarray,
    ) -> np.ndarray:
        """Return a float32 mask (H, W) with soft eye regions in [0, 1]."""
        h, w = shape[:2]

        if self._mask is None or self._mask.shape != (h, w):
            self._mask = np.zeros((h, w), dtype=np.float32)
        else:
            self._mask[:] = 0.0

        for pts in (left_eye, right_eye):
            hull = cv2.convexHull(pts.astype(np.int32))
            # Expand hull outward from its centroid
            center = hull.mean(axis=0)
            expanded = ((hull - center) * self.config.hull_expansion + center).astype(np.int32)
            cv2.fillConvexPoly(self._mask, expanded, 1.0)

        # Feather edges so the blend region transitions smoothly
        cv2.GaussianBlur(
            self._mask,
            (self.config.mask_blur_size, self.config.mask_blur_size),
            0,
            dst=self._mask,
        )
        return self._mask

    def blend(
        self,
        original: np.ndarray,
        broadcast: np.ndarray,
        alpha: float,
        mask: np.ndarray,
    ) -> np.ndarray:
        """Blend eye region: output = original*(1-mask*alpha) + broadcast*(mask*alpha)."""
        eff = (mask * alpha)[:, :, np.newaxis]   # (H, W, 1) broadcast-ready
        result = (
            original.astype(np.float32) * (1.0 - eff)
            + broadcast.astype(np.float32) * eff
        )
        return result.astype(np.uint8)
