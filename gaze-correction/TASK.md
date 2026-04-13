# Task Tracker

## Current Priority

Keep the Broadcast-primary pipeline easy to restart, easy to inspect, and safe to tune.

## Current State

Implemented:
- Broadcast-primary full-frame blend pipeline
- wink-only fallback path
- optional pre-Broadcast nudger
- comparison viewer with 3-panel / 4-panel layouts
- gaze profiler with comparison references
- nudger telemetry in both viewer and CSV

## Important Operating Rule

If `one_eye_closed_only_mode = true`:
- only the wink-focused path should matter
- nudger should not run

If `one_eye_closed_only_mode = false`:
- the broader pipeline including nudger can run

## Recently Finished

- tightened short false-positive wink triggers
- added evidence review in `short_run_review.md`
- added `RAW | NUDGED | BROADCAST | OUTPUT` comparison support
- added per-eye nudger telemetry
- fixed nudger no-op behavior so unchanged frames stay raw
- synced project into Git and pushed to GitHub

## Next Useful Work

- inspect new nudger telemetry on recorded runs
- determine whether nudger is:
  - not engaging
  - engaging but thresholded out
  - engaging with tiny deltas
  - engaging with meaningful deltas that still do not help visually
- improve GUI save/apply semantics so restart intent is less ambiguous

## Restart Checklist

Before a new validation run:
1. verify `gaze_config.json`
2. confirm Broadcast is open
3. `Save Config` after any mode changes
4. restart `main.py`
5. confirm expected panel layout appears
