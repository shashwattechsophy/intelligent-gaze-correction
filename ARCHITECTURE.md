# ARCHITECTURE.md
# Real-Time Gaze Correction System
## NVIDIA Broadcast Interception + Intelligent Blending Pipeline

*Version 3.0 — April 2026*

---

## 1. Executive Summary

Real-time gaze correction for live video interviews on Windows. The system intercepts NVIDIA Broadcast's gaze-corrected output and blends it with the original camera feed using a data-derived decision engine. The output must look natural — under-correction is acceptable; over-correction or artifacts are not.

### 1.1 Core insight from profiling

NVIDIA Broadcast corrects gaze by **repositioning the iris within the eye socket** — it does NOT change head pose or warp the face. It only corrects horizontal gaze (~47–59%) and barely touches vertical (~3%). Its correction fails (~9% effective) when eyelid geometry breaks down due to head-turn + opposite gaze direction.

Our pipeline's job is to:
1. **Pass Broadcast through** when the face is stable and correction is effective.
2. **Fade back to raw** when Broadcast would produce artifacts (blink guard, asymmetry guard, movement guard).
3. **Smooth all transitions** with EMA so there are no visible snaps.

---

## 2. System Architecture

### 2.1 Physical Setup

```
Windows PC
  Physical webcam (index 0)
      │
      ▼
  CaptureThread ──► "Unity Video Capture" (pyvirtualcam)
      │                       │
      │               NVIDIA Broadcast reads it,
      │               applies Eye Contact correction
      │                       │
      │◄──────────────────────┘
      │   bc_cap (index 3) ← Broadcast virtual output
      │
      ▼
  Main thread pipeline
      │
      ▼
  "Unity Video Capture #2" (pyvirtualcam)
      │
      ▼
  OBS Studio → interview application (Teams/Meet/Zoom)
```

### 2.2 Threading Model

**CaptureThread** (daemon): reads frames from both cameras independently, pushes `(raw_frame, bc_frame)` pairs into a bounded queue (maxsize=2). Drop-oldest policy when queue full.

**Main thread**: pulls frame pairs, runs MediaPipe, DecisionEngine, blend, output. All heavy computation here.

Queue maxsize=2 keeps latency low — if processing falls behind, oldest frame pairs are dropped, not buffered.

---

## 3. Decision Engine

### 3.1 States and Alpha Targets

| State | Trigger | Alpha | Rationale |
|---|---|---|---|
| NORMAL | Face detected, both eyes open and symmetric, head still | 1.0 | Full Broadcast — best quality |
| BLINK | Both EAR < 0.21 | 1.0 | Broadcast handles symmetric blinks cleanly |
| ASYMMETRIC | ear_asymmetry > 0.10 AND gaze_mag > 0.08 | 1.0 → 0.0 ramp | Broadcast fails in this zone; fade toward raw proportionally |
| ONE_EYE_CLOSED | One EAR below threshold (hysteresis) | 0.0 | Wink/squint — Broadcast may overcorrect asymmetrically |
| FAST_MOVE | Nose displacement > 15px for ≥ 2 frames | 0.0 | Broadcast correction lags fast movement |
| NO_FACE | No detection for ≥ 5 frames | 0.0 | Nothing to correct |

All alpha transitions are EMA-smoothed (`transition_speed=0.12`) — no hard cuts.

### 3.2 Guards with hysteresis/patience

**ONE_EYE_CLOSED hysteresis:** Enter when one EAR < `ear_closed_threshold` (0.16). Exit only when that EAR rises above `ear_closed_exit` (0.20). Without this, EAR bouncing at the threshold causes rapid NORMAL↔ONE_EYE_CLOSED oscillation.

**FAST_MOVE patience:** Require ≥ 2 consecutive frames above `movement_threshold` (15px nose displacement) before entering FAST_MOVE. Without patience, MediaPipe nose jitter causes 100% single-frame false positives.

### 3.3 ASYMMETRIC guard (data-derived)

From profiling: when head turns but gaze stays forward (or opposite), one eyelid droops due to orbital geometry. This causes:
- Large EAR asymmetry (e.g., L=0.28, R=0.42)
- Broadcast effectiveness drops from 47–59% to ~9%

Suppression formula: `suppress = clip((ear_asym − 0.10) / (0.18 − 0.10), 0, 1)`
Alpha = `1.0 − suppress` (then EMA-smoothed)

At asym=0.159 (typical): suppress=0.74, alpha≈0.26 — mostly raw, preventing the artifact.

### 3.4 Eye Aspect Ratio (EAR)

```
EAR = (|P2−P6| + |P3−P5|) / (2 × |P1−P4|)
```

MediaPipe landmark indices (FaceMesh with `refine_landmarks=True`):
- Left eye:  [362, 385, 387, 263, 373, 380]
- Right eye: [33, 160, 158, 133, 153, 144]
- Iris left:  473
- Iris right: 468

Typical EAR: open=0.25–0.40, closing=0.21–0.25, closed/blink<0.21

---

## 4. Blending

Full-frame crossfade — NOT eye-region masking.

```
output = Broadcast × alpha + raw × (1 − alpha)
```

Eye-region masking was tried (Phase 1–2) and discarded because:
- Temporal misalignment (~30–60ms Broadcast lag) caused the eye hull from the raw frame to land on the wrong position in the Broadcast frame → ghosting
- Even at alpha=0.3, subtle ghosting was visible

Full-frame crossfade has no alignment issues because both frames are full-resolution and correctly registered.

---

## 5. Temporal Smoothing

Two EMA stages:

1. **Alpha smoothing** (`transition_speed=0.12`): applied inside DecisionEngine on every target update. Prevents snap-in/snap-out of Broadcast.

2. **Frame smoothing** (`frame_smooth_factor=0.85`): EMA on raw pixel values of the output frame. Catches single-frame pops and noise spikes in the blend.

---

## 6. Profiling System

`gaze_profiler.py` records 47 columns per frame when `profile_gaze=True`:
- Raw and Broadcast gaze offsets (iris vs eye center, normalised by eye width)
- Iris correction ratio and alignment
- Head yaw/pitch from both feeds, plus delta
- EAR values, asymmetry, eye dimensions
- Gaze jitter and pose jitter

Used to identify failure zones and derive guard thresholds empirically.

---

## 7. Comparison Viewer

`comparison_viewer.py` shows a three-panel window: RAW | BROADCAST | OUTPUT.

- Records to `comparison.recording.avi` (MJPG), transcoded to `comparison.mp4` via ffmpeg on clean shutdown
- Metrics overlay on OUTPUT panel: state, alpha, EAR L/R, asymmetry (colour-coded)
- R key: toggle recording; Q key: close viewer

---

## 8. Configuration (all parameters in `config.py`)

```python
camera_index          = 0       # physical webcam
broadcast_index       = 3       # NVIDIA Broadcast output
camera_width          = 1280
camera_height         = 720
camera_fps            = 30

raw_vcam_device       = "Unity Video Capture"
output_vcam_device    = "Unity Video Capture #2"

transition_speed      = 0.12    # alpha EMA factor
frame_smooth_factor   = 0.85    # output frame EMA

ear_blink_threshold   = 0.21
ear_closed_threshold  = 0.16    # ONE_EYE_CLOSED entry
ear_closed_exit       = 0.20    # ONE_EYE_CLOSED exit (hysteresis)

ear_asym_threshold    = 0.10    # ASYMMETRIC guard start
ear_asym_max          = 0.18    # ASYMMETRIC full suppression
ear_asym_gaze_min     = 0.08    # guard off near zero gaze

movement_threshold    = 15.0    # nose px displacement
fast_move_patience    = 2       # consecutive frames before FAST_MOVE
no_face_patience      = 5

mediapipe_downscale   = 480     # run FaceMesh at this height
frame_queue_maxsize   = 2

show_comparison       = True
record_comparison     = True
profile_gaze          = False
test_video_path       = ""      # loop a video file as raw feed
```

---

## 9. Project Structure

```
gaze-correction/
├── main.py               # Entry point; pipeline loop
├── config.py             # GazeConfig dataclass
├── capture.py            # CaptureThread (both cameras)
├── detection.py          # FaceDetector (MediaPipe), EAR, iris/gaze
├── decision_engine.py    # State machine + blend alpha
├── temporal_smoother.py  # EMA on output frames
├── output.py             # OutputManager (pyvirtualcam)
├── gui.py                # dearpygui overlay
├── gaze_profiler.py      # Per-frame CSV measurement
├── comparison_viewer.py  # Three-panel RAW | BROADCAST | OUTPUT
├── discover_cameras.py   # One-time camera index utility
└── requirements.txt
```

---

## 10. Known Limitations

| Limitation | Notes |
|---|---|
| Vertical gaze | Broadcast ~3% correction. No fix without a separate warping model. |
| Extreme gaze angles | Broadcast hits its limit; ASYMMETRIC guard suppresses it but raw still shows off-camera gaze. |
| "Looking down" while squinting | Both eyes narrow → BLINK state → alpha=1.0 → Broadcast synthesizes iris upward inside narrow eyes. Looks slightly unnatural. Addressing this requires distinguishing true blinks from downward squints. |
| Temporal misalignment | Broadcast lags raw ~30–60ms. Currently accepted. A predictive decision queue would fix if confirmed to matter. |
| Glasses | MediaPipe EAR accuracy degrades with thick frames. |
