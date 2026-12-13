import math

import cv2
import numpy as np


def _double_sphere_undistort_points(corners, camera_matrix, distortion):
    camera_matrix = np.asarray(camera_matrix, dtype=np.float64).reshape(3, 3)
    distortion = np.asarray(distortion, dtype=np.float64).reshape(-1)
    if distortion.size != 2:
        raise ValueError('double_sphere distortion requires xi and alpha')
    xi, alpha = distortion
    if not math.isfinite(xi) or not 0.0 < alpha < 1.0:
        raise ValueError('invalid double_sphere distortion')

    pixels = np.asarray(corners, dtype=np.float64).reshape(-1, 2)
    fx, fy = camera_matrix[0, 0], camera_matrix[1, 1]
    cx, cy = camera_matrix[0, 2], camera_matrix[1, 2]
    if not all(math.isfinite(value) for value in (fx, fy, cx, cy)) or min(fx, fy) <= 0.0:
        raise ValueError('invalid camera intrinsics')

    normalized = (pixels - np.array([cx, cy])) / np.array([fx, fy])
    result = np.empty_like(normalized)
    radial_scale = alpha + (1.0 - alpha) * xi
    radial_offset = 1.0 - alpha

    for index, point in enumerate(normalized):
        radius = float(np.linalg.norm(point))
        if radius == 0.0:
            result[index] = point
            continue
        if radial_scale <= 0.0 or radius >= 1.0 / radial_scale:
            raise ValueError('pixel is outside the double_sphere projection domain')

        low, high = 0.0, 1.0
        while high / (radial_scale * math.sqrt(1.0 + high * high) + radial_offset) < radius:
            high *= 2.0
            if high > 1e6:
                raise ValueError('double_sphere ray conversion did not converge')
        for _ in range(60):
            middle = (low + high) * 0.5
            projected = middle / (
                radial_scale * math.sqrt(1.0 + middle * middle) + radial_offset
            )
            if projected < radius:
                low = middle
            else:
                high = middle
        result[index] = point * ((low + high) * 0.5 / radius)
    return result


def _project_double_sphere(object_points, rvec, tvec, camera_matrix, distortion):
    rotation, _ = cv2.Rodrigues(rvec)
    points = np.asarray(object_points, dtype=np.float64).reshape(-1, 3)
    camera_points = points @ rotation.T + np.asarray(tvec, dtype=np.float64).reshape(3)
    xi, alpha = np.asarray(distortion, dtype=np.float64).reshape(2)
    norm = np.linalg.norm(camera_points, axis=1)
    denominator = alpha * norm + (1.0 - alpha) * (
        xi * norm + camera_points[:, 2]
    )
    if np.any(denominator <= 0.0):
        raise ValueError('tag point is outside the double_sphere valid view')
    normalized = camera_points[:, :2] / denominator[:, None]
    matrix = np.asarray(camera_matrix, dtype=np.float64).reshape(3, 3)
    return normalized * np.array([matrix[0, 0], matrix[1, 1]]) + np.array([
        matrix[0, 2], matrix[1, 2]
    ])


def solve_tag_pose(
    corners,
    camera_matrix,
    distortion,
    tag_size,
    distortion_model='plumb_bob',
):
    """这是一个负责计算的文件，和ros无关，只是由标签算位置"""
    half = float(tag_size) * 0.5
    if not math.isfinite(half) or half <= 0:
        raise ValueError('tag_size must be positive and finite')
    object_points = np.array([
        [-half, -half, 0.0],
        [half, -half, 0.0],
        [half, half, 0.0],
        [-half, half, 0.0],
    ], dtype=np.float64)
    image_points = np.asarray(corners, dtype=np.float64).reshape(4, 2)
    camera_matrix = np.asarray(camera_matrix, dtype=np.float64).reshape(3, 3)
    distortion = np.asarray(distortion, dtype=np.float64).reshape(-1)
    if distortion_model == 'double_sphere':
        solve_points = _double_sphere_undistort_points(
            image_points, camera_matrix, distortion
        )
        solve_matrix = np.eye(3)
        solve_distortion = np.zeros(5)
    elif distortion_model in ('plumb_bob', 'rational_polynomial'):
        solve_points = image_points
        solve_matrix = camera_matrix
        solve_distortion = distortion
    else:
        raise ValueError(f'unsupported camera distortion model: {distortion_model!r}')

    ok, rvec, tvec = cv2.solvePnP(
        object_points,
        solve_points,
        solve_matrix,
        solve_distortion,
        flags=cv2.SOLVEPNP_SQPNP,
    )
    if not ok or not np.isfinite(tvec).all() or not np.isfinite(rvec).all():
        raise ValueError('tag pose solution is not finite')
    if distortion_model == 'double_sphere':
        projected = _project_double_sphere(
            object_points, rvec, tvec, camera_matrix, distortion
        )
    else:
        projected, _ = cv2.projectPoints(
            object_points, rvec, tvec, camera_matrix, distortion
        )
        projected = projected.reshape(4, 2)
    error = float(np.sqrt(np.mean(
        np.sum((projected - image_points) ** 2, axis=1)
    )))
    return tvec.reshape(3), error


def camera_point_to_base(point_optical, translation_base, rotation_optical_to_base):
    rotation = np.asarray(rotation_optical_to_base, dtype=np.float64).reshape(3, 3)
    translation = np.asarray(translation_base, dtype=np.float64).reshape(3)
    point = np.asarray(point_optical, dtype=np.float64).reshape(3)
    if not all(np.isfinite(value) for value in rotation.ravel()):
        raise ValueError('camera rotation is not finite')
    if not all(np.isfinite(value) for value in translation) or not all(np.isfinite(value) for value in point):
        raise ValueError('camera translation and point must be finite')
    return rotation @ point + translation
