import cv2
import numpy as np
import mediapipe as mp

# MediaPipe Face Mesh landmark indices for EAR computation
LEFT_EYE_IDX  = [362, 385, 387, 263, 373, 380]
RIGHT_EYE_IDX = [33,  160, 158, 133, 153, 144]
NOSE_TIP_IDX  = 1

# Iris center landmarks (available with refine_landmarks=True)
# Right iris center: 468, Left iris center: 473
_IRIS_RIGHT_IDX = 468
_IRIS_LEFT_IDX  = 473

# Eye corner indices:
#   Right: outer=33 (idx 0 in RIGHT_EYE_IDX), inner=133 (idx 3)
#   Left:  outer=362 (idx 0 in LEFT_EYE_IDX), inner=263 (idx 3)


class FaceDetector:
    def __init__(self, config):
        self.config = config
        self._mesh = mp.solutions.face_mesh.FaceMesh(
            max_num_faces=1,
            refine_landmarks=True,
            min_detection_confidence=0.5,
            min_tracking_confidence=0.5,
        )

    def detect(self, frame: np.ndarray) -> dict | None:
        """Return face data dict or None if no face detected.

        All coordinates are scaled to the original frame resolution.
        """
        h, w = frame.shape[:2]
        scale = self.config.mediapipe_downscale / h
        small = cv2.resize(frame, (int(w * scale), self.config.mediapipe_downscale))
        rgb   = cv2.cvtColor(small, cv2.COLOR_BGR2RGB)
        results = self._mesh.process(rgb)

        if not results.multi_face_landmarks:
            return None

        lm = results.multi_face_landmarks[0].landmark
        mesh_points = np.array(
            [(pt.x * w, pt.y * h) for pt in lm],
            dtype=np.float32,
        )

        def get_pts(indices):
            return mesh_points[indices].copy()

        def get_pt(idx):
            return mesh_points[idx].copy()

        left_eye  = get_pts(LEFT_EYE_IDX)
        right_eye = get_pts(RIGHT_EYE_IDX)
        nose      = np.array([lm[NOSE_TIP_IDX].x * w, lm[NOSE_TIP_IDX].y * h], dtype=np.float32)

        # Iris centers
        iris_r = get_pt(_IRIS_RIGHT_IDX)
        iris_l = get_pt(_IRIS_LEFT_IDX)

        # Eye centers (midpoint of outer and inner corners)
        eye_center_r = (right_eye[0] + right_eye[3]) / 2.0
        eye_center_l = (left_eye[0]  + left_eye[3])  / 2.0

        # Eye geometry in pixels (used by profiler for structural analysis)
        eye_width_r = float(np.linalg.norm(right_eye[0] - right_eye[3]))  # horizontal span
        eye_width_l = float(np.linalg.norm(left_eye[0]  - left_eye[3]))
        # Vertical opening: average of the two vertical EAR chords
        eye_height_r = float(
            (np.linalg.norm(right_eye[1] - right_eye[5]) +
             np.linalg.norm(right_eye[2] - right_eye[4])) / 2.0
        )
        eye_height_l = float(
            (np.linalg.norm(left_eye[1] - left_eye[5]) +
             np.linalg.norm(left_eye[2] - left_eye[4])) / 2.0
        )

        # Gaze offset: iris displacement from eye center, normalised by eye width
        # x: + = iris right, – = left  |  y: + = iris down, – = up
        gaze_r = (iris_r - eye_center_r) / (eye_width_r + 1e-6)
        gaze_l = (iris_l - eye_center_l) / (eye_width_l + 1e-6)

        # Head pose proxies (scale-invariant, no PnP needed)
        # face_midpoint = midpoint of the two outer eye corners
        # head_yaw_proxy  ≈ 0 on frontal face, – on left yaw, + on right yaw
        # head_pitch_proxy ≈ 0 on level face, + when looking down
        outer_r = right_eye[0]   # outer corner of right eye
        outer_l = left_eye[0]    # outer corner of left eye
        face_width_px  = float(np.linalg.norm(outer_r - outer_l)) + 1e-6
        face_midpoint  = (outer_r + outer_l) / 2.0
        head_yaw_proxy   = float((nose[0] - face_midpoint[0]) / face_width_px)
        head_pitch_proxy = float((nose[1] - face_midpoint[1]) / face_width_px)

        # IPD: iris-to-iris distance in pixels (true interpupillary distance)
        ipd_px = float(np.linalg.norm(iris_r - iris_l))

        return {
            'detected':    True,
            'mesh_points': mesh_points,
            'left_eye':    left_eye,
            'right_eye':   right_eye,
            'nose':        nose,
            'ear_left':    _compute_ear(left_eye),
            'ear_right':   _compute_ear(right_eye),
            # Iris / gaze
            'iris_right':       iris_r,
            'iris_left':        iris_l,
            'eye_center_right': eye_center_r,
            'eye_center_left':  eye_center_l,
            'gaze_right':       gaze_r,      # normalised (x, y)
            'gaze_left':        gaze_l,
            # Eye geometry (structural indicators)
            'eye_width_r':  eye_width_r,     # horizontal span, px
            'eye_width_l':  eye_width_l,
            'eye_height_r': eye_height_r,    # vertical opening, px
            'eye_height_l': eye_height_l,
            # Head pose proxies
            'head_yaw_proxy':   head_yaw_proxy,
            'head_pitch_proxy': head_pitch_proxy,
            'face_width_px':    face_width_px,
            'ipd_px':           ipd_px,
        }

    def close(self):
        self._mesh.close()


def _compute_ear(eye_pts: np.ndarray) -> float:
    """Eye Aspect Ratio from 6 landmark points.

    Points ordered as: [outer, top1, top2, inner, bot1, bot2]
    matching LEFT_EYE_IDX / RIGHT_EYE_IDX layout.
    """
    v1 = np.linalg.norm(eye_pts[1] - eye_pts[5])
    v2 = np.linalg.norm(eye_pts[2] - eye_pts[4])
    h  = np.linalg.norm(eye_pts[0] - eye_pts[3])
    return float((v1 + v2) / (2.0 * h + 1e-6))
