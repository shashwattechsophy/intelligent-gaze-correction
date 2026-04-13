# Intelligent Gaze Correction

Real-time gaze correction for Windows using NVIDIA Broadcast as the primary correction layer and a local decision engine as the safety/fallback layer.

Design rule:
- under-correction is acceptable
- over-correction or visible artifacts are not

## Pipeline

```
Raw source
  -> CaptureThread
  -> optional GazeNudger
  -> "Unity Video Capture"
  -> NVIDIA Broadcast
  -> Broadcast output camera
  -> DecisionEngine + full-frame blend + FrameSmoother
  -> "Unity Video Capture #2"
```

## Prerequisites

### 1. UnityCapture

Install UnityCapture and confirm these devices exist:
- `Unity Video Capture`
- `Unity Video Capture #2`

### 2. NVIDIA Broadcast

In Broadcast:
1. open the Camera tab
2. set source to `Unity Video Capture`
3. enable Eye Contact
4. leave Broadcast running

### 3. Final consumer

OBS / Teams / Meet should read:
- `Unity Video Capture #2`

## Setup

```bat
cd "E:\My Projects\intelligent-gaze-correction"
.venv\Scripts\activate
pip install -r gaze-correction\requirements.txt
```

## Run

```bat
cd "E:\My Projects\intelligent-gaze-correction"
.venv\Scripts\activate
python gaze-correction\main.py
```

## Main Runtime Modes

### Wink-only mode

When `one_eye_closed_only_mode = true`:
- nudger is disabled
- comparison is 3-panel
- focus is protecting against wink / one-eye-collapse artifacts

### Full pipeline mode

When `one_eye_closed_only_mode = false`:
- nudger is allowed
- comparison can become 4-panel
- use this mode when evaluating pre-Broadcast warping

## Restart Workflow

For consistent restarts:
1. change settings in the GUI
2. click `Save Config`
3. restart `python gaze-correction\main.py`

Do not rely on source apply/restart alone if you want the next launch to preserve the mode you just tested.

## Comparison Viewer

Possible layouts:
- `RAW | BROADCAST | OUTPUT`
- `RAW | NUDGED | BROADCAST | OUTPUT`

The 4-panel layout is the correct one for nudger testing.

Current overlays:
- output: `state`, `alpha`, `EAR`, asymmetry
- nudged: nudger engaged/applied flags and per-eye deltas
- recording cursor: `cmp frame`, `cmp time`

Controls:
- `R`: toggle recording
- `Q`: close viewer

## Profiling

Enable profiling to write `gaze_profile.csv`.

The CSV includes:
- decision state and output alpha
- comparison frame/time references
- raw and Broadcast gaze metrics
- head-pose proxy deltas
- eye geometry / jitter metrics
- nudger telemetry:
  - `nudge_engaged`
  - `nudge_applied_left`
  - `nudge_applied_right`
  - per-eye `delta_x`, `delta_y`, `delta_px`

Use these columns to verify whether the nudger is:
- inactive
- thresholded out
- active but too weak
- or actually applying visible shifts

## Important Config

Key fields live in:
- [config.py](/E:/My%20Projects/intelligent-gaze-correction/gaze-correction/config.py)
- [gaze_config.json](/E:/My%20Projects/intelligent-gaze-correction/gaze_config.json)

Especially important:
- `one_eye_closed_only_mode`
- `nudge_enabled`
- `one_eye_open_min`
- `one_eye_closed_min_asym`
- `nudge_scale_x`
- `nudge_scale_y`
- `nudge_min_gaze`
- `nudge_min_ear`

## Known Limits

- Broadcast remains weak for vertical gaze correction.
- Extreme eyelid deformation / off-axis gaze still causes structural failure cases.
- Nudger may be active but intentionally subtle; telemetry is the source of truth.
