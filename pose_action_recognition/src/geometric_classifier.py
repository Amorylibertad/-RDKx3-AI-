"""
Geometric rule-based action classifier for common robot-facing actions.
"""
from src.constants import Action, ActionResult
from src.features import FeatureVector

def classify(fv: FeatureVector, h: int, w: int) -> ActionResult:
    if not fv.has_person:
        return ActionResult(Action.UNKNOWN, 0.0)

    ba = fv.body_angle; hhr = fv.hip_height_ratio
    mhd = fv.min_hand_head_dist; acr = fv.arm_cross_ratio
    lwa = fv.lw_above_shoulder; rwa = fv.rw_above_shoulder
    lea = fv.l_elbow_angle; rea = fv.r_elbow_angle
    hv = abs(fv.hip_velocity); bar = fv.body_aspect_ratio
    wm = fv.waving_motion
    left_inward = getattr(fv, "left_arm_inward", 0.0)
    right_inward = getattr(fv, "right_arm_inward", 0.0)
    hug_cross_count = getattr(fv, "hug_cross_count", 0)
    wrists_in_torso_band = getattr(fv, "wrists_in_torso_band", False)
    norm = max(w, h) * 0.5
    both_bent = (lea < 150) and (rea < 150)
    upper_body_visible = fv.has_head and fv.has_shoulders
    torso_visible = fv.has_shoulders and fv.has_hips
    lower_body_visible = fv.lower_body_points >= 2 or (fv.has_knees and fv.has_ankles)
    lying_shape = bar < 0.9 and fv.bbox_width_ratio > 0.35
    fall_visible = torso_visible and (lower_body_visible or lying_shape)

    scores = {a: 0.0 for a in [Action.STANDING, Action.SITTING, Action.FALLING,
              Action.TOUCHING_HEAD, Action.HUGGING, Action.WAVING]}

    # === FALLING ===
    fs = 0.0
    fall_pose = lying_shape and ba > 55
    if bar < 0.75: fs += 0.8
    elif bar < 0.9: fs += 0.45
    if fall_pose and hhr > 0.68: fs += 0.4
    if fall_pose and hhr > 0.85: fs = max(fs, 0.9)
    if ba > 60: fs += 0.45
    elif ba > 45: fs += 0.2
    if fall_pose and hv > 0.15: fs = max(fs, 0.75)
    scores[Action.FALLING] = min(1.0, fs) if fall_pose and fall_visible else 0.0

    # === STANDING ===
    ss = 0.0
    if ba < 18: ss += 0.3
    if hhr < 0.55: ss += 0.25
    elif hhr < 0.62: ss += 0.1
    if hv < 0.05: ss += 0.1
    if not lwa and not rwa: ss += 0.1
    if bar > 2.0: ss += 0.15
    scores[Action.STANDING] = min(1.0, ss)

    # === SITTING ===
    sis = 0.0
    sitting_pose = (
        torso_visible
        and lower_body_visible
        and not lying_shape
        and ba < 35
        and hhr >= 0.50
        and 0.9 <= bar <= 2.3
    )
    if sitting_pose:
        sis += 0.35
        sis += 0.15
        if 0.55 <= hhr <= 0.82: sis += 0.2
        if 1.0 <= bar <= 1.9: sis += 0.15
        if fv.bbox_height_ratio < 0.75: sis += 0.1
        if hv < 0.08: sis += 0.05
    scores[Action.SITTING] = min(0.9, sis)

    # === TOUCHING HEAD ===
    hs = 0.0
    if upper_body_visible and ba < 35:
        left_touch = (
            fv.has_left_wrist and fv.has_left_elbow
            and fv.lh_hd < norm * 0.22
            and lea < 155
        )
        right_touch = (
            fv.has_right_wrist and fv.has_right_elbow
            and fv.rh_hd < norm * 0.22
            and rea < 155
        )
        if left_touch or right_touch:
            hs += 0.55
            if mhd < norm * 0.15: hs += 0.25
            if (left_touch and lwa) or (right_touch and rwa): hs += 0.15
            if lea < 120 or rea < 120: hs += 0.15
    scores[Action.TOUCHING_HEAD] = min(1.0, hs)

    # === HUGGING ===
    hus = 0.0
    arms_visible = fv.has_left_wrist and fv.has_right_wrist and fv.has_left_elbow and fv.has_right_elbow
    bilateral_inward = min(left_inward, right_inward) > 0.16
    strong_inward = max(left_inward, right_inward) > 0.38
    crossed_chest = (
        upper_body_visible
        and arms_visible
        and ba < 30
        and both_bent
        and wrists_in_torso_band
        and bilateral_inward
        and strong_inward
        and hug_cross_count >= 1
    )
    if crossed_chest:
        hus += 0.42
        hus += min(0.28, acr * 0.55)
        hus += 0.12 if hug_cross_count == 1 else 0.22
        if lea < 125 and rea < 125:
            hus += 0.12
        if mhd < norm * 0.60:
            hus += 0.08
    hus = min(1.0, hus)
    scores[Action.HUGGING] = hus
    if hus >= 0.55:
        # Standing describes the base posture, but a deliberate crossed-arm
        # gesture should win while it remains visible.
        scores[Action.STANDING] *= 0.35

    # === WAVING ===
    ws = 0.0
    if upper_body_visible and ba < 25:
        raised = lwa or rwa
        one_hand_raised = (lwa and not rwa) or (rwa and not lwa)
        hand_clear_of_head = mhd > norm * 0.25
        wa_elb = lea if lwa else rea if rwa else 180
        good_wave_pose = raised and one_hand_raised and hand_clear_of_head and 50 < wa_elb < 165
        if good_wave_pose:
            ws += 0.5
        if good_wave_pose and 60 < wa_elb < 150: ws += 0.25
        if good_wave_pose and norm * 0.25 < mhd < norm * 0.7: ws += 0.15
        if wm > 0.04:
            ws += min(0.3, wm * 8.0)
    scores[Action.WAVING] = min(1.0, ws)

    # === PICK BEST ===
    best_a, best_s = Action.UNKNOWN, 0.0
    for a, s in scores.items():
        if s > best_s: best_a, best_s = a, s

    if best_s < 0.35:
        if ba < 30 and hhr < 0.65:
            best_a, best_s = Action.STANDING, 0.5
        else:
            best_a, best_s = Action.UNKNOWN, 0.0

    return ActionResult(best_a, round(best_s, 3))
