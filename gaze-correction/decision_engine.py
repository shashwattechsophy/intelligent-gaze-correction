"""Broadcast suppression decision engine.

Architecture (Phase 3 + asymmetry guard):
  Output is a blend alpha: 1.0 = full Broadcast, 0.0 = full raw.
  All transitions are EMA-smoothed (transition_speed) — no hard snaps.

  State → target alpha:

    NORMAL         1.0   stable face, both eyes open, head still
    BLINK          1.0   both eyes closing together — Broadcast handles it cleanly
    ASYMMETRIC     0–1   partial suppression based on lid asymmetry severity
    ONE_EYE_CLOSED 0.0   wink / squint — Broadcast may overcorrect asymmetrically
    FAST_MOVE      0.0   fast head turn — Broadcast correction lags, may sweep
    NO_FACE        0.0   nothing to correct; fall back immediately

  ASYMMETRIC guard (data-derived from profiling):
    Fires when ear_asymmetry > ear_asym_threshold AND gaze_mag > ear_asym_gaze_min.
    Target alpha ramps from 1.0 → 0.0 as asymmetry increases from threshold → asym_max.

    Why: at ~15% of NORMAL frames, gaze opposite to head-turn causes one lid to
    droop (ear_left ≈ 0.28, ear_right ≈ 0.42). Broadcast's iris correction fails
    there (only 9% effective vs 47–59% elsewhere). Fading toward raw in those
    frames prevents showing a failed synthesis.

    Threshold values come from gaze_profile.csv analysis:
      ear_asym_threshold = 0.10  (edge of failure zone)
      ear_asym_max       = 0.18  (full suppression — tightened so asym=0.159 → ~74% suppress)
      ear_asym_gaze_min  = 0.08  (guard off at near-zero gaze to avoid false positives)
"""

from enum import Enum, auto
import numpy as np


class GazeState(Enum):
    NO_FACE        = auto()
    BLINK          = auto()
    ONE_EYE_CLOSED = auto()
    FAST_MOVE      = auto()
    ASYMMETRIC     = auto()
    NORMAL         = auto()


class DecisionEngine:
    def __init__(self, config):
        self.config        = config
        self.state         = GazeState.NO_FACE
        self.alpha_smooth: float = 0.0
        self._no_face_count: int = 0
        self._prev_nose: np.ndarray | None = None
        self._one_eye_closed: bool = False   # hysteresis flag
        self._one_eye_enter_count: int = 0
        self._one_eye_release_count: int = 0
        self._fast_move_count: int = 0       # patience counter for movement jitter

    def update(self, face_data: dict | None) -> float:
        """Return smoothed blend alpha: 1.0 = Broadcast, 0.0 = raw."""
        cfg = self.config

        if cfg.one_eye_closed_only_mode:
            return self._update_one_eye_closed_only(face_data)

        if face_data is None:
            self._no_face_count += 1
            self._one_eye_enter_count = 0
            self._one_eye_release_count = 0
            if self._no_face_count >= cfg.no_face_patience:
                self.state = GazeState.NO_FACE
                return self._smooth(0.0)
            return self._smooth(self.alpha_smooth)

        self._no_face_count = 0
        ear_l = face_data['ear_left']
        ear_r = face_data['ear_right']
        nose  = face_data['nose']

        if not self._ears_valid(ear_l, ear_r):
            return self._smooth(self.alpha_smooth)

        movement = 0.0
        if self._prev_nose is not None:
            movement = float(np.linalg.norm(nose - self._prev_nose))
        self._prev_nose = nose.copy()

        # --- Priority-ordered state checks ---

        if ear_l < cfg.ear_blink_threshold and ear_r < cfg.ear_blink_threshold:
            self._one_eye_closed = False
            self._one_eye_enter_count = 0
            self._one_eye_release_count = 0
            self._fast_move_count = 0
            self.state = GazeState.BLINK
            return self._smooth(1.0)

        # ONE_EYE_CLOSED with hysteresis — enter at ear_closed_threshold, exit at ear_closed_exit
        if self._update_one_eye_closed_flag(ear_l, ear_r, allow_enter=movement <= cfg.movement_threshold):
            self._fast_move_count = 0
            self.state = GazeState.ONE_EYE_CLOSED
            return self._smooth(0.0)

        # FAST_MOVE with patience — require N consecutive frames to avoid landmark jitter
        if movement > cfg.movement_threshold:
            self._fast_move_count += 1
        else:
            self._fast_move_count = 0

        if self._fast_move_count >= cfg.fast_move_patience:
            self.state = GazeState.FAST_MOVE
            return self._smooth(0.0)

        # --- Asymmetry guard ---
        ear_asym = abs(ear_l - ear_r)
        gaze_avg = (face_data['gaze_right'] + face_data['gaze_left']) / 2.0
        gaze_mag = float(np.linalg.norm(gaze_avg))

        if gaze_mag > cfg.ear_asym_gaze_min and ear_asym > cfg.ear_asym_threshold:
            self.state = GazeState.ASYMMETRIC
            span = cfg.ear_asym_max - cfg.ear_asym_threshold + 1e-6
            suppress = float(np.clip((ear_asym - cfg.ear_asym_threshold) / span, 0.0, 1.0))
            return self._smooth(1.0 - suppress)

        self.state = GazeState.NORMAL
        return self._smooth(1.0)

    def _update_one_eye_closed_only(self, face_data: dict | None) -> float:
        """Raw only for one-eye-closed; otherwise keep full Broadcast."""
        cfg = self.config

        self._no_face_count = 0
        self._fast_move_count = 0
        self._prev_nose = face_data['nose'].copy() if face_data is not None else None

        if face_data is None:
            self._one_eye_closed = False
            self._one_eye_enter_count = 0
            self._one_eye_release_count = 0
            self.state = GazeState.NORMAL
            return self._smooth(1.0)

        ear_l = face_data['ear_left']
        ear_r = face_data['ear_right']
        nose = face_data['nose']

        movement = 0.0
        if self._prev_nose is not None:
            movement = float(np.linalg.norm(nose - self._prev_nose))
        self._prev_nose = nose.copy()

        if not self._ears_valid(ear_l, ear_r):
            target = 0.0 if self._one_eye_closed else 1.0
            return self._smooth(target)

        if self._update_one_eye_closed_flag(ear_l, ear_r, allow_enter=movement <= cfg.movement_threshold):
            self.state = GazeState.ONE_EYE_CLOSED
            return self._smooth(0.0)

        self.state = GazeState.NORMAL
        return self._smooth(1.0)

    def _ears_valid(self, ear_l: float, ear_r: float) -> bool:
        cfg = self.config
        return (
            cfg.ear_valid_min <= ear_l <= cfg.ear_valid_max
            and cfg.ear_valid_min <= ear_r <= cfg.ear_valid_max
        )

    def _one_eye_closed_signal(self, ear_l: float, ear_r: float) -> bool:
        cfg = self.config
        closed_thr = cfg.ear_closed_exit if self._one_eye_closed else cfg.ear_closed_threshold
        asym_thr = (
            cfg.one_eye_closed_min_asym * 0.75
            if self._one_eye_closed
            else cfg.one_eye_closed_min_asym
        )
        ear_asym = abs(ear_l - ear_r)

        left_closed = ear_l < closed_thr and ear_r >= cfg.one_eye_open_min
        right_closed = ear_r < closed_thr and ear_l >= cfg.one_eye_open_min
        return (left_closed or right_closed) and ear_asym >= asym_thr

    def _update_one_eye_closed_flag(self, ear_l: float, ear_r: float, allow_enter: bool = True) -> bool:
        cfg = self.config
        signal = self._one_eye_closed_signal(ear_l, ear_r)
        if not allow_enter and not self._one_eye_closed:
            signal = False

        if signal:
            self._one_eye_enter_count += 1
            self._one_eye_release_count = 0
        else:
            self._one_eye_release_count += 1
            self._one_eye_enter_count = 0

        if self._one_eye_closed:
            if self._one_eye_release_count >= cfg.one_eye_closed_release_patience:
                self._one_eye_closed = False
        elif self._one_eye_enter_count >= cfg.one_eye_closed_patience:
            self._one_eye_closed = True

        return self._one_eye_closed

    def _smooth(self, target: float) -> float:
        speed = (
            self.config.one_eye_closed_transition_speed
            if self.config.one_eye_closed_only_mode
            else self.config.transition_speed
        )
        self.alpha_smooth += speed * (target - self.alpha_smooth)
        return float(np.clip(self.alpha_smooth, 0.0, 1.0))
