"""
=============================================================================
MULTIMODAL B-ROLL SEMANTIC TAGGER (ANTIGRAVITY OAUTH LLM)
=============================================================================
- Gửi ảnh lưới Contact Sheet 3x3 + tên file gốc lên Antigravity Multimodal LLM.
- Phân loại chính xác: mùa (winter/snow, spring/sakura, summer, autumn),
  thời điểm (day, dusk, night), bối cảnh (urban, shrine, nature, food, train,
  fishing village, volcano, industrial), và danh sách thực thể thị giác.
=============================================================================
"""

import asyncio
import json
import logging
import os
import re
from typing import Any, Dict, List, Optional

from core.oauth_llm_client import oauth_llm_client

logger = logging.getLogger("VideoDirector.BrollTagger")

TAGGING_SYSTEM_PROMPT = (
    "You are a Master Documentary Cinematographer and Visual Archivist. "
    "Analyze the 3x3 video contact sheet image and its filename. "
    "Return ONLY a single raw JSON object (no markdown commentary) with exact keys:\n"
    "{\n"
    '  "visual_category": "urban_density | transit_train | food_craft | shrine_temple | winter_snow | fishing_coastal | mountain_volcano | rural_farming | nature_scenic | people_routine",\n'
    '  "season": "winter | spring | summer | autumn | all_season",\n'
    '  "time_of_day": "day | dusk_dawn | night",\n'
    '  "camera_motion": "aerial_drone | slow_pan | static_tripod | tracking_shot | close_up",\n'
    '  "subjects": ["keyword1", "keyword2", "keyword3", "keyword4", "keyword5"],\n'
    '  "semantic_summary": "One concise sentence describing exactly what is visible in the video frames.",\n'
    '  "best_in_offset": 0.5\n'
    "}"
)


def infer_deterministic_tags_from_filename(clip_id: str) -> Dict[str, Any]:
    """Bóc tách từ khóa nền tảng từ tên file chuẩn stock footage làm neo ngữ nghĩa."""
    slug = re.sub(r"[-_]\d+[-_]?full[-_]?hd.*|\.mp4|\.mov", "", clip_id.lower())
    tokens = [t for t in re.split(r"[-_\s]+", slug) if len(t) > 2 and not t.isdigit()]

    season = "all_season"
    if any(w in slug for w in ["snow", "snowy", "snowing", "snowfall", "winter", "niseko", "shirakawa", "looking-over-sno"]):
        season = "winter"
    elif any(w in slug for w in ["cherry", "blossom", "blossoms", "sakura", "spring", "hirosaki"]):
        season = "spring"
    elif any(w in slug for w in ["autumn", "fall", "maple"]):
        season = "autumn"

    time_of_day = "day"
    if any(w in tokens for w in ["night", "neon", "evening", "illuminated", "dark"]):
        time_of_day = "night"
    elif any(w in tokens for w in ["dusk", "sunset", "sunrise", "dawn", "twilight"]):
        time_of_day = "dusk_dawn"

    category = "nature_scenic"
    if season == "winter":
        category = "winter_snow"
    elif any(w in tokens for w in ["takoyaki", "ramen", "sushi", "food", "cooking", "chef", "market", "izakaya"]):
        category = "food_craft"
    elif any(w in tokens for w in ["train", "bullet", "shinkansen", "railway", "station", "subway", "commuter"]):
        category = "transit_train"
    elif any(w in tokens for w in ["shrine", "temple", "pagoda", "torii", "tori", "nachi", "monk", "buddha", "forest"]):
        category = "shrine_temple"
    elif any(w in tokens for w in ["ine", "fishing", "boat", "harbor", "coast", "coastal", "sea", "ocean", "island", "port"]):
        category = "fishing_coastal"
    elif any(w in tokens for w in ["volcano", "sakurajima", "fuji", "mountain", "mountains", "crater", "ridge", "alps"]):
        category = "mountain_volcano"
    elif any(w in tokens for w in ["rice", "terrace", "terraces", "farm", "farming", "bamboo", "rural", "village"]):
        category = "rural_farming"
    elif any(w in tokens for w in ["tokyo", "shibuya", "shinjuku", "osaka", "city", "skyscraper", "crossing", "street", "urban", "downtown", "vending"]):
        category = "urban_density"

    return {
        "visual_category": category,
        "season": season,
        "time_of_day": time_of_day,
        "camera_motion": "aerial_drone" if any(w in tokens for w in ["aerial", "drone", "skyline", "view", "panorama"]) else "cinematic_shot",
        "subjects": tokens[:10],
        "semantic_summary": " ".join(tokens).capitalize(),
        "best_in_offset": 0.4,
    }


async def _enrich_single_clip(
    clip: Dict[str, Any],
    sem: asyncio.Semaphore,
    use_llm_vision: bool = True,
) -> Dict[str, Any]:
    base_tags = infer_deterministic_tags_from_filename(clip["clip_id"])

    # Nếu đã có semantic_enriched hợp lệ thì giữ nguyên
    if clip.get("llm_enriched") and clip.get("subjects"):
        return clip

    if not use_llm_vision or not clip.get("contact_sheet") or not os.path.exists(clip["contact_sheet"]):
        clip.update(base_tags)
        clip["llm_enriched"] = False
        return clip

    async with sem:
        prompt = (
            f"Analyze this 3x3 contact sheet for video clip '{clip['clip_id']}' "
            f"(duration: {clip['duration']}s). Identify exact visual contents, season, time of day, "
            "camera style, and specific Japanese geography/cultural elements."
        )
        try:
            raw_resp = await oauth_llm_client.generate_multimodal(
                prompt=prompt,
                image_path=clip["contact_sheet"],
                system_instruction=TAGGING_SYSTEM_PROMPT,
                max_output_tokens=2048,
                temperature=0.1,
            )
            llm_data = oauth_llm_client.extract_json(raw_resp)
            # Merge filename keywords with LLM visual keywords so neither is lost
            merged_subjects = list(dict.fromkeys(
                [str(s).lower() for s in llm_data.get("subjects", [])] + base_tags["subjects"]
            ))
            clip["visual_category"] = llm_data.get("visual_category") or base_tags["visual_category"]
            clip["season"] = llm_data.get("season") or base_tags["season"]
            clip["time_of_day"] = llm_data.get("time_of_day") or base_tags["time_of_day"]
            clip["camera_motion"] = llm_data.get("camera_motion") or base_tags["camera_motion"]
            clip["subjects"] = merged_subjects[:16]
            clip["semantic_summary"] = llm_data.get("semantic_summary") or base_tags["semantic_summary"]
            clip["best_in_offset"] = float(llm_data.get("best_in_offset") or 0.4)
            clip["llm_enriched"] = True
        except Exception as e:
            logger.warning(f"LLM vision fallback for {clip['clip_id']}: {e}")
            clip.update(base_tags)
            clip["llm_enriched"] = False

    return clip


async def enrich_catalog_async(
    catalog_path: str,
    concurrency: int = 5,
    use_llm_vision: bool = True,
) -> Dict[str, Any]:
    """Làm giàu ngữ nghĩa toàn bộ catalog bằng Antigravity Multimodal OAuth."""
    with open(catalog_path, "r", encoding="utf-8") as f:
        catalog = json.load(f)

    sem = asyncio.Semaphore(concurrency)
    clips = catalog.get("clips", [])
    tasks = [_enrich_single_clip(c, sem, use_llm_vision=use_llm_vision) for c in clips]
    enriched_clips = await asyncio.gather(*tasks)

    catalog["clips"] = enriched_clips
    catalog["llm_enriched_count"] = sum(1 for c in enriched_clips if c.get("llm_enriched"))

    with open(catalog_path, "w", encoding="utf-8") as f:
        json.dump(catalog, f, indent=2, ensure_ascii=False)

    return catalog
