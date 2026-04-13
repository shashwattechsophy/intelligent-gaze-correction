"""Capture thread — reads both cameras independently of the processing loop.

When loop_raw=True (video file mode), the raw source is seeked back to frame 0
on EOF so it repeats indefinitely. A simple FPS throttle prevents the file from
playing faster than the target frame rate, keeping the test realistic.
"""

import threading
import queue
import time
import cv2
import numpy as np
import pyvirtualcam

from gaze_nudger import GazeNudger, SharedFaceState


class CaptureThread:
    def __init__(
        self,
        raw_cap: cv2.VideoCapture,
        bc_cap: cv2.VideoCapture,
        raw_vcam: pyvirtualcam.Camera,
        frame_w: int,
        frame_h: int,
        maxsize: int = 2,
        loop_raw: bool = False,
        target_fps: float = 30.0,
        nudger: GazeNudger | None = None,
        face_state: SharedFaceState | None = None,
    ):
        self._raw_cap   = raw_cap
        self._bc_cap    = bc_cap
        self._raw_vcam  = raw_vcam
        self._w         = frame_w
        self._h         = frame_h
        self._loop_raw  = loop_raw
        self._frame_dur = 1.0 / max(target_fps, 1.0)   # seconds per frame
        self._nudger    = nudger
        self._face_state = face_state
        self._stop      = threading.Event()
        self.queue: queue.Queue = queue.Queue(maxsize=maxsize)
        self._thread    = threading.Thread(
            target=self._run, daemon=True, name='CaptureThread'
        )

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        # Unblock the thread if it is sleeping in queue.put
        try:
            self.queue.get_nowait()
        except queue.Empty:
            pass
        if self._thread.is_alive():
            self._thread.join(timeout=1.0)

    def _run(self) -> None:
        last_frame_t = time.monotonic()

        while not self._stop.is_set():
            # --- FPS throttle for video-file mode ---
            if self._loop_raw:
                now     = time.monotonic()
                elapsed = now - last_frame_t
                if elapsed < self._frame_dur:
                    time.sleep(self._frame_dur - elapsed)
                last_frame_t = time.monotonic()

            # --- Grab both cameras back-to-back ---
            if not self._raw_cap.grab():
                if self._loop_raw:
                    # EOF — seek to frame 0 and retry
                    self._raw_cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                continue

            self._bc_cap.grab()

            ret_raw, raw_frame = self._raw_cap.retrieve()
            ret_bc,  bc_frame  = self._bc_cap.retrieve()

            if not ret_raw or raw_frame is None:
                if self._loop_raw:
                    self._raw_cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                continue

            # Normalise to declared virtual cam dimensions
            if raw_frame.shape[1] != self._w or raw_frame.shape[0] != self._h:
                raw_frame = cv2.resize(raw_frame, (self._w, self._h))

            # Forward raw frame to "Unity Video Capture" for Broadcast
            broadcast_in = raw_frame
            nudged_frame: np.ndarray | None = None
            nudged_meta = {
                'engaged': 0,
                'applied_left': 0,
                'applied_right': 0,
                'delta_left_x': 0.0,
                'delta_left_y': 0.0,
                'delta_left_px': 0.0,
                'delta_right_x': 0.0,
                'delta_right_y': 0.0,
                'delta_right_px': 0.0,
            }
            if (
                self._nudger is not None
                and self._face_state is not None
                and not self._nudger.config.one_eye_closed_only_mode
            ):
                face_data = self._face_state.get_latest()
                if face_data is not None:
                    broadcast_in, nudged_meta = self._nudger.apply(raw_frame, face_data)
                    if broadcast_in is not raw_frame:
                        nudged_frame = broadcast_in
            if self._stop.is_set():
                break
            try:
                self._raw_vcam.send(broadcast_in)
            except AttributeError:
                break

            bc_out: np.ndarray | None = None
            if ret_bc and bc_frame is not None:
                if bc_frame.shape[:2] != (self._h, self._w):
                    bc_frame = cv2.resize(bc_frame, (self._w, self._h))
                bc_out = bc_frame

            # Drop oldest pair if the processing loop hasn't kept up
            if self.queue.full():
                try:
                    self.queue.get_nowait()
                except queue.Empty:
                    pass
            try:
                self.queue.put_nowait((raw_frame, bc_out, nudged_frame, nudged_meta))
            except queue.Full:
                pass
