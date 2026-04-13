# ARCHITECTURE.md
# Real-Time Gaze Correction System

*Updated April 2026*

## 1. Goal

Real-time gaze correction for Windows interview/video-call use.

Design rule:
- under-correction is acceptable
- over-correction or visible artifacts are not

The system treats NVIDIA Broadcast as the main correction engine and uses our own state machine to decide when to trust it, when to suppress it, and when to fall back toward raw.

## 2. Pipeline

```
Physical webcam / looping test video
    |
    v
CaptureThread
    |
    +--> optional pre-Broadcast nudger
    |        |
    |        v
    +--> "Unity Video Capture"  -->  NVIDIA Broadcast
                                      |
                                      v
                           Broadcast virtual camera output
                                      |
                                      v
Main thread
    |
    +--> MediaPipe FaceMesh on raw frame
    +--> DecisionEngine -> output alpha
    +--> full-frame blend: Broadcast * alpha + raw * (1 - alpha)
    +--> FrameSmoother
    +--> "Unity Video Capture #2"
```

OBS / Teams / Meet should read `Unity Video Capture #2`.

## 3. Two Operating Modes

### 3.1 Wink-only mode

When `one_eye_closed_only_mode = true`:
- the pre-Broadcast nudger is disabled
- Broadcast stays primary for normal frames
- the main special behavior is faster fallback to raw during `ONE_EYE_CLOSED`

This is the conservative mode used when we only want to protect against wink / one-eye-collapse artifacts.

### 3.2 Full pipeline mode

When `one_eye_closed_only_mode = false`:
- the pre-Broadcast nudger is allowed to run
- the full decision engine still controls blend alpha
- comparison can show all stages: `RAW | NUDGED | BROADCAST | OUTPUT`

This is the mode used to evaluate whether pre-Broadcast eye warping helps Broadcast.

## 4. Decision Engine

The decision engine outputs an alpha target that is EMA-smoothed before blending.

States:
- `NORMAL`: trust Broadcast
- `BLINK`: symmetric blink, keep Broadcast
- `ASYMMETRIC`: partial suppression when eyelid geometry becomes unreliable
- `ONE_EYE_CLOSED`: raw fallback for wink / one-eye collapse
- `FAST_MOVE`: raw fallback during rapid head motion
- `NO_FACE`: raw fallback when tracking is lost

Important current thresholds:
- `ear_blink_threshold = 0.21`
- `ear_closed_threshold = 0.16`
- `ear_closed_exit = 0.20`
- `one_eye_open_min = 0.20`
- `one_eye_closed_min_asym = 0.09`
- `ear_asym_threshold = 0.10`
- `ear_asym_max = 0.18`
- `ear_asym_gaze_min = 0.08`
- `movement_threshold = 15.0`
- `fast_move_patience = 2`
- `no_face_patience = 5`

Recent tuning tightened the wink-entry path so short borderline asymmetry does not trigger raw fallback as easily.

## 5. Nudger

The nudger is a pre-Broadcast eye warp applied to the frame sent into `Unity Video Capture`.

It works per eye using MediaPipe landmarks and thin-plate-spline warping. It is intentionally conservative.

Current safeguards:
- skip if nudger disabled
- skip if no recent face landmarks
- skip if wink-only mode is enabled
- skip per eye if `EAR < nudge_min_ear`
- skip per eye if gaze magnitude is below `nudge_min_gaze`
- skip per eye if computed delta is below `0.5 px`
- clamp per-eye delta to `nudge_max_px`

Current config:
- `nudge_scale_x = 0.18`
- `nudge_scale_y = 0.42`
- `nudge_eyelid_follow = 0.60`
- `nudge_max_px = 14.0`
- `nudge_min_gaze = 0.03`
- `nudge_min_ear = 0.13`
- `nudge_max_age_sec = 0.20`

Important implementation detail:
- if neither eye warp actually applies, the nudger now returns the original raw frame instead of a copied-but-identical frame

## 6. Comparison Viewer

The comparison viewer is the main inspection tool.

Panel layouts:
- wink-only / nudger inactive: `RAW | BROADCAST | OUTPUT`
- full pipeline with nudger active: `RAW | NUDGED | BROADCAST | OUTPUT`

The panel count can switch live if config changes during a run, but a clean restart is still the easiest way to get a stable recording from frame 0.

Current overlays:
- output panel: `state`, `alpha`, `EAR L/R`, `asym`
- recording cursor: `cmp frame`, `cmp time`
- nudged panel: whether nudger was engaged, whether left/right eye warps actually applied, and per-eye `dx`, `dy`, `px`

Comparison recordings are written to AVI first when needed and finalized to MP4 on clean shutdown.

## 7. Profiling

`gaze_profiler.py` writes per-frame CSV diagnostics.

The profiler records:
- pipeline / comparison timing references
- decision state and output alpha
- raw and Broadcast gaze metrics
- head-pose proxy deltas
- EAR / asymmetry / eye geometry
- jitter metrics
- nudger telemetry:
  - `nudge_engaged`
  - `nudge_applied_left`
  - `nudge_applied_right`
  - per-eye `delta_x`, `delta_y`, `delta_px`

This lets us distinguish:
- nudger not active
- nudger active but thresholded out
- nudger active with tiny deltas
- nudger actually warping the eye region

## 8. Restart / Save Behavior

There are two different config lifetimes:
- in-memory GUI state
- persisted `gaze_config.json`

Important current behavior:
- toggling values in the GUI updates the live in-memory config
- `Save Config` writes those values to `gaze_config.json`
- the source apply/restart path does not guarantee a full pipeline restart or persisted config update by itself

For repeatable test runs after a restart:
1. change settings in the GUI
2. click `Save Config`
3. restart `python gaze-correction\main.py`

This matters especially for `one_eye_closed_only_mode`, because that setting changes whether the nudger path is allowed at startup.

## 9. Project Structure

Top-level:
- `gaze_config.json`: persisted runtime config
- `short_run_review.md`: evidence log for borderline wink-trigger review

Core code:
- `gaze-correction/main.py`: pipeline entry point
- `gaze-correction/capture.py`: raw / Broadcast capture thread and pre-Broadcast send path
- `gaze-correction/detection.py`: MediaPipe face / eye measurements
- `gaze-correction/decision_engine.py`: blend-state machine
- `gaze-correction/gaze_nudger.py`: pre-Broadcast eye warp
- `gaze-correction/comparison_viewer.py`: side-by-side visual inspection and recording
- `gaze-correction/gaze_profiler.py`: CSV diagnostics
- `gaze-correction/gui.py`: runtime controls
- `gaze-correction/output.py`: final virtual camera output
- `gaze-correction/config.py`: tunable parameters

## 10. Current Limitations

- Vertical gaze correction is still weak because Broadcast itself is weak there.
- Extreme eyelid deformation at off-axis angles is still a structural failure case.
- The nudger may be active but visually subtle; telemetry is now the source of truth.
- GUI apply/save/restart semantics are still more manual than ideal.

## 11. Recommended Debug Workflow

For wink-path tuning:
1. run with `one_eye_closed_only_mode = true`
2. record comparison + CSV
3. inspect short suspicious runs using `comparison_frame` / `comparison_time_sec`

For nudger-path tuning:
1. set `one_eye_closed_only_mode = false`
2. `Save Config`
3. restart the app
4. verify 4-panel comparison
5. inspect `nudge_applied_*` and `nudge_delta_*` in the CSV
