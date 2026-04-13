"""Side-by-side comparison viewer: RAW | [NUDGED |] BROADCAST | OUTPUT.

Purpose:
  Visual inspection of the pipeline at every stage simultaneously.
  Shows exactly where artifacts originate, whether they come from
  Broadcast, from our crossfade, or from the temporal smoother.

Controls (when window is open):
  R - toggle recording to comparison_output path
  Q or close window - stop viewer (pipeline keeps running)

Output:
  Optional recording of the comparison view with overlaid metrics.
  When the requested output is `.mp4`, frames are written to a temporary
  AVI first and finalized to MP4 on clean shutdown to avoid a corrupt
  half-written `comparison.mp4`.
"""

import os
from pathlib import Path
import shutil
import subprocess

import cv2
import numpy as np


_COLOR_RAW = (180, 180, 180)
_COLOR_NUDGED = (255, 210, 90)
_COLOR_BROADCAST = (100, 180, 255)
_COLOR_OUTPUT = (80, 200, 80)
_FONT = cv2.FONT_HERSHEY_SIMPLEX
_WINDOW_NAME = 'RAW | BROADCAST | OUTPUT'
_WINDOW_NAME_NUDGED = 'RAW | NUDGED | BROADCAST | OUTPUT'


class ComparisonViewer:
    def __init__(self, config):
        self._cfg = config
        self._writer = None
        self._recording = config.record_comparison
        self._closed = False
        self._recorded_frames = 0
        self._last_recorded_frame = -1
        self._last_recorded_time_sec = 0.0
        self._final_output = Path(config.comparison_output).resolve()
        self._recording_output = self._final_output
        self._transcode_to_mp4 = self._final_output.suffix.lower() == '.mp4'

        scale = config.comparison_height / config.camera_height
        self._w = int(config.camera_width * scale)
        self._h = int(config.camera_height * scale)
        self._has_nudged_panel = False

        if config.show_comparison:
            cv2.startWindowThread()
            window_name = self._window_name(3)
            cv2.namedWindow(window_name, cv2.WINDOW_NORMAL)
            cv2.resizeWindow(window_name, self._w * 3, self._h)
            cv2.moveWindow(window_name, 60, 60)
            print(f'[comparison] Window opened -> "{window_name}"')

        if self._recording:
            self._start_writer(3)
            if self._writer is not None:
                print(f'[comparison] Auto-recording -> {self._final_output}')

    def show(
        self,
        raw_frame,
        bc_frame,
        output_frame,
        state: str,
        alpha: float,
        ear_l: float,
        ear_r: float,
        nudged_frame=None,
        nudged_meta=None,
    ) -> bool:
        if self._closed:
            return False

        cfg = self._cfg

        panels = []
        wants_nudged_panel = bool(cfg.nudge_enabled and not cfg.one_eye_closed_only_mode)
        panel_specs = [(raw_frame, 'RAW', _COLOR_RAW)]
        if wants_nudged_panel:
            panel_specs.append(((nudged_frame if nudged_frame is not None else raw_frame), 'NUDGED', _COLOR_NUDGED))
        panel_specs.extend(
            [
                (bc_frame, 'BROADCAST', _COLOR_BROADCAST),
                (output_frame, 'OUTPUT', _COLOR_OUTPUT),
            ]
        )

        for frame, label, color in panel_specs:
            panel = cv2.resize(frame, (self._w, self._h))
            cv2.rectangle(panel, (0, 0), (self._w - 1, self._h - 1), color, 3)
            cv2.putText(panel, label, (10, 28), _FONT, 0.8, color, 2, cv2.LINE_AA)
            panels.append(panel)

        if wants_nudged_panel:
            meta = nudged_meta or {}
            nudged_panel = panels[1]
            engaged = int(meta.get('engaged', 0))
            applied_l = int(meta.get('applied_left', 0))
            applied_r = int(meta.get('applied_right', 0))
            _text(
                nudged_panel,
                f'nudge engaged  {engaged}',
                (10, 58),
                _COLOR_NUDGED,
            )
            _text(
                nudged_panel,
                f'L {applied_l}  dx {meta.get("delta_left_x", 0.0):+.1f}  dy {meta.get("delta_left_y", 0.0):+.1f}  px {meta.get("delta_left_px", 0.0):.1f}',
                (10, 80),
                _COLOR_NUDGED,
            )
            _text(
                nudged_panel,
                f'R {applied_r}  dx {meta.get("delta_right_x", 0.0):+.1f}  dy {meta.get("delta_right_y", 0.0):+.1f}  px {meta.get("delta_right_px", 0.0):.1f}',
                (10, 102),
                _COLOR_NUDGED,
            )

        asym = abs(ear_l - ear_r)
        output_panel = panels[-1]
        _text(output_panel, f'state  {state}', (10, 58), _COLOR_OUTPUT)
        _text(output_panel, f'alpha  {alpha:.3f}', (10, 80), _COLOR_OUTPUT)
        _text(output_panel, f'EAR  L {ear_l:.3f}  R {ear_r:.3f}', (10, 102), _COLOR_OUTPUT)
        _text(output_panel, f'asym   {asym:.3f}', (10, 124), _asym_color(asym, cfg))

        combined = np.hstack(panels)
        panel_count = 4 if wants_nudged_panel else 3
        self._sync_layout(panel_count)

        if self._recording:
            if self._writer is None:
                self._start_writer(panel_count)
            if self._writer is not None:
                self._last_recorded_frame = self._recorded_frames
                self._last_recorded_time_sec = self._recorded_frames / float(self._cfg.camera_fps)
                _text(combined, f'cmp frame {self._last_recorded_frame:06d}', (combined.shape[1] - 260, 28), (235, 235, 235))
                _text(combined, f'cmp time  {self._last_recorded_time_sec:08.3f}s', (combined.shape[1] - 260, 52), (235, 235, 235))
                self._writer.write(combined)
                self._recorded_frames += 1

        if cfg.show_comparison:
            cv2.imshow(self._window_name(panel_count), combined)
            key = cv2.waitKey(1) & 0xFF
            if key == ord('q') or cv2.getWindowProperty(self._window_name(panel_count), cv2.WND_PROP_VISIBLE) < 1:
                self._closed = True
                self._stop_writer()
                cv2.destroyWindow(self._window_name(panel_count))
                return False
            if key == ord('r'):
                self._toggle_recording(panel_count)

        return True

    def _toggle_recording(self, panel_count: int) -> None:
        if self._recording:
            self._recording = False
            self._stop_writer()
        else:
            self._recording = True
            self._start_writer(panel_count)
            if self._writer is not None:
                print(f'[comparison] Recording started -> {self._final_output}')

    def _start_writer(self, panel_count: int) -> None:
        if self._writer is not None:
            return

        self._recording_output = self._final_output
        fourcc = cv2.VideoWriter_fourcc(*'mp4v')
        if self._transcode_to_mp4:
            self._recording_output = self._final_output.with_suffix('.recording.avi')
            fourcc = cv2.VideoWriter_fourcc(*'MJPG')

        self._writer = cv2.VideoWriter(
            str(self._recording_output),
            fourcc,
            float(self._cfg.camera_fps),
            (self._w * panel_count, self._h),
        )
        if not self._writer.isOpened():
            self._writer = None
            print(f'[comparison] ERROR: Could not open writer for {self._recording_output}')

    def _stop_writer(self) -> None:
        if self._writer is not None:
            self._writer.release()
            self._writer = None
            self._finalize_recording()

    def _finalize_recording(self) -> None:
        if not self._transcode_to_mp4:
            print(f'[comparison] Saved -> {self._recording_output}')
            return

        # shutil.which may miss ffmpeg if its directory isn't in Python's PATH;
        # also check common Windows install locations as a fallback.
        _FALLBACKS = [r'C:\ytdl\ffmpeg.exe', r'C:\ffmpeg\bin\ffmpeg.exe',
                      r'C:\Program Files\ffmpeg\bin\ffmpeg.exe']
        ffmpeg = shutil.which('ffmpeg') or shutil.which('ffmpeg.exe')
        if ffmpeg is None:
            for fb in _FALLBACKS:
                if Path(fb).exists():
                    ffmpeg = fb
                    break
        if ffmpeg is None:
            print('[comparison] WARNING: ffmpeg not found; keeping AVI fallback.')
            print(f'[comparison] Saved -> {self._recording_output}')
            return

        cmd = [
            ffmpeg,
            '-y',
            '-hide_banner',
            '-loglevel',
            'error',
            '-i',
            str(self._recording_output),
            '-c:v',
            'libx264',
            '-pix_fmt',
            'yuv420p',
            '-movflags',
            '+faststart',
            str(self._final_output),
        ]
        try:
            subprocess.run(cmd, check=True)
            try:
                self._recording_output.unlink()
            except OSError:
                pass
            print(f'[comparison] Saved -> {self._final_output}')
        except Exception as exc:
            print(f'[comparison] WARNING: MP4 finalize failed: {exc}')
            print(f'[comparison] AVI fallback saved -> {self._recording_output}')

    def close(self) -> None:
        self._stop_writer()
        if self._cfg.show_comparison and not self._closed:
            cv2.destroyWindow(self._window_name(4 if self._has_nudged_panel else 3))

    def recording_cursor(self) -> tuple[int, float]:
        return self._last_recorded_frame, self._last_recorded_time_sec

    def _window_name(self, panel_count: int) -> str:
        return _WINDOW_NAME_NUDGED if panel_count == 4 else _WINDOW_NAME

    def _sync_layout(self, panel_count: int) -> None:
        wants_nudged = panel_count == 4
        if wants_nudged == self._has_nudged_panel:
            return

        if self._cfg.show_comparison:
            current_name = self._window_name(4 if self._has_nudged_panel else 3)
            try:
                cv2.destroyWindow(current_name)
            except cv2.error:
                pass

            new_name = self._window_name(panel_count)
            cv2.namedWindow(new_name, cv2.WINDOW_NORMAL)
            cv2.resizeWindow(new_name, self._w * panel_count, self._h)
            cv2.moveWindow(new_name, 60, 60)

        if self._recording and self._writer is not None:
            self._writer.release()
            self._writer = None
            self._start_writer(panel_count)

        self._has_nudged_panel = wants_nudged


def _text(img, text, pos, color):
    cv2.putText(img, text, pos, _FONT, 0.55, (0, 0, 0), 3, cv2.LINE_AA)
    cv2.putText(img, text, pos, _FONT, 0.55, color, 1, cv2.LINE_AA)


def _asym_color(asym: float, cfg) -> tuple[int, int, int]:
    t = min(asym / (cfg.ear_asym_max + 1e-6), 1.0)
    if t < 0.5:
        r, g = int(255 * t * 2), 200
    else:
        r, g = 200, int(200 * (1.0 - t) * 2)
    return (0, g, r)
