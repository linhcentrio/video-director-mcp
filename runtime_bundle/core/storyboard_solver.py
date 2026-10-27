"""
=============================================================================
DETERMINISTIC + MULTIMODAL STORYBOARD SOLVER (ZERO-LOOP & 1:1 SEMANTIC MATCH)
=============================================================================
- Giải bài toán gán B-roll clip cho từng Shot (4.0s - 6.5s).
- Cam kết 100% Zero Jump-Cut Loop: clip.max_clean_duration >= shot.duration.
- Hệ thống từ điển neo ngữ nghĩa (Visual Semantic Anchors) kết hợp điểm
  tương đồng Multimodal Tags để đảm bảo:
  + Nhắc tới Takoyaki -> cảnh làm bánh Takoyaki
  + Nhắc tới Snow/Winter -> cảnh tuyết rơi Shirakawa-go / Niseko / Yamanaka Onsen
  + Nhắc tới Shrine hidden in a forest -> cảnh đền/chùa trong rừng (Torii / Nachi)
  + Nhắc tới Bullet train / on time -> cảnh tàu Shinkansen
  + Nhắc tới Fishing town / sea -> cảnh làng chài Ine-cho / cảng biển
  + Nhắc tới Active volcano -> cảnh núi lửa Sakurajima / miệng núi lửa
=============================================================================
"""

import json
import os
import re
from typing import Any, Dict, List, Optional, Set, Tuple


# Các luật neo ngữ nghĩa ưu tiên tuyệt đối (Semantic Priority Rules)
SEMANTIC_ANCHOR_RULES: List[Dict[str, Any]] = [
    {
        "name": "opening_establishing_fuji",
        "shot_indices": [0],
        "prefer_keywords": ["fuji", "skyline", "dusk", "aerial", "mountain"],
        "forbid_keywords": ["takoyaki", "sign", "closeup", "vending"],
        "bonus": 120.0,
    },
    {
        "name": "takoyaki_street_food",
        "narration_triggers": ["takoyaki", "food is prepared", "food", "cooked", "snack", "batter", "octopus"],
        "prefer_keywords": ["takoyaki", "cooking", "food", "chef", "street", "osaka"],
        "category_boost": "food_craft",
        "bonus": 190.0,
    },
    {
        "name": "night_city_glowing",
        "narration_triggers": ["glowing at night", "city glowing", "neon streets", "ring of dark peaks"],
        "prefer_keywords": ["night", "shibuya", "shinjuku", "evening", "skyscrapers", "illuminated", "cityscape", "timelapse"],
        "forbid_keywords": ["snow", "shirakawa", "morning", "sunrise"],
        "category_boost": "urban_density",
        "bonus": 175.0,
    },
    {
        "name": "winter_snow_adaptation",
        "narration_triggers": ["snow-covered", "snow", "winter", "adapted to winter"],
        "prefer_keywords": ["snow", "snowing", "snowy", "snowfall", "winter", "shirakawa", "niseko", "onsen"],
        "forbid_keywords": ["cherry", "blossom", "sakura", "summer", "beach"],
        "category_boost": "winter_snow",
        "season_must": "winter",
        "bonus": 210.0,
    },
    {
        "name": "forest_shrine_pagoda",
        "narration_triggers": ["shrine hidden in a forest", "shrine", "ancient temples", "older than memory", "sacred", "rituals that calm"],
        "prefer_keywords": ["seigantoji", "nachi", "shrine", "tori", "torii", "forest", "pagoda", "temple", "kiyomizu"],
        "forbid_keywords": ["shibuya", "train", "neon", "takoyaki", "fishing", "snow"],
        "category_boost": "shrine_temple",
        "bonus": 175.0,
    },
    {
        "name": "bullet_train_precision",
        "narration_triggers": ["bullet train", "trains arrive on time", "train system", "train lines", "railway", "transit"],
        "prefer_keywords": ["bullet", "train", "shinkansen", "railway", "station", "track", "passing", "ochanomizu"],
        "category_boost": "transit_train",
        "bonus": 165.0,
    },
    {
        "name": "fishing_coastal_village",
        "narration_triggers": ["between mountains and sea", "fishing town", "peaceful coastline", "coastlines", "ports", "edge of the pacific", "islands"],
        "prefer_keywords": ["ine-cho", "ine", "fishing", "harbor", "coastal", "sea", "enoshima", "kamakura", "mikasa", "shore", "inland-sea"],
        "category_boost": "fishing_coastal",
        "bonus": 155.0,
    },
    {
        "name": "volcano_tectonic_hazard",
        "narration_triggers": ["volcano", "volcanic", "eruption", "tectonic", "earthquake", "fault", "seismic", "ash", "crater"],
        "prefer_keywords": ["volcano", "sakurajima", "crater", "smoke", "fuji", "mountain", "peaks"],
        "category_boost": "mountain_volcano",
        "bonus": 150.0,
    },
    {
        "name": "mountain_spine_geography",
        "narration_triggers": ["mountains", "mountainous", "seventy percent", "terrain", "steep", "valleys", "forested", "slopes"],
        "prefer_keywords": ["mountain", "mountains", "alps", "valley", "forest", "ridge", "aerial", "fuji", "landscape"],
        "category_boost": "mountain_volcano",
        "bonus": 110.0,
    },
    {
        "name": "rice_farming_terraces",
        "narration_triggers": ["farming", "agriculture", "rice", "fields", "arable", "soil", "harvest", "rural", "villages"],
        "prefer_keywords": ["rice", "terrace", "terraces", "farm", "farming", "field", "rural", "countryside", "village"],
        "category_boost": "rural_farming",
        "bonus": 130.0,
    },
    {
        "name": "urban_density_architecture",
        "narration_triggers": ["crowded", "dense", "density", "tokyo", "cities", "megacity", "apartments", "narrow", "streets", "neon", "modern"],
        "prefer_keywords": ["tokyo", "shinjuku", "shibuya", "city", "skyscrapers", "buildings", "crossing", "urban", "street", "downtown"],
        "category_boost": "urban_density",
        "bonus": 100.0,
    },
    {
        "name": "cherry_blossom_spring",
        "narration_triggers": ["cherry blossom", "blossoms", "spring", "ephemeral", "beauty"],
        "prefer_keywords": ["cherry", "blossom", "blossoms", "sakura", "hirosaki", "spring"],
        "bonus": 130.0,
    },
]


def _tokenize(text: str) -> Set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", text.lower()) if len(w) > 2}


def score_clip_for_shot(
    clip: Dict[str, Any],
    shot: Dict[str, Any],
    shot_idx: int,
    used_clip_ids: Set[str],
    last_used_at: Dict[str, int],
    prev_category: Optional[str],
) -> float:
    """Tính điểm khớp giữa một Shot và một Clip B-roll."""
    # Ràng buộc cứng #1: ZERO LOOP (Clip phải đủ dài cho Shot)
    max_clean = float(clip.get("max_clean_duration") or max(1.0, float(clip.get("duration", 0.0)) - 0.5))
    if max_clean < shot["duration"]:
        return -1e9

    cid = str(clip.get("clip_id") or clip.get("name") or "")
    # Ưu tiên tuyệt đối nếu Agent (AGY) chỉ định trực tiếp clip_id cho shot này
    agent_pref = str(shot.get("preferred_clip_id") or shot.get("clip_id") or "").strip()
    if agent_pref and (cid == agent_pref or agent_pref in cid):
        return 10000.0

    # Không lặp lại clip ở các shot gần nhau
    if cid in last_used_at and (shot_idx - last_used_at[cid]) < 30:
        return -1e8

    score = 0.0
    # Ưu tiên tuyệt đối clip chưa từng dùng
    if cid not in used_clip_ids:
        score += 65.0
    else:
        score -= 80.0

    # Ưu tiên clip cùng thư mục phần (intro vs part1), nhưng cho phép mượn chéo nếu ngữ nghĩa cực khớp
    chapter_str = str(shot.get("chapter") or ("intro" if int(shot.get("part", 1)) == 1 else "part1"))
    if clip.get("folder", "").lower().startswith(chapter_str.lower()):
        score += 18.0

    narration_lower = str(shot.get("narration_context") or shot.get("spoken_text") or "").lower()
    narration_tokens = _tokenize(narration_lower)

    sem = clip.get("semantic") or {}
    clip_text = " ".join([
        cid,
        str(clip.get("visual_category") or sem.get("category") or ""),
        str(clip.get("season") or sem.get("season") or ""),
        str(clip.get("semantic_summary") or sem.get("summary") or ""),
        " ".join(clip.get("subjects") or sem.get("subjects") or []),
    ]).lower()
    clip_tokens = _tokenize(clip_text)

    # Nếu Agent truyền từ khóa thị giác (agent_visual_keywords), cộng điểm ưu tiên cao
    agent_kws = shot.get("agent_visual_keywords") or []
    if isinstance(agent_kws, str):
        agent_kws = [agent_kws]
    for akw in agent_kws:
        if str(akw).lower() in clip_text:
            score += 95.0

    # Điểm giao thoa từ vựng trực tiếp
    overlap = narration_tokens.intersection(clip_tokens)
    score += len(overlap) * 16.0

    # Áp dụng các luật Semantic Anchor Rules
    for rule in SEMANTIC_ANCHOR_RULES:
        matched_rule = False
        if "shot_indices" in rule and shot_idx in rule["shot_indices"]:
            matched_rule = True
        elif "narration_triggers" in rule:
            if any(trig in narration_lower for trig in rule["narration_triggers"]):
                matched_rule = True

        if matched_rule:
            pref_hits = sum(1 for kw in rule.get("prefer_keywords", []) if kw in clip_text)
            forbid_hits = sum(1 for kw in rule.get("forbid_keywords", []) if kw in clip_text)
            if pref_hits > 0:
                score += rule["bonus"] + (pref_hits * 22.0)
            if forbid_hits > 0:
                score -= 200.0
            if rule.get("category_boost") and clip.get("visual_category") == rule["category_boost"]:
                score += 45.0
            if rule.get("season_must"):
                if clip.get("season") == rule["season_must"]:
                    score += 80.0
                else:
                    score -= 150.0

    # Chống đặt cảnh tuyết mùa đông vào đoạn không nói về mùa đông/núi cao
    if clip.get("season") == "winter" and not any(
        w in narration_lower for w in ["snow", "winter", "cold", "north", "mountain", "extreme", "climate", "weather", "adapted"]
    ):
        score -= 75.0

    # Khuyến khích đa dạng hóa góc máy/danh mục nhẹ giữa 2 shot liền kề
    if prev_category and clip.get("visual_category") == prev_category:
        score -= 4.0

    # Ưu tiên nhẹ các clip 4K có thời lượng dư dả mượt mà
    headroom = clip["max_clean_duration"] - shot["duration"]
    score += min(headroom, 8.0) * 0.8

    return score


def solve_storyboard(
    beats_path: str,
    catalog_path: str,
    output_edl_path: str,
) -> Dict[str, Any]:
    """Giải bài toán ghép nối toàn bộ Shots với kho B-roll Clips."""
    with open(beats_path, "r", encoding="utf-8") as f:
        beats_data = json.load(f)
    with open(catalog_path, "r", encoding="utf-8") as f:
        catalog_data = json.load(f)

    shots = beats_data.get("shots", [])
    clips = catalog_data.get("clips", [])
    if not shots or not clips:
        raise ValueError("Empty shots or clips in storyboard solver")

    used_clip_ids: Set[str] = set()
    last_used_at: Dict[str, int] = {}
    clip_use_count: Dict[str, int] = {}
    solved_shots: List[Dict[str, Any]] = []
    prev_cat: Optional[str] = None

    for idx, shot in enumerate(shots):
        best_clip = None
        best_score = -1e12

        for clip in clips:
            sc = score_clip_for_shot(clip, shot, idx, used_clip_ids, last_used_at, prev_cat)
            if sc > best_score:
                best_score = sc
                best_clip = clip

        if best_clip is None or best_score <= -1e8:
            # Fallback an toàn: chọn bất kỳ clip nào đủ độ dài có thời lượng lớn nhất
            valid_Length_clips = [c for c in clips if c["max_clean_duration"] >= shot["duration"]]
            if not valid_Length_clips:
                valid_Length_clips = sorted(clips, key=lambda c: c["duration"], reverse=True)
            best_clip = valid_Length_clips[idx % len(valid_Length_clips)]

        cid = best_clip["clip_id"]
        use_num = clip_use_count.get(cid, 0)
        clip_use_count[cid] = use_num + 1
        used_clip_ids.add(cid)
        last_used_at[cid] = idx
        prev_cat = best_clip.get("visual_category")

        # Tính in_point an toàn sao cho in_point + shot.duration <= clip.duration - 0.1
        base_offset = float(best_clip.get("best_in_offset", 0.4))
        max_start = max(0.0, best_clip["duration"] - shot["duration"] - 0.15)
        if use_num == 0:
            in_point = min(base_offset, max_start)
        else:
            # Nếu phải dùng lần 2, lấy phần nửa sau của clip để không trùng khung hình
            in_point = min(max_start, max(base_offset, best_clip["duration"] - shot["duration"] - 0.3))

        in_point = round(max(0.0, in_point), 2)
        out_point = round(in_point + shot["duration"], 2)

        narr_text = str(shot.get("narration_context") or shot.get("spoken_text") or "")
        solved_shots.append({
            **shot,
            "narration_context": narr_text,
            "spoken_text": narr_text,
            "clip_id": cid,
            "clip_path": best_clip.get("path", ""),
            "clip_duration": best_clip["duration"],
            "clip_total_duration": best_clip["duration"],
            "clip_in": in_point,
            "clip_out": out_point,
            "in_point": in_point,
            "out_point": out_point,
            "visual_category": best_clip.get("visual_category") or (best_clip.get("semantic") or {}).get("category", "unknown"),
            "season": best_clip.get("season") or (best_clip.get("semantic") or {}).get("season", "all_season"),
            "semantic_summary": best_clip.get("semantic_summary") or (best_clip.get("semantic") or {}).get("summary", ""),
            "match_score": round(best_score, 1),
            "zero_loop_verified": (in_point + shot["duration"]) <= (best_clip["duration"] + 0.05),
        })

    edl = {
        "project_title": "JAPAN: A Country Built Around Pressure and Precision",
        "audio_path": beats_data["audio_path"],
        "total_duration": beats_data["total_duration"],
        "part2_start_time": beats_data.get("part2_start_time", 164.04),
        "total_shots": len(solved_shots),
        "unique_clips_used": len(used_clip_ids),
        "zero_loop_all_passed": all(s["zero_loop_verified"] for s in solved_shots),
        "captions": beats_data.get("captions", []),
        "timeline": solved_shots,
    }

    os.makedirs(os.path.dirname(os.path.abspath(output_edl_path)), exist_ok=True)
    with open(output_edl_path, "w", encoding="utf-8") as f:
        json.dump(edl, f, indent=2, ensure_ascii=False)

    return edl
