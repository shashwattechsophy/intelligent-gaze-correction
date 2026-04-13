# Architecture

## Goal

Real-time gaze correction on Windows using NVIDIA Broadcast as the primary correction layer, with our own logic deciding when to trust it and when to fall back.

Design rule:
- under-correction is acceptable
- over-correction or visible artifacts are not

## Current Design

```
Raw source (webcam or looping test video)
    |
    v
CaptureThread
    |
    +--> optional GazeNudger
    |        |
    |        v
    +--> raw_vcam "Unity Video Capture"
             |
             v
      NVIDIA Broadcast
             |
             v
      Broadcast output camera
             |
             v
Main thread
    +--> FaceDetector on raw frame
    +--> DecisionEngine -> alpha
    +--> full-frame blend
    +--> FrameSmoother
    +--> output "Unity Video Capture #2"
```

## Runtime Modes

### Wink-only mode

`one_eye_closed_only_mode = true`

Behavior:
- nudger disabled
- Broadcast remains primary in normal conditions
- raw fallback is emphasized for `ONE_EYE_CLOSED`

### Full pipeline mode

`one_eye_closed_only_mode = false`

Behavior:
- nudger may run before Broadcast
- full comparison layout can include the nudged stage
- still uses the same decision-engine blend/fallback logic

## Decision Engine Summary

States:
- `NORMAL`
- `BLINK`
- `ASYMMETRIC`
- `ONE_EYE_CLOSED`
- `FAST_MOVE`
- `NO_FACE`

Important current wink-entry tuning:
- require the opposite eye to remain clearly open
- require stronger asymmetry than the earlier loose version
- block wink-entry under strong motion in wink-only mode

Important current thresholds:
- `ear_blink_threshold = 0.21`
- `ear_closed_threshold = 0.16`
- `ear_closed_exit = 0.20`
- `one_eye_open_min = 0.20`
- `one_eye_closed_min_asym = 0.09`
- `ear_asym_threshold = 0.10`
- `ear_asym_max = 0.18`
- `movement_threshold = 15.0`

## Nudger

`gaze_nudger.py` performs a conservative pre-Broadcast eye warp using recent MediaPipe landmarks.

Per-eye warp is skipped when:
- eye is too closed
- gaze magnitude is too small
- the computed shift is under `0.5 px`
- landmarks are stale or missing

Telemetry now reports:
- whether nudger was engaged
- whether left/right eye warps actually applied
- left/right `dx`, `dy`, and total pixel shift

If neither eye warp applies, the raw frame is passed through unchanged.

## Comparison Viewer

`comparison_viewer.py` is the main visual debugger.

Layouts:
- `RAW | BROADCAST | OUTPUT`
- `RAW | NUDGED | BROADCAST | OUTPUT`

The nudged layout is used when:
- `nudge_enabled = true`
- `one_eye_closed_only_mode = false`

Current overlays:
- output panel: state / alpha / EAR / asymmetry
- comparison cursor: `cmp frame`, `cmp time`
- nudged panel: engaged/applied flags and per-eye nudger deltas

## Profiling

`gaze_profiler.py` records per-frame diagnostics for:
- raw / Broadcast gaze metrics
- head-pose proxy deltas
- eye geometry / EAR / asymmetry
- jitter metrics
- comparison frame/time references
- nudger telemetry

Use the CSV as the source of truth for whether the nudger is inactive, thresholded out, or actually warping.

## Restart Semantics

There is an important distinction between:
- live in-memory GUI config
- saved `gaze_config.json`

For reliable restart behavior:
1. change settings in the GUI
2. click `Save Config`
3. restart `main.py`

This is especially important when switching between wink-only and full-pipeline nudger tests.

## File Map

- `config.py`: runtime settings
- `capture.py`: source capture + pre-Broadcast send path
- `detection.py`: MediaPipe face/eye measurements
- `decision_engine.py`: state machine and alpha logic
- `gaze_nudger.py`: pre-Broadcast eye warp
- `comparison_viewer.py`: side-by-side inspection and recording
- `gaze_profiler.py`: CSV diagnostics
- `gui.py`: runtime controls
- `main.py`: pipeline entry point
