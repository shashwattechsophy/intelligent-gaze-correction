# TASK.md

## Current Objective

Keep the Broadcast-primary gaze correction pipeline stable, inspectable, and restartable.

The project is no longer in an early build phase. The main work now is:
- evidence-driven tuning
- preserving a clean fallback path
- making restarts reproducible
- keeping documentation aligned with real runtime behavior

## Current Working Rules

- Broadcast is the primary signal.
- Raw is the safe fallback.
- Under-correction is acceptable.
- Over-correction or visible artifacts are not.
- Full-frame blending stays in place; eye-region blend is not coming back.

## Current Modes

### Wink-only mode
- `one_eye_closed_only_mode = true`
- nudger disabled
- focus is protecting against wink / one-eye-collapse artifacts

### Full pipeline mode
- `one_eye_closed_only_mode = false`
- nudger allowed
- use `RAW | NUDGED | BROADCAST | OUTPUT` comparison when evaluating pre-Broadcast warping

## Recently Completed

- Added comparison/video-to-CSV correlation via `comparison_frame` and `comparison_time_sec`
- Reviewed borderline short `ONE_EYE_CLOSED` runs and documented them in `short_run_review.md`
- Tightened wink-entry logic:
  - `one_eye_open_min = 0.20`
  - `one_eye_closed_min_asym = 0.09`
  - motion gating on wink-only entry
- Added optional 4-panel comparison for nudger evaluation
- Added nudger telemetry to:
  - comparison overlay
  - profiler CSV
- Made the nudger return the original raw frame when no eye warp actually applies

## What To Check On Restart

Before a new run, verify:
1. `gaze_config.json` matches the mode you want
2. Broadcast is open and reading `Unity Video Capture`
3. the app starts with the expected comparison layout
4. the startup flags match the expected mode

For nudger testing specifically:
1. set `one_eye_closed_only_mode = false`
2. click `Save Config`
3. restart `python gaze-correction\main.py`
4. confirm the 4-panel comparison is present

## Near-Term Next Steps

- use the new nudger telemetry to determine whether the nudger is:
  - inactive
  - thresholded out
  - too weak
  - active but visually ineffective
- if nudger deltas are consistently tiny, retune the scales and thresholds conservatively
- improve GUI save/apply semantics so mode changes are less ambiguous across restarts
