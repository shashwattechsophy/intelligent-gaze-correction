## Short `ONE_EYE_CLOSED` Review

Source artifacts:
- `comparison.mp4`
- `gaze_profile.csv`

Method:
- Isolated all `ONE_EYE_CLOSED` runs of length `<= 20` frames.
- Grouped recurring patterns from the looping source video.
- Checked representative frames in `comparison.mp4` using `comparison_time_sec`.

### Representative Patterns

| Count | Frames | Representative time | Representative EAR (`L`,`R`,`asym`) | Video check | Notes |
| --- | --- | --- | --- | --- | --- |
| 4 | 16 | `352.333s` | `0.029, 0.193, 0.163` | Valid | Clear sustained one-eye closure. Same pattern repeats at `167.367s`, `537.300s`, `722.267s`, `907.233s`. |
| 5 | 10 | `370.267s` | `0.235, 0.157, 0.079` | Likely false | Borderline asymmetry while looking off-axis; does not look like a clear wink in the triptych. Repeats at `0.333s`, `185.300s`, `555.233s`, `740.200s`, `925.167s`. |
| 4 | 10 | `362.033s` | `0.119, 0.188, 0.069` | Ambiguous | Looks like a partial squint / both-eyes-narrow event rather than a strong single-eye closure. Repeats at `177.067s`, `547.000s`, `731.967s`, `916.933s`. |
| 5 | 8 | `552.933s` | `0.131, 0.189, 0.058` | Likely false | Trigger occurs during head-down motion; triptych looks unreliable for wink inference. Repeats at `183.000s`, `367.967s`, `737.900s`, `922.867s`. |
| 5 | 4 | `367.633s` | `0.215, 0.112, 0.103` | False | Motion-blurred head movement; not a trustworthy wink frame. Repeats at `182.667s`, `552.600s`, `737.567s`, `922.533s`. |
| 4 | 4 | `330.800s` | `0.348, 0.052, 0.296` | Valid | Clear one-eye closure with large asymmetry. Repeats at `145.833s`, `515.767s`, `700.733s`, `885.700s`. |
| 4 | 2 | `348.133s` | `0.060, 0.200, 0.140` | Valid but too short | Looks like a real wink onset, but only `2` frames long. Repeats at `163.167s`, `533.100s`, `718.067s`, `903.033s`. |

### Current Takeaway

- The long raw-only sections are correct and should not be treated as bugs.
- The repeated short-run false positives cluster around:
  - moderate asymmetry (`~0.06` to `~0.10`) with neither eye strongly closed
  - rapid head motion / blur
  - off-axis gaze where one eye narrows but not enough to be a deliberate wink
- The strongest evidence for a bad trigger is the recurring `10`-frame pattern at `370.267s` and the recurring `4`-frame motion-blur pattern at `367.633s`.

### Useful Reference Times

- Valid sustained wink block:
  - `157.600s -> 162.567s`
  - `163.367s -> 167.133s`
- Borderline / likely false blocks:
  - `367.633s -> 367.733s`
  - `370.267s -> 370.567s`
  - `552.933s -> 553.167s`

### Next Tuning Direction

If behavior changes are made, they should target only the short-run borderline groups by adding one or more of:
- stronger minimum asymmetry for the fallback wink path
- stronger requirement that the "open" eye remain clearly open
- a motion/pose stability gate before entering `ONE_EYE_CLOSED`
- extra entry patience for borderline EAR bands
