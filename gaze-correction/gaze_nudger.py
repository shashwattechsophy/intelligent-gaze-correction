import threading
import time

import cv2
import numpy as np


RIGHT_IRIS_IDX = [468, 469, 470, 471, 472]
LEFT_IRIS_IDX = [473, 474, 475, 476, 477]

RIGHT_UPPER_LID_IDX = [160, 159, 158, 157, 173]
RIGHT_LOWER_LID_IDX = [144, 145, 153, 154, 155]
RIGHT_CORNERS_IDX = [33, 133]
RIGHT_EYE_HULL_IDX = [33, 160, 159, 158, 157, 173, 133, 155, 154, 153, 145, 144]

LEFT_UPPER_LID_IDX = [385, 386, 387, 388, 466]
LEFT_LOWER_LID_IDX = [380, 374, 373, 390, 249]
LEFT_CORNERS_IDX = [362, 263]
LEFT_EYE_HULL_IDX = [362, 385, 386, 387, 388, 466, 263, 249, 390, 373, 374, 380]

_EPS = 1e-6


class SharedFaceState:
    def __init__(self, max_age_sec: float):
        self._lock = threading.Lock()
        self._face: dict | None = None
        self._timestamp = 0.0
        self._max_age_sec = max_age_sec

    def update(self, face_data: dict | None) -> None:
        with self._lock:
            self._face = face_data
            self._timestamp = time.monotonic()

    def get_latest(self) -> dict | None:
        with self._lock:
            if self._face is None:
                return None
            if time.monotonic() - self._timestamp > self._max_age_sec:
                return None
            return self._face


class GazeNudger:
    def __init__(self, config):
        self.config = config

    def apply(self, frame: np.ndarray, face_data: dict | None) -> tuple[np.ndarray, dict]:
        meta = {
            'engaged': 0,
            'applied_left': 0,
            'applied_right': 0,
            'delta_left_x': 0.0,
            'delta_left_y': 0.0,
            'delta_left_px': 0.0,
            'delta_right_x': 0.0,
            'delta_right_y': 0.0,
            'delta_right_px': 0.0,
        }
        if not self.config.nudge_enabled or face_data is None:
            return frame, meta

        mesh_points = face_data.get('mesh_points')
        if mesh_points is None or len(mesh_points) < 478:
            return frame, meta

        meta['engaged'] = 1
        result = frame.copy()
        result, right_meta = self._warp_eye(
            result,
            mesh_points,
            np.asarray(face_data['gaze_right'], dtype=np.float32),
            float(face_data['eye_width_r']),
            float(face_data['ear_right']),
            RIGHT_IRIS_IDX,
            RIGHT_UPPER_LID_IDX,
            RIGHT_LOWER_LID_IDX,
            RIGHT_CORNERS_IDX,
            RIGHT_EYE_HULL_IDX,
        )
        result, left_meta = self._warp_eye(
            result,
            mesh_points,
            np.asarray(face_data['gaze_left'], dtype=np.float32),
            float(face_data['eye_width_l']),
            float(face_data['ear_left']),
            LEFT_IRIS_IDX,
            LEFT_UPPER_LID_IDX,
            LEFT_LOWER_LID_IDX,
            LEFT_CORNERS_IDX,
            LEFT_EYE_HULL_IDX,
        )
        meta['applied_right'] = int(right_meta['applied'])
        meta['delta_right_x'] = right_meta['delta_x']
        meta['delta_right_y'] = right_meta['delta_y']
        meta['delta_right_px'] = right_meta['delta_px']
        meta['applied_left'] = int(left_meta['applied'])
        meta['delta_left_x'] = left_meta['delta_x']
        meta['delta_left_y'] = left_meta['delta_y']
        meta['delta_left_px'] = left_meta['delta_px']

        if not meta['applied_left'] and not meta['applied_right']:
            return frame, meta
        return result, meta

    def _warp_eye(
        self,
        frame: np.ndarray,
        mesh_points: np.ndarray,
        gaze: np.ndarray,
        eye_width: float,
        ear: float,
        iris_idx: list[int],
        upper_idx: list[int],
        lower_idx: list[int],
        corners_idx: list[int],
        hull_idx: list[int],
    ) -> tuple[np.ndarray, dict]:
        meta = {
            'applied': False,
            'delta_x': 0.0,
            'delta_y': 0.0,
            'delta_px': 0.0,
        }
        if ear < self.config.nudge_min_ear:
            return frame, meta
        if float(np.linalg.norm(gaze)) < self.config.nudge_min_gaze:
            return frame, meta

        delta = np.array(
            [
                -gaze[0] * eye_width * self.config.nudge_scale_x,
                -gaze[1] * eye_width * self.config.nudge_scale_y,
            ],
            dtype=np.float32,
        )
        delta_norm = float(np.linalg.norm(delta))
        if delta_norm < 0.5:
            return frame, meta
        if delta_norm > self.config.nudge_max_px:
            delta *= self.config.nudge_max_px / (delta_norm + _EPS)
            delta_norm = float(np.linalg.norm(delta))

        hull = mesh_points[hull_idx]
        x, y, w, h = cv2.boundingRect(hull.astype(np.float32))
        pad = int(self.config.nudge_mask_padding)
        x0 = max(0, x - pad)
        y0 = max(0, y - pad)
        x1 = min(frame.shape[1], x + w + pad)
        y1 = min(frame.shape[0], y + h + pad)
        if x1 - x0 < 8 or y1 - y0 < 8:
            return frame, meta

        roi = frame[y0:y1, x0:x1]
        offset = np.array([x0, y0], dtype=np.float32)

        iris_src = mesh_points[iris_idx] - offset
        upper_src = mesh_points[upper_idx] - offset
        lower_src = mesh_points[lower_idx] - offset
        corners_src = mesh_points[corners_idx] - offset

        lid_delta = delta * self.config.nudge_eyelid_follow
        iris_dst = iris_src + delta
        upper_dst = upper_src + lid_delta
        lower_dst = lower_src + lid_delta
        corners_dst = corners_src.copy()

        roi_h, roi_w = roi.shape[:2]
        boundary = np.array(
            [
                [0.0, 0.0],
                [roi_w - 1.0, 0.0],
                [roi_w - 1.0, roi_h - 1.0],
                [0.0, roi_h - 1.0],
                [roi_w * 0.5, 0.0],
                [roi_w * 0.5, roi_h - 1.0],
                [0.0, roi_h * 0.5],
                [roi_w - 1.0, roi_h * 0.5],
            ],
            dtype=np.float32,
        )

        src_pts = np.vstack([iris_src, upper_src, lower_src, corners_src, boundary])
        dst_pts = np.vstack([iris_dst, upper_dst, lower_dst, corners_dst, boundary])

        try:
            map_x, map_y = _tps_remap(dst_pts, src_pts, roi_w, roi_h)
        except np.linalg.LinAlgError:
            return frame, meta

        warped = cv2.remap(
            roi,
            map_x,
            map_y,
            interpolation=cv2.INTER_LINEAR,
            borderMode=cv2.BORDER_REFLECT_101,
        )

        mask = np.zeros((roi_h, roi_w), dtype=np.uint8)
        local_hull = (hull - offset).astype(np.int32)
        cv2.fillConvexPoly(mask, cv2.convexHull(local_hull), 255)
        kernel_size = max(3, pad * 2 + 1)
        kernel = np.ones((kernel_size, kernel_size), dtype=np.uint8)
        mask = cv2.dilate(mask, kernel, iterations=1)
        blur = max(5, pad * 4 + 1)
        if blur % 2 == 0:
            blur += 1
        mask = cv2.GaussianBlur(mask, (blur, blur), 0)
        mask_f = (mask.astype(np.float32) / 255.0)[..., None]

        blended = warped.astype(np.float32) * mask_f + roi.astype(np.float32) * (1.0 - mask_f)
        frame[y0:y1, x0:x1] = blended.astype(np.uint8)
        meta['applied'] = True
        meta['delta_x'] = float(delta[0])
        meta['delta_y'] = float(delta[1])
        meta['delta_px'] = delta_norm
        return frame, meta


def _tps_kernel(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    diff = a[:, None, :] - b[None, :, :]
    r2 = np.sum(diff * diff, axis=2)
    return r2 * np.log(r2 + _EPS)


def _solve_tps(src_pts: np.ndarray, values: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    count = src_pts.shape[0]
    k = _tps_kernel(src_pts, src_pts)
    p = np.hstack([np.ones((count, 1), dtype=np.float32), src_pts])
    system = np.zeros((count + 3, count + 3), dtype=np.float32)
    system[:count, :count] = k
    system[:count, count:] = p
    system[count:, :count] = p.T

    rhs = np.zeros((count + 3,), dtype=np.float32)
    rhs[:count] = values
    coeffs = np.linalg.solve(system, rhs)
    return coeffs[:count], coeffs[count:]


def _eval_tps(
    ctrl_pts: np.ndarray,
    weights: np.ndarray,
    affine: np.ndarray,
    query_pts: np.ndarray,
) -> np.ndarray:
    k = _tps_kernel(query_pts, ctrl_pts)
    p = np.hstack([np.ones((query_pts.shape[0], 1), dtype=np.float32), query_pts])
    return k @ weights + p @ affine


def _tps_remap(dst_pts: np.ndarray, src_pts: np.ndarray, width: int, height: int) -> tuple[np.ndarray, np.ndarray]:
    w_x, a_x = _solve_tps(dst_pts, src_pts[:, 0])
    w_y, a_y = _solve_tps(dst_pts, src_pts[:, 1])

    grid_x, grid_y = np.meshgrid(
        np.arange(width, dtype=np.float32),
        np.arange(height, dtype=np.float32),
    )
    query = np.stack([grid_x.reshape(-1), grid_y.reshape(-1)], axis=1)
    map_x = _eval_tps(dst_pts, w_x, a_x, query).reshape(height, width)
    map_y = _eval_tps(dst_pts, w_y, a_y, query).reshape(height, width)
    return map_x.astype(np.float32), map_y.astype(np.float32)
