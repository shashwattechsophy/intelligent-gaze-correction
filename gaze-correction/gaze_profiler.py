"""Gaze profiler — measures Broadcast correction effectiveness per frame.

PURPOSE
-------
Before designing any correction layer, we must answer:
  "Are Broadcast's failures mild (linear shortfall we can nudge) or structural
   (eyelid/iris shape changes that require a learned model)?"

WHAT BROADCAST ACTUALLY CORRECTS
---------------------------------
Broadcast corrects gaze by subtly warping the entire face/head to make it appear
rotated toward camera. It does NOT move the iris within the eye socket.

Consequence: our iris-within-eye gaze metric (gaze_right/gaze_left) is
INVARIANT to this warp — both iris and eye corners move together, so the ratio
stays the same. The real correction signal is in HEAD POSE CHANGE:
  head_pose_delta = bc_head_yaw - raw_head_yaw

This profiler records head pose from BOTH raw and Broadcast frames, so we can
measure that delta directly.

GAZE OFFSET CONVENTION
-----------------------
  gaze = (iris_center - eye_center) / eye_width  (relative iris position)
  head_yaw_proxy = (nose_x - face_midpoint_x) / face_width
    ~ 0 = frontal, negative = left yaw, positive = right yaw

HEAD POSE DELTA (key metric for Broadcast effectiveness)
---------------------------------------------------------
  head_yaw_delta   = bc_head_yaw   - raw_head_yaw
  head_pitch_delta = bc_head_pitch - raw_head_pitch
  If Broadcast is correcting rightward gaze, head_yaw_delta should be negative
  (apparent face turns left toward camera).

  head_correction_mag = sqrt(yaw_delta^2 + pitch_delta^2)
  This is the overall magnitude of correction Broadcast applies.

STRUCTURAL INDICATORS (lid geometry changes at extreme angles)
--------------------------------------------------------------
  eye_height drops when the eyelid droops.
  eye_width drops on head yaw (foreshortening of far eye).
  ear_asymmetry = |ear_l - ear_r| flags uneven lid drooping.

USAGE
-----
  Set profile_gaze=True in config or tick the GUI checkbox.
  Run a deliberate session: forward gaze, moderate angles, extreme angles,
  blinks, head turns, and the specific failure angles you've observed.
  CSV is flushed every 30 frames.

ANALYSIS AFTER SESSION
-----------------------
  import pandas as pd
  df = pd.read_csv('gaze_profile.csv')
  normal = df[df['state'] == 'NORMAL']

  # Primary: does Broadcast apply more head-pose correction at larger gaze offsets?
  print(normal.groupby(pd.cut(normal['raw_gaze_mag'], bins=6))['head_correction_mag'].mean())

  # Is the correction in the right direction?
  print(normal['head_correction_alignment'].describe())

  # Structural: does lid geometry change at extreme gaze?
  print(normal.groupby(pd.cut(normal['raw_gaze_mag'], bins=6))[['eye_height_r','ear_asymmetry']].mean())
"""

import csv
import os
import time

import numpy as np

from detection import FaceDetector


class GazeProfiler:
    """Records per-frame gaze and head-pose correction data from both feeds to CSV."""

    _HEADER = [
        # --- Timing ---
        'pipeline_frame',
        'comparison_frame',
        'comparison_time_sec',
        'timestamp',
        'state',
        'output_alpha',
        'raw_face_detected',
        'bc_face_detected',
        'nudge_engaged',
        'nudge_applied_left',
        'nudge_applied_right',
        'nudge_delta_left_x',
        'nudge_delta_left_y',
        'nudge_delta_left_px',
        'nudge_delta_right_x',
        'nudge_delta_right_y',
        'nudge_delta_right_px',

        # --- Raw gaze (iris-within-eye, per eye + average + magnitude) ---
        'raw_gaze_r_x', 'raw_gaze_r_y',
        'raw_gaze_l_x', 'raw_gaze_l_y',
        'raw_gaze_avg_x', 'raw_gaze_avg_y',
        'raw_gaze_mag',

        # --- Broadcast gaze (same metric, for comparison) ---
        'bc_gaze_r_x', 'bc_gaze_r_y',
        'bc_gaze_l_x', 'bc_gaze_l_y',
        'bc_gaze_avg_x', 'bc_gaze_avg_y',
        'bc_gaze_mag',

        # --- Iris-within-eye correction (per eye + average) ---
        'iris_delta_r_x', 'iris_delta_r_y',
        'iris_delta_l_x', 'iris_delta_l_y',
        'iris_delta_avg_x', 'iris_delta_avg_y',
        'iris_correction_ratio',      # 1 – bc_mag / raw_mag
        'iris_correction_alignment',  # cos(delta vs –raw_gaze); 1 = toward center
        'iris_correction_snap',       # |delta_now – delta_prev|

        # --- Head pose (raw frame) ---
        'raw_head_yaw',    # (nose_x - face_midpoint_x) / face_width; ~0 = frontal
        'raw_head_pitch',  # (nose_y - face_midpoint_y) / face_width

        # --- Head pose (Broadcast frame) — the real correction signal ---
        'bc_head_yaw',
        'bc_head_pitch',

        # --- Head pose correction delta (bc - raw) ---
        'head_yaw_delta',         # bc_head_yaw - raw_head_yaw
        'head_pitch_delta',       # bc_head_pitch - raw_head_pitch
        'head_correction_mag',    # sqrt(yaw_delta^2 + pitch_delta^2)
        'head_correction_alignment',  # cos(head_delta vs –raw_head); 1 = correcting toward 0

        # --- Eye geometry — structural indicators ---
        'ear_left', 'ear_right',
        'ear_asymmetry',
        'eye_height_r', 'eye_height_l',  # vertical opening in pixels (lid droop)
        'eye_width_r',  'eye_width_l',   # horizontal span in pixels (foreshortening)

        # --- Scale ---
        'ipd_px',          # inter-pupillary distance (constant per person; changes on extreme yaw)
        'face_width_px',   # outer-corner to outer-corner

        # --- Tracking reliability ---
        'gaze_jitter',     # frame-to-frame raw_gaze_avg change
        'pose_jitter',     # frame-to-frame raw_head_yaw change
    ]

    def __init__(self, config):
        self._config   = config
        self._detector = FaceDetector(config)   # dedicated instance for Broadcast frames
        self._output_path = os.path.abspath(config.profile_output)
        if os.path.exists(self._output_path):
            os.remove(self._output_path)
        self._file     = open(self._output_path, 'w', newline='', encoding='utf-8')
        self._writer   = csv.writer(self._file)
        self._writer.writerow(self._HEADER)
        self._file.flush()
        self._frame          = 0
        self._prev_iris_delta = np.zeros(2)
        self._prev_raw_gaze  = np.zeros(2)
        self._prev_raw_yaw   = 0.0
        print(f'[profiler] Recording gaze data → {config.profile_output}')
        print(f'[profiler] {len(self._HEADER)} columns per frame')

    def record(
        self,
        bc_frame,               # Broadcast output frame (BGR)
        raw_face: dict | None,  # already-detected face data from raw frame
        state_name: str,
        alpha: float,
        pipeline_frame: int,
        comparison_frame: int | None = None,
        comparison_time_sec: float | None = None,
        nudged_meta: dict | None = None,
    ) -> None:
        """Record one frame. Call once per processed frame when profiling is active."""
        self._frame += 1
        ts = time.monotonic()

        # --- Run MediaPipe on Broadcast frame ---
        bc_face          = self._detector.detect(bc_frame)
        bc_face_detected = 1 if bc_face is not None else 0
        raw_face_detected = 1 if raw_face is not None else 0
        nudged_meta = nudged_meta or {}

        # --- Raw metrics ---
        if raw_face is not None:
            raw_gaze_r   = raw_face['gaze_right']
            raw_gaze_l   = raw_face['gaze_left']
            ear_l        = raw_face['ear_left']
            ear_r        = raw_face['ear_right']
            eye_height_r = raw_face['eye_height_r']
            eye_height_l = raw_face['eye_height_l']
            eye_width_r  = raw_face['eye_width_r']
            eye_width_l  = raw_face['eye_width_l']
            raw_yaw      = raw_face['head_yaw_proxy']
            raw_pitch    = raw_face['head_pitch_proxy']
            ipd_px       = raw_face['ipd_px']
            face_width   = raw_face['face_width_px']
        else:
            raw_gaze_r = raw_gaze_l = np.zeros(2)
            ear_l = ear_r = eye_height_r = eye_height_l = 0.0
            eye_width_r = eye_width_l = ipd_px = face_width = 0.0
            raw_yaw = raw_pitch = 0.0

        raw_avg      = (raw_gaze_r + raw_gaze_l) / 2.0
        raw_gaze_mag = float(np.linalg.norm(raw_avg))

        # --- Broadcast metrics ---
        if bc_face is not None:
            bc_gaze_r = bc_face['gaze_right']
            bc_gaze_l = bc_face['gaze_left']
            bc_yaw    = bc_face['head_yaw_proxy']
            bc_pitch  = bc_face['head_pitch_proxy']
        else:
            bc_gaze_r = bc_gaze_l = np.zeros(2)
            bc_yaw = raw_yaw    # no correction measured
            bc_pitch = raw_pitch

        bc_avg      = (bc_gaze_r + bc_gaze_l) / 2.0
        bc_gaze_mag = float(np.linalg.norm(bc_avg))

        # --- Iris-within-eye correction ---
        iris_delta_r   = bc_gaze_r - raw_gaze_r
        iris_delta_l   = bc_gaze_l - raw_gaze_l
        iris_delta_avg = bc_avg - raw_avg

        if raw_gaze_mag > 0.01:
            iris_correction_ratio = float(1.0 - bc_gaze_mag / raw_gaze_mag)
        else:
            iris_correction_ratio = 1.0

        neg_raw      = -raw_avg
        neg_raw_mag  = float(np.linalg.norm(neg_raw))
        idelta_mag   = float(np.linalg.norm(iris_delta_avg))
        if neg_raw_mag > 1e-4 and idelta_mag > 1e-4:
            iris_correction_alignment = float(np.dot(neg_raw, iris_delta_avg) / (neg_raw_mag * idelta_mag))
        else:
            iris_correction_alignment = 1.0

        iris_correction_snap = float(np.linalg.norm(iris_delta_avg - self._prev_iris_delta))
        self._prev_iris_delta = iris_delta_avg.copy()

        # --- Head pose correction ---
        head_yaw_delta   = float(bc_yaw   - raw_yaw)
        head_pitch_delta = float(bc_pitch - raw_pitch)
        head_correction_mag = float(np.sqrt(head_yaw_delta**2 + head_pitch_delta**2))

        raw_head_vec = np.array([raw_yaw, raw_pitch])
        raw_head_mag = float(np.linalg.norm(raw_head_vec))
        head_delta_vec = np.array([head_yaw_delta, head_pitch_delta])
        head_delta_mag = float(np.linalg.norm(head_delta_vec))
        neg_raw_head   = -raw_head_vec
        if raw_head_mag > 1e-4 and head_delta_mag > 1e-4:
            head_correction_alignment = float(
                np.dot(neg_raw_head, head_delta_vec) / (raw_head_mag * head_delta_mag)
            )
        else:
            head_correction_alignment = 1.0

        # --- Reliability ---
        gaze_jitter = float(np.linalg.norm(raw_avg - self._prev_raw_gaze))
        pose_jitter = float(abs(raw_yaw - self._prev_raw_yaw))
        self._prev_raw_gaze = raw_avg.copy()
        self._prev_raw_yaw  = raw_yaw

        ear_asymmetry = abs(float(ear_l) - float(ear_r))

        # --- Write row ---
        self._writer.writerow([
            f'{pipeline_frame}',
            '' if comparison_frame is None else f'{comparison_frame}',
            '' if comparison_time_sec is None else f'{comparison_time_sec:.3f}',
            f'{ts:.4f}',
            state_name,
            f'{alpha:.4f}',
            f'{raw_face_detected}',
            f'{bc_face_detected}',
            f'{int(nudged_meta.get("engaged", 0))}',
            f'{int(nudged_meta.get("applied_left", 0))}',
            f'{int(nudged_meta.get("applied_right", 0))}',
            f'{float(nudged_meta.get("delta_left_x", 0.0)):.4f}',
            f'{float(nudged_meta.get("delta_left_y", 0.0)):.4f}',
            f'{float(nudged_meta.get("delta_left_px", 0.0)):.4f}',
            f'{float(nudged_meta.get("delta_right_x", 0.0)):.4f}',
            f'{float(nudged_meta.get("delta_right_y", 0.0)):.4f}',
            f'{float(nudged_meta.get("delta_right_px", 0.0)):.4f}',
            # raw gaze
            f'{raw_gaze_r[0]:.4f}', f'{raw_gaze_r[1]:.4f}',
            f'{raw_gaze_l[0]:.4f}', f'{raw_gaze_l[1]:.4f}',
            f'{raw_avg[0]:.4f}',    f'{raw_avg[1]:.4f}',
            f'{raw_gaze_mag:.4f}',
            # bc gaze
            f'{bc_gaze_r[0]:.4f}',  f'{bc_gaze_r[1]:.4f}',
            f'{bc_gaze_l[0]:.4f}',  f'{bc_gaze_l[1]:.4f}',
            f'{bc_avg[0]:.4f}',     f'{bc_avg[1]:.4f}',
            f'{bc_gaze_mag:.4f}',
            # iris correction
            f'{iris_delta_r[0]:.4f}',   f'{iris_delta_r[1]:.4f}',
            f'{iris_delta_l[0]:.4f}',   f'{iris_delta_l[1]:.4f}',
            f'{iris_delta_avg[0]:.4f}', f'{iris_delta_avg[1]:.4f}',
            f'{iris_correction_ratio:.4f}',
            f'{iris_correction_alignment:.4f}',
            f'{iris_correction_snap:.4f}',
            # head pose raw
            f'{raw_yaw:.4f}',
            f'{raw_pitch:.4f}',
            # head pose bc
            f'{bc_yaw:.4f}',
            f'{bc_pitch:.4f}',
            # head pose correction delta
            f'{head_yaw_delta:.4f}',
            f'{head_pitch_delta:.4f}',
            f'{head_correction_mag:.4f}',
            f'{head_correction_alignment:.4f}',
            # eye geometry
            f'{ear_l:.4f}',         f'{ear_r:.4f}',
            f'{ear_asymmetry:.4f}',
            f'{eye_height_r:.2f}',  f'{eye_height_l:.2f}',
            f'{eye_width_r:.2f}',   f'{eye_width_l:.2f}',
            # scale
            f'{ipd_px:.2f}',
            f'{face_width:.2f}',
            # reliability
            f'{gaze_jitter:.4f}',
            f'{pose_jitter:.4f}',
        ])

        if self._frame % 30 == 0:
            self._file.flush()

    def close(self) -> None:
        self._file.flush()
        self._file.close()
        print(f'[profiler] Saved {self._frame} frames → {self._config.profile_output}')
