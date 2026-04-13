# Task Tracker

## Design rule (never lose this)

Output must look natural at all times. Under-correction is acceptable. Over-correction or artifacts are not.

---

## Completed

### Phase 1 — Minimal pipeline
Single-threaded: webcam → raw_vcam → bc_cap → MediaPipe → eye-region blend → output.
- Camera indices confirmed (webcam=0, Broadcast=3)
- EAR blink detection working
- ~10 fps baseline

### Phase 2 — Threading + GUI
- CaptureThread decoupling camera reads from processing loop
- dearpygui overlay: live stats, sliders, Save/Load config
- Test video file support (loop .mp4/.mkv as raw feed)
- Result: FPS improved; eye-region blend still ghosted at usable alpha

### Phase 3 — Broadcast-primary pivot
Removed eye-region blending. New design: full-frame crossfade with Broadcast as primary.
- DecisionEngine gates Broadcast: NORMAL/BLINK → full Broadcast; others → raw
- EMA crossfade for smooth transitions
- GazeProfiler added (47-column CSV)
- ComparisonViewer: RAW | BROADCAST | OUTPUT three-panel OpenCV window

### Profiling & data-derived guards (April 2026)
Ran profiling on 15-minute video covering all gaze directions:
- Confirmed Broadcast corrects iris position horizontally (47–59%), NOT head pose (r=0.9969)
- Vertical correction: ~3% — Broadcast does nothing on vertical axis
- Identified failure zone: ear_asymmetry > 0.10 at gaze_mag > 0.08 (15.3% of NORMAL frames)
  - In these frames: Broadcast effectiveness drops to ~9%
  - Cause: head-turn + opposite gaze → eyelid droop → unreliable iris synthesis
- Added ASYMMETRIC state to DecisionEngine with linear suppression ramp
- Tightened ear_asym_max from 0.25 → 0.18 after reviewing comparison video
  - At asym=0.159 (typical failure): old alpha=0.61, new alpha≈0.26

### Bug fixes applied
- **ONE_EYE_CLOSED hysteresis**: enter at EAR < 0.16, exit only at EAR > 0.20
  - Eliminated rapid NORMAL↔ONE_EYE_CLOSED oscillation visible in logs
- **FAST_MOVE patience=2**: require 2 consecutive frames above threshold
  - All 99 FAST_MOVE events in profiling were single-frame jitter; this eliminates them
- **ffmpeg discovery**: added fallback path `C:\ytdl\ffmpeg.exe` for comparison.mp4 finalization
  - comparison.recording.avi was being created but not transcoded to MP4

---

## Active

### Validation run
Run the pipeline with the updated decision engine and record a new comparison.mp4.
Check:
1. FAST_MOVE no longer appears as single-frame flips
2. ONE_EYE_CLOSED doesn't chatter (fewer entry events per run)
3. The 2:15–2:25 artifact window shows lower alpha (ASYMMETRIC guard tighter)
4. comparison.mp4 is now created directly (ffmpeg path fixed)

---

## Pending — known remaining issues

### Vertical gaze (looking down)
When eyes are narrow and looking down, the state is BLINK (both EAR below 0.21), giving full Broadcast. Broadcast synthesizes iris-upward inside nearly-closed eyes, which can look unnatural. Options:
- Treat "narrow eyes + strong downward gaze" differently from a true symmetric blink
- Requires detecting gaze direction even during low-EAR frames
- Not straightforward — MediaPipe iris accuracy drops when eyes are narrow

### Broadcast correction ceiling
At extreme gaze angles, Broadcast reaches its limit and we correctly suppress it. But the raw feed at that point still shows obvious off-camera gaze. No fix without a separate warping model.

---

## Future (Phase 4)

- Memory leak testing over 2+ hours
- CPU profiling (target <15% on 9800X3D)
- Camera reconnection handling
- Pre-allocated NumPy buffers for all per-frame ops
- Global hotkey Ctrl+Shift+G to toggle correction
- System tray icon
- Predictive queue with delay calibration (if temporal misalignment matters)
