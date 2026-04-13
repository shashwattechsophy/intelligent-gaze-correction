# Intelligent Gaze Correction

Real-time gaze correction for live interviews on Windows.  
NVIDIA Broadcast provides the corrected eye positions; this pipeline blends
them into the output using an intelligent state machine that suppresses
Broadcast when it would create artifacts.

**Design rule: under-correction is fine, over-correction is not.**

---

## How It Works

```
Physical Camera (index 0)
  │
  ▼
CaptureThread ──► "Unity Video Capture" (raw virtual cam)
  │                       │
  │               NVIDIA Broadcast reads it,
  │               applies iris repositioning
  │                       │
  │◄──────────────────────┘
  │   bc_cap (index 3) ← Broadcast output
  │
  ▼
Main thread
  ├─ MediaPipe FaceMesh → EAR, gaze offset, iris position
  ├─ DecisionEngine → blend alpha (EMA-smoothed)
  │     NORMAL / BLINK       → alpha 1.0  (full Broadcast)
  │     ASYMMETRIC           → alpha 0–1  (partial, data-derived)
  │     ONE_EYE_CLOSED       → alpha 0.0  (raw, hysteresis)
  │     FAST_MOVE / NO_FACE  → alpha 0.0  (raw)
  ├─ Full-frame crossfade: Broadcast * alpha + raw * (1 - alpha)
  └─ FrameSmoother (EMA) → "Unity Video Capture #2" → OBS
```

---

## Prerequisites

### 1. Install UnityCapture (two virtual camera devices)

1. Download from [UnityCapture GitHub releases](https://github.com/schellingb/UnityCapture/releases).
2. Run `Install.bat` as Administrator.
3. Confirm in Device Manager → Imaging Devices:
   - `Unity Video Capture`
   - `Unity Video Capture #2`

### 2. Configure NVIDIA Broadcast

1. Open Broadcast → Camera tab.
2. Set Camera source to **"Unity Video Capture"** (not your physical webcam).
3. Enable **Eye Contact**.
4. Leave Broadcast running.

### 3. Configure OBS (optional)

Add Video Capture Device → **"Unity Video Capture #2"** (final corrected output).

---

## Setup

```bat
cd "E:\My Projects\intelligent-gaze-correction"
.venv\Scripts\activate
pip install -r gaze-correction\requirements.txt
```

---

## Find Camera Indices

```bat
python gaze-correction\discover_cameras.py
```

Expected output:
```
Camera 0: 1280x720  ← physical webcam
Camera 3: 1280x720  ← Camera (NVIDIA Broadcast)
```

Update `config.py` if different:
```python
camera_index    = 0   # physical webcam
broadcast_index = 3   # Camera (NVIDIA Broadcast)
```

---

## Run the Pipeline

```bat
cd "E:\My Projects\intelligent-gaze-correction"
.venv\Scripts\activate
python gaze-correction\main.py
```

Press **Ctrl+C** to stop cleanly.

---

## Configuration (`gaze-correction/config.py`)

| Parameter | Default | Effect |
|-----------|---------|--------|
| `transition_speed` | `0.12` | Alpha EMA — how fast Broadcast fades in/out |
| `frame_smooth_factor` | `0.85` | Output frame EMA — softens per-frame jitter |
| `ear_blink_threshold` | `0.21` | Both eyes below → BLINK (full Broadcast) |
| `ear_closed_threshold` | `0.16` | One eye below → ONE_EYE_CLOSED entry |
| `ear_closed_exit` | `0.20` | ONE_EYE_CLOSED exit threshold (hysteresis) |
| `ear_asym_threshold` | `0.10` | Asymmetry guard start (data-derived failure zone) |
| `ear_asym_max` | `0.18` | Asymmetry guard full suppression point |
| `ear_asym_gaze_min` | `0.08` | Guard activates only above this gaze magnitude |
| `movement_threshold` | `15.0` | Nose displacement (px) for FAST_MOVE |
| `fast_move_patience` | `2` | Consecutive frames above threshold before FAST_MOVE fires |
| `show_comparison` | `True` | Open RAW \| BROADCAST \| OUTPUT side-by-side window |
| `record_comparison` | `True` | Save comparison to `comparison.mp4` |
| `profile_gaze` | `False` | Write per-frame gaze metrics to `gaze_profile.csv` |
| `test_video_path` | `""` | Loop a video file as raw feed instead of physical camera |

---

## Comparison Viewer

When `show_comparison=True`, an OpenCV window shows RAW | BROADCAST | OUTPUT side-by-side with live metrics overlay.

- **R** — toggle recording
- **Q** / close window — close viewer (pipeline keeps running)

Recording writes `comparison.recording.avi` then transcodes to `comparison.mp4` via ffmpeg on clean shutdown.

---

## Gaze Profiler

Enable `profile_gaze=True` in config or via the GUI checkbox. Run a session covering:
- Forward gaze (baseline)
- Moderate and extreme left/right/up/down gaze
- Head turns
- Blinks and squints

Output: `gaze_profile.csv` (47 columns including iris correction ratio, EAR asymmetry, head yaw delta, gaze jitter).

---

## Troubleshooting

### comparison.mp4 has "moov atom not found"
The pipeline was killed before clean shutdown. The AVI fallback (`comparison.recording.avi`) is intact. Convert manually:
```bat
ffmpeg -y -i comparison.recording.avi -c:v libx264 -pix_fmt yuv420p -movflags +faststart comparison.mp4
```

### Broadcast not detected
- Confirm Broadcast is open and Camera tab is active.
- Run `discover_cameras.py` and verify the index matches `broadcast_index` in config.

### High CPU usage
- Lower `mediapipe_downscale` to `360` in config.

---

## Known Limitations

- **Vertical gaze**: Broadcast does not correct vertical gaze (~3%). Looking sharply down remains uncorrected.
- **Extreme gaze angles**: Broadcast reaches its limit; the ASYMMETRIC guard suppresses it, but raw feed also shows off-camera gaze.
- **Glasses**: MediaPipe EAR accuracy degrades with thick frames — adjust thresholds.
