"""
=============================================================================
DETERMINISTIC TIMELINE & STORYBOARD EDL VALIDATOR
=============================================================================
- Bàn kiểm duyệt toán học cho `timeline_edl.json` do Agent (AGY) biên soạn.
- Kiểm tra tức thì (< 5ms):
  1. Ràng buộc cứng Zero-Loop / Zero-Freeze (`shot_duration <= clip_duration`).
  2. Nhịp dựng Pacing (`min_shot_dur <= shot_duration <= max_shot_dur`).
  3. Tính liên tục không hở đen (`continuity_gaps == 0`).
  4. Khoảng cách lặp lại tối thiểu giữa 2 lần dùng cùng 1 clip (`min_reuse_gap`).
=============================================================================
"""

import json
import os
from typing import Any, Dict, List, Optional


def validate_timeline_edl(
    edl_path: str,
    catalog_path: Optional[str] = None,
    min_shot_dur: float = 3.0,
    max_shot_dur: float = 7.5,
    min_reuse_gap_shots: int = 12,
) -> Dict[str, Any]:
    """
    Kiểm tra toàn diện kịch bản dựng `timeline_edl.json` và trả về chẩn đoán
    từng `shot_id` vi phạm để Agent tự động điều chỉnh.
    """
    if not os.path.exists(edl_path):
        raise FileNotFoundError(f"EDL file not found: {edl_path}")

    with open(edl_path, "r", encoding="utf-8") as f:
        edl_data = json.load(f)

    catalog_map: Dict[str, Dict[str, Any]] = {}
    if catalog_path and os.path.exists(catalog_path):
        with open(catalog_path, "r", encoding="utf-8") as f:
            cat = json.load(f)
        for c in cat.get("clips") or []:
            cid = str(c.get("clip_id") or c.get("name") or "")
            if cid:
                catalog_map[cid] = c

    entries = (
        edl_data.get("timeline")
        or edl_data.get("edl")
        or edl_data.get("shots")
        or []
    )
    zero_loop_violations: List[Dict[str, Any]] = []
    pacing_warnings: List[Dict[str, Any]] = []
    continuity_gaps: List[Dict[str, Any]] = []
    reuse_warnings: List[Dict[str, Any]] = []
    missing_clips: List[Dict[str, Any]] = []

    last_seen_index: Dict[str, int] = {}
    prev_end: Optional[float] = None

    for idx, item in enumerate(entries):
        shot_id = str(item.get("shot_id") or f"shot_{idx + 1:03d}")
        clip_id = str(item.get("clip_id") or "")
        st = float(item.get("start") or 0.0)
        en = float(item.get("end") or (st + float(item.get("duration") or 0.0)))
        dur = round(float(item.get("duration") or (en - st)), 3)

        clip_in = float(item.get("clip_in") or 0.0)
        clip_out = float(item.get("clip_out") or (clip_in + dur))
        cut_span = round(clip_out - clip_in, 3)

        cat_clip = catalog_map.get(clip_id)
        clip_dur = float(
            item.get("clip_duration")
            or (cat_clip.get("duration") if cat_clip else 0.0)
            or 0.0
        )

        if not clip_id or (catalog_map and clip_id not in catalog_map and clip_dur <= 0):
            missing_clips.append({
                "shot_id": shot_id,
                "clip_id": clip_id,
                "reason": "clip_id_not_found_in_catalog",
            })

        # 1. Zero-Loop / Zero-Freeze Hard Check
        if clip_dur > 0 and (dur > clip_dur + 0.05 or cut_span > clip_dur + 0.05 or clip_out > clip_dur + 0.05):
            zero_loop_violations.append({
                "shot_id": shot_id,
                "clip_id": clip_id,
                "shot_duration": dur,
                "clip_in": clip_in,
                "clip_out": clip_out,
                "clip_duration": clip_dur,
                "deficit_sec": round(max(dur - clip_dur, clip_out - clip_dur), 3),
            })

        # 2. Pacing Bounds Check
        if dur < min_shot_dur or dur > max_shot_dur:
            pacing_warnings.append({
                "shot_id": shot_id,
                "duration": dur,
                "allowed_range": [min_shot_dur, max_shot_dur],
            })

        # 3. Timeline Continuity Check
        if prev_end is not None and abs(st - prev_end) > 0.06:
            continuity_gaps.append({
                "shot_id": shot_id,
                "expected_start": round(prev_end, 3),
                "actual_start": round(st, 3),
                "gap_sec": round(st - prev_end, 3),
            })
        prev_end = en

        # 4. Clip Reuse Distance Check
        if clip_id:
            if clip_id in last_seen_index:
                dist = idx - last_seen_index[clip_id]
                if dist < min_reuse_gap_shots:
                    reuse_warnings.append({
                        "shot_id": shot_id,
                        "clip_id": clip_id,
                        "shots_since_last_use": dist,
                        "min_required_gap": min_reuse_gap_shots,
                    })
            last_seen_index[clip_id] = idx

    durations = [float(x.get("duration") or 0.0) for x in entries]
    has_nonpositive_dur = any(d <= 0.0 for d in durations)
    zero_loop_passed = (
        len(entries) > 0
        and not has_nonpositive_dur
        and len(zero_loop_violations) == 0
        and len(missing_clips) == 0
    )
    valid = zero_loop_passed and len(continuity_gaps) == 0

    return {
        "status": "ok",
        "valid": valid,
        "edl_path": edl_path,
        "total_shots": len(entries),
        "unique_clips": len(last_seen_index),
        "min_shot_duration": round(min(durations), 2) if durations else 0.0,
        "max_shot_duration": round(max(durations), 2) if durations else 0.0,
        "avg_shot_duration": round(sum(durations) / max(1, len(durations)), 2),
        "zero_loop_passed": zero_loop_passed,
        "zero_loop_violations": zero_loop_violations,
        "missing_clips": missing_clips,
        "continuity_gaps": continuity_gaps,
        "pacing_warnings": pacing_warnings,
        "reuse_warnings": reuse_warnings,
    }
