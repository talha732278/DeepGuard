"""
Facial-geometry feature extraction from mediapipe FaceLandmarker output.
Produces a fixed-size vector of scale-invariant ratios per frame (eye
aspect ratio, mouth aspect ratio, brow-raise, jaw/symmetry, iris offset)
intended to capture geometric consistency a spatial CNN doesn't explicitly
model — used as the input to a temporal GRU, mirroring the existing
whole-frame-CNN-feature temporal GRU (train_temporal_gru.py).
"""
import numpy as np

# Standard mediapipe FaceMesh (468-point topology + 10 iris points with
# refine_landmarks=True) index constants, per Google's face mesh docs.
LEFT_EYE = [33, 160, 158, 133, 153, 144]
RIGHT_EYE = [362, 385, 387, 263, 373, 380]
MOUTH_CORNERS = (61, 291)
MOUTH_TOP_BOTTOM = (13, 14)
LEFT_EYEBROW_TOP, LEFT_EYE_TOP = 105, 159
RIGHT_EYEBROW_TOP, RIGHT_EYE_TOP = 334, 386
NOSE_TIP = 1
CHIN = 152
LEFT_CHEEK, RIGHT_CHEEK = 234, 454
LEFT_IRIS_CENTER, RIGHT_IRIS_CENTER = 468, 473
LEFT_EYE_OUTER, LEFT_EYE_INNER = 33, 133
RIGHT_EYE_OUTER, RIGHT_EYE_INNER = 362, 263

FEATURE_NAMES = [
    "left_ear", "right_ear",
    "mouth_aspect_ratio",
    "left_brow_raise", "right_brow_raise",
    "jaw_width_norm",
    "symmetry_ratio",
    "left_iris_offset_x", "left_iris_offset_y",
    "right_iris_offset_x", "right_iris_offset_y",
]
N_FEATURES = len(FEATURE_NAMES)


def _dist(pts, i, j):
    return float(np.linalg.norm(pts[i] - pts[j]))


def _eye_aspect_ratio(pts, eye_idx):
    p1, p2, p3, p4, p5, p6 = eye_idx
    vertical = _dist(pts, p2, p6) + _dist(pts, p3, p5)
    horizontal = _dist(pts, p1, p4)
    return vertical / (2.0 * horizontal + 1e-6)


def extract_landmark_features(landmarks):
    """landmarks: mediapipe result.face_landmarks[0], a list of NormalizedLandmark
    (x, y, z in [0,1]-ish image-relative coords). Returns np.float32[N_FEATURES]."""
    pts = np.array([[lm.x, lm.y] for lm in landmarks], dtype=np.float32)

    interocular = _dist(pts, LEFT_EYE_OUTER, RIGHT_EYE_INNER)
    if interocular < 1e-6:
        interocular = 1e-6

    left_ear = _eye_aspect_ratio(pts, LEFT_EYE)
    right_ear = _eye_aspect_ratio(pts, RIGHT_EYE)

    mouth_w = _dist(pts, *MOUTH_CORNERS)
    mouth_h = _dist(pts, *MOUTH_TOP_BOTTOM)
    mouth_ar = mouth_h / (mouth_w + 1e-6)

    left_brow = _dist(pts, LEFT_EYEBROW_TOP, LEFT_EYE_TOP) / interocular
    right_brow = _dist(pts, RIGHT_EYEBROW_TOP, RIGHT_EYE_TOP) / interocular

    jaw_width = _dist(pts, LEFT_CHEEK, RIGHT_CHEEK) / interocular

    left_half = _dist(pts, LEFT_CHEEK, NOSE_TIP)
    right_half = _dist(pts, RIGHT_CHEEK, NOSE_TIP)
    symmetry = left_half / (right_half + 1e-6)

    left_eye_center = (pts[LEFT_EYE_OUTER] + pts[LEFT_EYE_INNER]) / 2.0
    right_eye_center = (pts[RIGHT_EYE_OUTER] + pts[RIGHT_EYE_INNER]) / 2.0
    left_iris_off = (pts[LEFT_IRIS_CENTER] - left_eye_center) / (interocular + 1e-6)
    right_iris_off = (pts[RIGHT_IRIS_CENTER] - right_eye_center) / (interocular + 1e-6)

    return np.array([
        left_ear, right_ear,
        mouth_ar,
        left_brow, right_brow,
        jaw_width,
        symmetry,
        left_iris_off[0], left_iris_off[1],
        right_iris_off[0], right_iris_off[1],
    ], dtype=np.float32)
