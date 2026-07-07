"""
特征提取 - 从姿态关键点中提取用于动作分类的几何特征
"""
import numpy as np
from src.constants import (
    NOSE, LEFT_EYE, RIGHT_EYE, LEFT_EAR, RIGHT_EAR,
    LEFT_SHOULDER, RIGHT_SHOULDER, LEFT_ELBOW, RIGHT_ELBOW,
    LEFT_WRIST, RIGHT_WRIST, LEFT_HIP, RIGHT_HIP,
    LEFT_KNEE, RIGHT_KNEE, LEFT_ANKLE, RIGHT_ANKLE,
    PoseResult, Keypoint,
)

def skp(kps, idx):
    kp = kps[idx]
    return np.array([kp.x, kp.y]) if kp.is_valid else None

def sdist(a, b):
    return None if (a is None or b is None) else float(np.linalg.norm(a - b))

def sang(vertex, p1, p2):
    if vertex is None or p1 is None or p2 is None: return None
    v1 = p1 - vertex; v2 = p2 - vertex
    n = np.linalg.norm(v1) * np.linalg.norm(v2)
    if n < 1e-6: return None
    return float(np.degrees(np.arccos(np.clip(np.dot(v1, v2) / n, -1.0, 1.0))))

class FeatureVector:
    def __init__(self):
        self.body_angle = 0.0
        self.hip_height_ratio = 0.5
        self.torso_length_ratio = 0.3
        self.shoulder_angle = 0.0
        self.min_hand_head_dist = 1.0
        self.lh_hd = 1.0; self.rh_hd = 1.0
        self.lw_above_shoulder = False; self.rw_above_shoulder = False
        self.arm_cross_ratio = 0.0
        self.left_arm_inward = 0.0; self.right_arm_inward = 0.0
        self.hug_cross_count = 0
        self.wrists_in_torso_band = False
        self.l_elbow_angle = 180.0; self.r_elbow_angle = 180.0
        self.hip_velocity = 0.0; self.body_angle_vel = 0.0; self.waving_motion = 0.0
        self.waving_dx = 0.0
        self.has_person = False; self._hip_y = None
        self.body_aspect_ratio = 2.0  # height/width, >1 for standing, <1 for lying
        self.valid_keypoints = 0
        self.has_shoulders = False
        self.head_points = 0
        self.has_head = False
        self.has_left_elbow = False
        self.has_right_elbow = False
        self.has_left_wrist = False
        self.has_right_wrist = False
        self.has_hips = False
        self.has_knees = False
        self.has_ankles = False
        self.lower_body_points = 0
        self.bbox_width_ratio = 0.0
        self.bbox_height_ratio = 0.0
        self._lw = None
        self._rw = None

def extract(pose: PoseResult, prev=None):
    kps = pose.keypoints; h, w = pose.frame_height, pose.frame_width
    fv = FeatureVector()
    if not pose.is_valid: return fv
    fv.has_person = True

    nose = skp(kps, NOSE)
    ls = skp(kps, LEFT_SHOULDER); rs = skp(kps, RIGHT_SHOULDER)
    le = skp(kps, LEFT_ELBOW); re = skp(kps, RIGHT_ELBOW)
    lw = skp(kps, LEFT_WRIST); rw = skp(kps, RIGHT_WRIST)
    lh = skp(kps, LEFT_HIP); rh = skp(kps, RIGHT_HIP)
    lk = skp(kps, LEFT_KNEE); rk = skp(kps, RIGHT_KNEE)
    la = skp(kps, LEFT_ANKLE); ra = skp(kps, RIGHT_ANKLE)

    fv.valid_keypoints = sum(1 for kp in kps if kp.is_valid)
    fv.has_shoulders = ls is not None and rs is not None
    fv.has_left_elbow = le is not None
    fv.has_right_elbow = re is not None
    fv.has_left_wrist = lw is not None
    fv.has_right_wrist = rw is not None
    fv.has_hips = lh is not None and rh is not None
    fv.has_knees = lk is not None or rk is not None
    fv.has_ankles = la is not None or ra is not None
    fv.lower_body_points = sum(p is not None for p in (lk, rk, la, ra))
    fv._lw = lw
    fv._rw = rw

    sm = (ls + rs) / 2 if (ls is not None and rs is not None) else None
    hm = (lh + rh) / 2 if (lh is not None and rh is not None) else None

    # 1. Body angle
    if sm is not None and hm is not None:
        tv = hm - sm; n = np.linalg.norm(tv)
        if n > 1e-6:
            fv.body_angle = float(np.degrees(np.arccos(np.clip(np.dot(tv, [0, 1]) / n, -1, 1))))
        fv.torso_length_ratio = float(n / h)

    # 2. Hip height ratio
    if hm is not None:
        fv.hip_height_ratio = float(hm[1] / h)
        fv._hip_y = float(hm[1])

    # 3. Hand-to-head distance
    hpts = []
    for idx in (NOSE, LEFT_EAR, RIGHT_EAR, LEFT_EYE, RIGHT_EYE):
        p = skp(kps, idx)
        if p is not None: hpts.append(p)
    fv.head_points = len(hpts)
    fv.has_head = fv.head_points >= 1

    if hpts:
        hc = np.mean(hpts, axis=0)
        if lw is not None:
            fv.lh_hd = float(np.linalg.norm(lw - hc))
            fv.min_hand_head_dist = fv.lh_hd
            fv.lw_above_shoulder = lw[1] < hc[1]
        if rw is not None:
            fv.rh_hd = float(np.linalg.norm(rw - hc))
            fv.min_hand_head_dist = min(fv.min_hand_head_dist, fv.rh_hd)
            fv.rw_above_shoulder = rw[1] < hc[1]
    else:
        if lw is not None and ls is not None:
            fv.lw_above_shoulder = lw[1] < ls[1]
        if rw is not None and rs is not None:
            fv.rw_above_shoulder = rw[1] < rs[1]

    # 4. Arm crossing (inward from own shoulder).
    # Project onto the shoulder axis instead of assuming left_shoulder.x <
    # right_shoulder.x. A front-facing person is commonly mirrored in camera
    # coordinates, which made the previous signed-x calculation return zero.
    if ls is not None and rs is not None:
        shoulder_vec = rs - ls
        sw = float(np.linalg.norm(shoulder_vec))
        if sw > 1e-6:
            shoulder_axis = shoulder_vec / sw
            if lw is not None:
                left_inward = float(np.dot(lw - ls, shoulder_axis) / sw)
                fv.left_arm_inward = max(0.0, min(1.5, left_inward))
            if rw is not None:
                right_inward = float(np.dot(rw - rs, -shoulder_axis) / sw)
                fv.right_arm_inward = max(0.0, min(1.5, right_inward))
            if lw is not None and rw is not None:
                inward_min = min(fv.left_arm_inward, fv.right_arm_inward)
                inward_mean = (fv.left_arm_inward + fv.right_arm_inward) * 0.5
                fv.arm_cross_ratio = min(1.0, 0.65 * inward_mean + 0.35 * inward_min)

                left_own = sdist(lw, ls)
                left_other = sdist(lw, rs)
                right_own = sdist(rw, rs)
                right_other = sdist(rw, ls)
                if left_own and left_other < left_own * 0.90:
                    fv.hug_cross_count += 1
                if right_own and right_other < right_own * 0.90:
                    fv.hug_cross_count += 1

    if sm is not None and hm is not None and lw is not None and rw is not None:
        torso_height = max(1.0, float(np.linalg.norm(hm - sm)))
        torso_top = min(sm[1], hm[1]) - torso_height * 0.22
        torso_bottom = max(sm[1], hm[1]) + torso_height * 0.18
        fv.wrists_in_torso_band = bool(
            torso_top <= lw[1] <= torso_bottom
            and torso_top <= rw[1] <= torso_bottom
        )

    # 5. Elbow angles
    el = sang(le, ls, lw); er = sang(re, rs, rw)
    if el is not None: fv.l_elbow_angle = el
    if er is not None: fv.r_elbow_angle = er

    # 6. Shoulder angle
    if ls is not None and rs is not None and sm is not None:
        sa = sang(sm, ls, rs)
        if sa is not None: fv.shoulder_angle = sa

    # 7. Body aspect ratio (height_span / width_span of all valid keypoints)
    valid_pts = []
    for i in range(17):
        p = skp(kps, i)
        if p is not None: valid_pts.append(p)
    if len(valid_pts) >= 4:
        xs = [p[0] for p in valid_pts]; ys = [p[1] for p in valid_pts]
        x_span = max(xs) - min(xs) + 1
        y_span = max(ys) - min(ys) + 1
        fv.body_aspect_ratio = float(y_span / x_span)
        fv.bbox_width_ratio = float(x_span / w)
        fv.bbox_height_ratio = float(y_span / h)

    # 8. Temporal
    if prev is not None and prev.has_person and prev._hip_y is not None and hm is not None:
        fv.hip_velocity = float(hm[1] - prev._hip_y)
    if prev is not None and prev.has_person:
        wrist_motions = []
        if lw is not None and prev._lw is not None:
            dx = float(lw[0] - prev._lw[0])
            dy = float(lw[1] - prev._lw[1])
            # Waving is primarily side-to-side. Ignore mostly vertical jitter.
            if abs(dx) > abs(dy) * 1.2:
                wrist_motions.append((abs(dx), dx))
        if rw is not None and prev._rw is not None:
            dx = float(rw[0] - prev._rw[0])
            dy = float(rw[1] - prev._rw[1])
            if abs(dx) > abs(dy) * 1.2:
                wrist_motions.append((abs(dx), dx))
        if wrist_motions:
            motion, dx = max(wrist_motions, key=lambda item: item[0])
            fv.waving_motion = motion / max(w, h)
            fv.waving_dx = dx / max(w, h)

    return fv



def to_array(fv, w, h, temporal=False):
    """Convert FeatureVector to 20-dim array for ML training.
    temporal=False: spatial features only (for single-frame capture)
    temporal=True: includes velocity features (for sequence data)
    """
    import numpy as np
    m = max(w, h) * 0.5
    ba = fv.body_angle; hhr = fv.hip_height_ratio
    mhd = fv.min_hand_head_dist; acr = fv.arm_cross_ratio
    lwa = fv.lw_above_shoulder; rwa = fv.rw_above_shoulder
    lea = fv.l_elbow_angle; rea = fv.r_elbow_angle
    bar = fv.body_aspect_ratio
    upright = 1.0 - ba / 90.0
    any_hand_up = float(lwa or rwa)
    elbow_asym = abs(lea - rea) / 180.0
    head_touch = (1.0 - mhd / (m + 1e-6)) * float(ba < 25)
    hug_pot = acr * (1.0 - mhd / (m + 1e-6))
    wave_l = float(lwa) * max(0.0, 1.0 - abs(lea - 90.0) / 90.0)
    wave_r = float(rwa) * max(0.0, 1.0 - abs(rea - 90.0) / 90.0)
    fall_pot = float(bar < 0.8) * (1.0 - hhr) + float(ba > 30) * (ba / 90.0)
    feats = [
        ba / 90.0, hhr, fv.torso_length_ratio * 10, fv.shoulder_angle / 180.0,
        mhd / m, fv.lh_hd / m, fv.rh_hd / m, lwa, rwa, acr,
        lea / 180.0, rea / 180.0, bar / 5.0, upright, any_hand_up,
        elbow_asym, head_touch, hug_pot, wave_l + wave_r, fall_pot,
    ]
    if temporal:
        feats += [fv.hip_velocity / (h * 0.1 + 1e-6), fv.body_angle_vel / 45.0, fv.waving_motion / (m * 0.2)]
    return np.array(feats[:20], dtype=np.float32)
