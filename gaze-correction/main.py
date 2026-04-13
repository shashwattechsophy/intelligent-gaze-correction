"""Broadcast-primary gaze correction pipeline (Phase 3).

Architecture:
  CaptureThread (daemon)
    |- raw source (webcam OR looping video file) -> raw_vcam.send() -> Broadcast
    |- bc_cap.grab/retrieve
    `- queue.put((raw, bc))

  Main thread
    |- queue.get() -> MediaPipe -> DecisionEngine -> full-frame crossfade -> FrameSmoother
    |- output.send()
    `- dearpygui GUI render loop (if show_gui=True)

Crossfade logic:
  NORMAL / BLINK -> alpha -> 1.0  (full Broadcast)
  ONE_EYE_CLOSED / FAST_MOVE / NO_FACE -> alpha -> 0.0  (fall back to raw)
  Transitions are EMA-smoothed (transition_speed) - no hard snaps.

The raw source can be swapped live (webcam <-> video file) via restart_source()
without touching the rest of the pipeline.
"""

import queue
import threading
import time
import json
from dataclasses import fields

import cv2
import pyvirtualcam

from capture import CaptureThread
from comparison_viewer import ComparisonViewer
from config import GazeConfig
from decision_engine import DecisionEngine
from detection import FaceDetector
from gaze_nudger import GazeNudger, SharedFaceState
from gui import GazeGUI
from output import OutputManager
from temporal_smoother import FrameSmoother


def _open_camera(index: int, width: int, height: int, fps: int, mjpg: bool = False) -> cv2.VideoCapture:
    cap = cv2.VideoCapture(index, cv2.CAP_DSHOW)
    if not cap.isOpened():
        raise RuntimeError(f'Cannot open camera index {index}')
    if mjpg:
        cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*'MJPG'))
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
    cap.set(cv2.CAP_PROP_FPS, fps)
    cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
    return cap


def _open_raw_source(cfg: GazeConfig) -> tuple[cv2.VideoCapture, bool]:
    """Return (capture, loop_raw).

    loop_raw=True when using a video file - CaptureThread will seek-to-0 on EOF.
    """
    if cfg.test_video_path:
        cap = cv2.VideoCapture(cfg.test_video_path)
        if not cap.isOpened():
            print(f'[main] WARNING: Cannot open video "{cfg.test_video_path}" - falling back to webcam.')
            cfg.test_video_path = ''
            return _open_raw_source(cfg)
        return cap, True
    return _open_camera(cfg.camera_index, cfg.camera_width, cfg.camera_height, cfg.camera_fps, mjpg=True), False


def _load_saved_config(cfg: GazeConfig, path: str = 'gaze_config.json') -> None:
    try:
        with open(path, encoding='utf-8') as handle:
            data = json.load(handle)
    except FileNotFoundError:
        return
    except Exception as exc:
        print(f'[main] WARNING: Failed to load {path}: {exc}')
        return

    for field in fields(cfg):
        if field.name not in data:
            continue
        current = getattr(cfg, field.name)
        try:
            setattr(cfg, field.name, type(current)(data[field.name]))
        except (TypeError, ValueError):
            pass
    print(f'[main] Loaded config from {path}')


def main() -> None:
    cfg = GazeConfig()
    _load_saved_config(cfg)

    raw_vcam = pyvirtualcam.Camera(
        width=cfg.camera_width,
        height=cfg.camera_height,
        fps=cfg.camera_fps,
        fmt=pyvirtualcam.PixelFormat.BGR,
        backend='unitycapture',
        device=cfg.raw_vcam_device,
    )

    bc_cap = _open_camera(cfg.broadcast_index, cfg.camera_width, cfg.camera_height, cfg.camera_fps)
    if not bc_cap.isOpened():
        print('[main] WARNING: Broadcast cam unavailable - will output raw feed only.')

    output = OutputManager(cfg.camera_width, cfg.camera_height, cfg.camera_fps, device=cfg.output_vcam_device)
    face_state = SharedFaceState(cfg.nudge_max_age_sec)
    nudger = GazeNudger(cfg) if cfg.nudge_enabled else None

    raw_cap, loop_raw = _open_raw_source(cfg)

    capturer = CaptureThread(
        raw_cap,
        bc_cap,
        raw_vcam,
        cfg.camera_width,
        cfg.camera_height,
        maxsize=cfg.frame_queue_maxsize,
        loop_raw=loop_raw,
        target_fps=float(cfg.camera_fps),
        nudger=nudger,
        face_state=face_state,
    )
    capturer.start()

    source_lock = threading.Lock()

    def restart_source(new_path: str) -> None:
        nonlocal capturer, raw_cap
        cfg.test_video_path = new_path
        with source_lock:
            old_capturer = capturer
            old_raw_cap = raw_cap
            new_raw_cap, new_loop = _open_raw_source(cfg)
            new_capturer = CaptureThread(
                new_raw_cap,
                bc_cap,
                raw_vcam,
                cfg.camera_width,
                cfg.camera_height,
                maxsize=cfg.frame_queue_maxsize,
                loop_raw=new_loop,
                target_fps=float(cfg.camera_fps),
                nudger=nudger,
                face_state=face_state,
            )
            capturer = new_capturer
            raw_cap = new_raw_cap
            new_capturer.start()
            old_capturer.stop()
            old_raw_cap.release()
        print(f'[main] Source switched -> {"video file" if new_path else "webcam"}')

    detector = FaceDetector(cfg)
    engine = DecisionEngine(cfg)
    smoother = FrameSmoother(cfg.frame_smooth_factor)

    profiler = None
    if cfg.profile_gaze:
        from gaze_profiler import GazeProfiler

        profiler = GazeProfiler(cfg)

    viewer: ComparisonViewer | None = None
    if cfg.show_comparison or cfg.record_comparison:
        viewer = ComparisonViewer(cfg)

    gui: GazeGUI | None = None
    if cfg.show_gui:
        gui = GazeGUI(cfg, on_source_change=restart_source)
        gui.setup()

    src = cfg.test_video_path or f'camera index {cfg.camera_index}'
    flags = '  '.join(
        filter(
            None,
            [
                '[NUDGER]' if cfg.nudge_enabled and not cfg.one_eye_closed_only_mode else '',
                '[PROFILING]' if cfg.profile_gaze else '',
                '[COMPARISON]' if viewer else '',
                '[RECORDING]' if cfg.record_comparison else '',
            ],
        )
    )
    print(
        f'[main] Pipeline ready - source={src}  gui={cfg.show_gui}  '
        f'{cfg.camera_width}x{cfg.camera_height}@{cfg.camera_fps}fps'
        + (f'  {flags}' if flags else '')
    )

    frame_count = 0
    total_frame_index = 0
    last_face: dict | None = None
    t0 = time.monotonic()
    fps_display = 0.0
    last_state = ''

    wait_time = 0.0
    detect_time = 0.0
    blend_time = 0.0
    output_time = 0.0
    profile_every = 30
    log_interval = 5.0

    def process_one() -> None:
        nonlocal frame_count, total_frame_index, last_face, fps_display, t0, last_state, viewer
        nonlocal wait_time, detect_time, blend_time, output_time

        with source_lock:
            current_q = capturer.queue

        start = time.monotonic()
        try:
            raw_frame, bc_frame, nudged_frame, nudged_meta = current_q.get(timeout=0.05)
        except queue.Empty:
            return
        wait_time += time.monotonic() - start

        if bc_frame is None:
            output.send(raw_frame)
            frame_count += 1
            total_frame_index += 1
            return

        start = time.monotonic()
        if frame_count % max(cfg.detection_stride, 1) == 0:
            last_face = detector.detect(raw_frame)
        face = last_face
        face_state.update(face)
        alpha = engine.update(face)
        detect_time += time.monotonic() - start

        smoother.factor = cfg.frame_smooth_factor

        start = time.monotonic()
        if alpha > 0.99:
            blended = bc_frame
        elif alpha < 0.01:
            blended = raw_frame
        else:
            blended = cv2.addWeighted(bc_frame, alpha, raw_frame, 1.0 - alpha, 0)
        blend_time += time.monotonic() - start

        start = time.monotonic()
        result = smoother.smooth(blended)
        output.send(result)
        output_time += time.monotonic() - start

        comparison_frame = None
        comparison_time_sec = None
        if viewer is not None:
            ear_l_v = face['ear_left'] if face else 0.0
            ear_r_v = face['ear_right'] if face else 0.0
            if not viewer.show(
                raw_frame,
                bc_frame,
                result,
                engine.state.name,
                alpha,
                ear_l_v,
                ear_r_v,
                nudged_frame=nudged_frame,
                nudged_meta=nudged_meta,
            ):
                viewer.close()
                viewer = None
            else:
                comparison_frame, comparison_time_sec = viewer.recording_cursor()

        if profiler is not None:
            profiler.record(
                bc_frame,
                face,
                engine.state.name,
                alpha,
                total_frame_index,
                comparison_frame=comparison_frame,
                comparison_time_sec=comparison_time_sec,
                nudged_meta=nudged_meta,
            )

        frame_count += 1
        total_frame_index += 1

        now = time.monotonic()
        cur_state = engine.state.name
        ear_l = face['ear_left'] if face else 0.0
        ear_r = face['ear_right'] if face else 0.0

        if cur_state != last_state:
            print(f'[main]  state -> {cur_state}  alpha={alpha:.3f}  EAR L={ear_l:.3f} R={ear_r:.3f}')
            last_state = cur_state

        if now - t0 >= log_interval:
            fps_display = frame_count / (now - t0)
            print(f'[main]  {fps_display:.1f} fps  state={cur_state}  alpha={alpha:.3f}')
            t0 = now
            frame_count = 0

        if frame_count > 0 and frame_count % profile_every == 0:
            n = profile_every
            print(
                f'[profile] per-frame avg over {n} frames: '
                f'queue={wait_time / n * 1000:.1f}ms  '
                f'mediapipe={detect_time / n * 1000:.1f}ms  '
                f'blend={blend_time / n * 1000:.1f}ms  '
                f'out={output_time / n * 1000:.1f}ms  '
                f'total={(wait_time + detect_time + blend_time + output_time) / n * 1000:.1f}ms'
            )
            wait_time = detect_time = blend_time = output_time = 0.0

        if gui:
            gui.update_stats(fps_display, cur_state, alpha, ear_l, ear_r)

    try:
        if gui:
            while gui.render_frame():
                process_one()
            gui.destroy()
            gui = None
            print('[main] GUI closed - running headless. Ctrl+C to stop.')
        while True:
            process_one()
    except KeyboardInterrupt:
        print('\n[main] Stopping.')
    finally:
        capturer.stop()
        raw_cap.release()
        bc_cap.release()
        raw_vcam.close()
        output.close()
        detector.close()
        if profiler is not None:
            profiler.close()
        if viewer is not None:
            viewer.close()
        if gui is not None:
            gui.destroy()
        print('[main] Cleanup done.')


if __name__ == '__main__':
    main()
