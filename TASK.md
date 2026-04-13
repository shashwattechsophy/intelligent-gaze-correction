# TASK.md
# Implement the gaze correction pipeline as described in ARCHITECTURE.md

## Scope

Implement the complete Phase 3 pipeline as described in ARCHITECTURE.md.

The codebase already exists at `gaze-correction/`. Do not rewrite from scratch — extend and fix.

## Current state

All Phase 1–3 features are implemented. Recent fixes applied:
- ASYMMETRIC guard with data-derived thresholds
- ONE_EYE_CLOSED hysteresis
- FAST_MOVE patience counter
- ComparisonViewer with AVI→MP4 via ffmpeg
- Gaze profiler (47-column CSV)

## Rules

- Eye-region blending is REMOVED — full-frame crossfade only
- Broadcast is the PRIMARY signal; raw is the fallback
- All alpha transitions must be EMA-smoothed (no hard cuts)
- Fallback to raw feed is always safe
- No camera reinitialization during runtime
- Under-correction is acceptable; over-correction is not
