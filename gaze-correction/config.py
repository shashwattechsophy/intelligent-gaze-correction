from dataclasses import dataclass


@dataclass
class GazeConfig:
    # Physical camera (OpenCV index)
    camera_index: int = 0
    # NVIDIA Broadcast virtual cam (OpenCV index — run discover_cameras.py to confirm)
    broadcast_index: int = 3
    camera_width: int = 1280
    camera_height: int = 720
    camera_fps: int = 30

    # UnityCapture device names (must match exactly as shown in Broadcast/OBS dropdowns)
    raw_vcam_device: str = "Unity Video Capture"        # RAW FEED — Broadcast reads this
    output_vcam_device: str = "Unity Video Capture #2"  # FINAL OUTPUT — OBS reads this

    # Crossfade smoothing: how fast we transition between raw and Broadcast (EMA factor)
    # Lower = slower, smoother snap-in/out; higher = faster but more abrupt
    transition_speed: float = 0.12
    one_eye_closed_transition_speed: float = 0.35  # Faster fallback/return when wink-only mode is enabled

    # Output frame temporal smoothing (EMA on pixel values)
    frame_smooth_factor: float = 0.85

    # EAR thresholds — tune if blink/wink detection feels mis-triggered
    ear_blink_threshold: float = 0.21   # Both eyes below → BLINK state (keep Broadcast)
    ear_closed_threshold: float = 0.16  # One eye below → ONE_EYE_CLOSED (fall back to raw)
    ear_closed_exit: float = 0.20       # Hysteresis: ONE_EYE_CLOSED exits only when EAR rises above this
    one_eye_closed_only_mode: bool = True  # If True: raw only for one-eye-closed, Broadcast otherwise
    one_eye_open_min: float = 0.20      # Require the other eye to still look clearly open before calling it a wink
    one_eye_closed_min_asym: float = 0.09  # Filter borderline squints/off-axis asymmetry from wink fallback
    one_eye_closed_patience: int = 2    # Consecutive qualifying frames before entering wink fallback
    one_eye_closed_release_patience: int = 2  # Consecutive non-qualifying frames before returning to normal
    ear_valid_min: float = 0.02         # Ignore obviously broken EAR samples below this
    ear_valid_max: float = 0.50         # Ignore obviously broken EAR samples above this

    # Asymmetry guard — suppresses Broadcast when lid geometry breaks correction
    # Data-derived: failure zone is ear_asymmetry > 0.10 at gaze_mag > 0.08
    # Suppression ramps linearly from 0 at ear_asym_threshold to full at ear_asym_max
    ear_asym_threshold: float = 0.10   # asymmetry below this → no effect
    ear_asym_max: float = 0.18         # asymmetry above this → full raw fallback (tightened: 0.159 asym → ~74% suppress)
    ear_asym_gaze_min: float = 0.08    # guard only activates above this gaze magnitude

    # Head movement guard
    movement_threshold: float = 15.0    # Nose displacement (px) to enter FAST_MOVE state
    fast_move_patience: int = 2         # Consecutive frames above threshold before FAST_MOVE fires (prevents jitter)
    no_face_patience: int = 5           # Frames before entering NO_FACE state

    # MediaPipe
    mediapipe_downscale: int = 480      # Run face mesh at this height (speed/accuracy trade-off)
    detection_stride: int = 1           # Run FaceMesh every N frames; 1 keeps nudge data fresh

    # Pipeline
    frame_queue_maxsize: int = 2        # Capture thread queue depth (keep low for latency)

    # Pre-Broadcast gaze nudging
    nudge_enabled: bool = True
    nudge_scale_x: float = 0.18         # Horizontal pre-correction stays conservative
    nudge_scale_y: float = 0.42         # Vertical pre-correction compensates Broadcast weakness
    nudge_eyelid_follow: float = 0.60   # Lid contour follows iris shift partially
    nudge_max_px: float = 14.0          # Hard safety cap against over-warping
    nudge_min_gaze: float = 0.03        # Ignore near-zero gaze offsets
    nudge_min_ear: float = 0.13         # Skip per-eye warp below this EAR (genuinely closed)
    nudge_max_age_sec: float = 0.20     # Shared landmarks older than this are discarded
    nudge_mask_padding: int = 10        # Extra feathered blend area around each eye

    # GUI
    show_gui: bool = True               # Set False to run headless

    # Side-by-side comparison viewer: RAW | BROADCAST | OUTPUT
    # show_comparison — opens an OpenCV window; press R to record, Q to close
    # record_comparison — records without opening window (headless capture)
    show_comparison: bool = True
    record_comparison: bool = True
    comparison_output: str = "comparison.mp4"
    comparison_height: int = 360      # height of each panel (3 panels wide)

    # Gaze profiling — records per-frame gaze measurements from both feeds to CSV
    # Use this to measure where Broadcast correction works/weakens/fails
    profile_gaze: bool = False
    profile_output: str = "gaze_profile.csv"

    # Testing — leave empty to use physical camera
    # Set to a .mp4 / .avi path to loop that video as the raw feed instead
    test_video_path: str = r"E:\My Projects\intelligent-gaze-correction\2026-04-12 17-59-41.mkv"
