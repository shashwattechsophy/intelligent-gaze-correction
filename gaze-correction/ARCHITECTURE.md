# Architecture

## Goal

Real-time gaze correction for live interviews on Windows. The output must look natural — not like a fixed stare or an artificial snap. **Under-correction is acceptable; over-correction or visible artifacts are not.**

---

## Current design (Phase 3 — Broadcast-primary with data-derived guards)

```
Physical webcam (index 0)
    │
    ▼
CaptureThread ──► raw_vcam "Unity Video Capture"
    │                       │
    │               NVIDIA Broadcast reads it,
    │               applies gaze correction
    │                       │
    │◄──────────────────────┘
    │  bc_cap (index 3) ← Broadcast output
    │
    ▼
Main thread
    ├─ MediaPipe FaceMesh (every frame, downscaled to 480p)
    │     detects: EAR, iris position, gaze offset, nose position
    │
    ├─ DecisionEngine → blend alpha (EMA-smoothed)
    │     NORMAL        → alpha → 1.0  (use Broadcast)
    │     BLINK         → alpha → 1.0  (Broadcast handles symmetric blinks)
    │     ASYMMETRIC    → alpha → 1.0–0.0  (partial suppression, data-derived)
    │     ONE_EYE_CLOSED → alpha → 0.0  (use raw — hysteresis applied)
    │     FAST_MOVE     → alpha → 0.0  (patience=2 frames before triggering)
    │     NO_FACE       → alpha → 0.0  (patience=5 frames)
    │
    ├─ Full-frame crossfade:
    │     blended = Broadcast * alpha + raw * (1 - alpha)
    │
    ├─ FrameSmoother (EMA on pixel values, frame_smooth_factor=0.85)
    │
    └─ output "Unity Video Capture #2" → OBS/Teams reads this
```

---

## Why Broadcast-primary (not blend-primary)

An earlier design blended only the eye region from Broadcast into the raw frame. It had two problems:

1. **Dilution** — at safe alpha values (~0.3), the correction was weaker than Broadcast alone.
2. **Temporal misalignment** — Broadcast has ~30–60 ms delay, so the eye hull extracted from the current raw frame landed on the wrong position in the Broadcast frame, causing ghosting.

Broadcast's output is already visually good. Our role is:
- **Pass it through** when the face is stable.
- **Smooth the transitions** so snap-in/snap-out is not visible.
- **Gate it off** when detection is unreliable or Broadcast is known to fail.

---

## What profiling revealed (gaze_profile.csv, April 2026)

Two profiling runs were done on a 15-minute recording covering forward, left/right/up/down gaze and head movement.

| Finding | Value |
|---|---|
| Broadcast iris correction (horizontal) | 47–59% reduction in gaze offset |
| Broadcast iris correction (vertical) | ~3% — essentially none |
| Head pose: raw/bc yaw correlation | 0.9969 — Broadcast does NOT change head pose |
| Broadcast mechanism | Iris-within-eye repositioning, not face warping |
| Asymmetric failure rate | 15.3% of NORMAL frames have ear_asymmetry > 0.10 |
| Broadcast effectiveness in failure zone | ~9% (vs 47–59% elsewhere) |

**Key insight:** Broadcast works by synthesizing a new iris position inside the eye socket. It only affects the horizontal gaze axis meaningfully. When one eyelid droops (gaze opposite to head-turn direction), Broadcast's synthesis is unreliable — it either under-corrects or produces visible artifacts.

---

## Crossfade smoothing

Two EMA stages operate on the output:

| Stage | Parameter | Default | Effect |
|---|---|---|---|
| `transition_speed` (DecisionEngine) | 0.12 | Smooths alpha 0↔1 — controls fade in/out speed |
| `frame_smooth_factor` (FrameSmoother) | 0.85 | EMA on raw pixel values — softens micro-jitter |

---

## State machine (DecisionEngine)

| State | Trigger | Alpha target | Notes |
|---|---|---|---|
| NORMAL | Face detected, both eyes open, symmetric, head still | 1.0 | Full Broadcast |
| BLINK | Both EAR < `ear_blink_threshold` (0.21) | 1.0 | Broadcast handles symmetric blinks cleanly |
| ASYMMETRIC | `ear_asymmetry > ear_asym_threshold` AND `gaze_mag > ear_asym_gaze_min` | 1.0 → 0.0 ramp | Partial suppression; ramps fully off at `ear_asym_max` |
| ONE_EYE_CLOSED | One EAR below threshold (hysteresis: enter at 0.16, exit at 0.20) | 0.0 | Prevents wink/squint overcorrection |
| FAST_MOVE | Nose displacement > `movement_threshold` for ≥ `fast_move_patience` frames | 0.0 | Patience prevents single-frame jitter false triggers |
| NO_FACE | No detection for `no_face_patience` frames | 0.0 | Patience prevents transient drops |

### ASYMMETRIC guard details (data-derived)

When the head turns but gaze stays forward (or opposite direction), one eyelid droops due to the orbital geometry. This causes:
- `ear_left ≈ 0.28`, `ear_right ≈ 0.42` (or vice versa) — high asymmetry
- Broadcast correction drops to ~9% effectiveness
- Visible artifact: Broadcast synthesizes an iris in a half-drooped eye

Guard formula: `suppress = clip((ear_asym - 0.10) / (0.18 - 0.10), 0, 1)`
→ `alpha = 1.0 - suppress` (EMA-smoothed)

At the typical failure value of asym=0.159: `suppress = 0.74`, so alpha ≈ 0.26 (mostly raw).

### ONE_EYE_CLOSED hysteresis

Without hysteresis, EAR values bouncing at the threshold cause rapid NORMAL↔ONE_EYE_CLOSED oscillation.

- Enter ONE_EYE_CLOSED when one EAR drops below `ear_closed_threshold` (0.16)
- Exit ONE_EYE_CLOSED only when that EAR rises above `ear_closed_exit` (0.20)

### FAST_MOVE patience

MediaPipe nose landmarks jitter 1–2px per frame even on a still face. Without patience, any frame with a noise spike > 15px triggers FAST_MOVE for 1 frame — 100% false-positive rate in profiling.

`fast_move_patience = 2`: require 2 consecutive frames above threshold before entering FAST_MOVE.

---

## Key config parameters

```python
# Blend smoothing
transition_speed:    0.12    # Alpha EMA factor (0↔1 transition speed)
frame_smooth_factor: 0.85    # Output frame EMA

# EAR thresholds
ear_blink_threshold:  0.21   # Both eyes → BLINK
ear_closed_threshold: 0.16   # One eye → ONE_EYE_CLOSED entry
ear_closed_exit:      0.20   # ONE_EYE_CLOSED exit (hysteresis)

# Asymmetry guard
ear_asym_threshold: 0.10     # Start of failure zone
ear_asym_max:       0.18     # Full suppression (tightened from 0.25)
ear_asym_gaze_min:  0.08     # Guard off near zero gaze

# Movement guard
movement_threshold:  15.0    # Nose px displacement threshold
fast_move_patience:  2       # Consecutive frames before FAST_MOVE fires
no_face_patience:    5       # Frames before NO_FACE fires
```

---

## Known limits

| Limit | Notes |
|---|---|
| Vertical gaze | Broadcast doesn't correct it (3%). Nothing our pipeline can do here without a separate warping model. |
| Broadcast correction ceiling | At extreme gaze angles Broadcast reaches its limit. We suppress it (ASYMMETRIC) rather than try to push further. |
| Eyelid geometry at extreme angles | Looking far bottom-left causes lid drooping and iris shape changes. Requires a learned eye-redirection model to fix structurally. |
| Temporal misalignment | Broadcast output lags raw ~30–60 ms. Currently accepted; a predictive queue would fix if confirmed to matter. |

---

## File map

| File | Role |
|---|---|
| `config.py` | GazeConfig dataclass — all tunable parameters |
| `detection.py` | FaceDetector (MediaPipe FaceMesh), EAR, iris/gaze landmarks |
| `decision_engine.py` | State machine → blend alpha (EMA-smoothed), all guards |
| `temporal_smoother.py` | EMA on output frames |
| `output.py` | OutputManager wrapping "Unity Video Capture #2" |
| `capture.py` | CaptureThread — both cameras independent of main loop |
| `gaze_profiler.py` | Diagnostic CSV recorder (47 columns) for gaze offset measurement |
| `comparison_viewer.py` | Three-panel OpenCV window: RAW | BROADCAST | OUTPUT |
| `gui.py` | dearpygui overlay — live stats + sliders + profiling toggle |
| `main.py` | Pipeline entry point — crossfade + smoother + GUI loop |
| `discover_cameras.py` | One-time utility to identify OpenCV camera indices |
