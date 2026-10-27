"""
=============================================================================
CINEMATIC TYPOGRAPHY & ASS SUBTITLE GENERATOR (PLANET VISTA 4K STYLE)
=============================================================================
- Thiết kế Title mở đầu sang trọng trên nền cảnh toàn núi Phú Sĩ (dãn chữ \fsp,
  hiệu ứng mờ \fad, đặt tại vùng thoáng phía trên không đè lên phụ đề).
- Thiết kế phụ đề (DocSubtitle) thanh thoát, viền mảnh có bóng đổ nhẹ
  (BorderStyle=1, KHÔNG dùng hộp nền đen đục che khung hình).
=============================================================================
"""

import os
from typing import Any, Dict, List


def _sec_to_ass_time(sec: float) -> str:
    sec = max(0.0, float(sec))
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = int(sec % 60)
    cs = int(round((sec - int(sec)) * 100))
    if cs >= 100:
        cs = 99
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _escape_ass_text(text: str) -> str:
    return text.replace("\\", "").replace("{", "(").replace("}", ")").strip()


def generate_cinematic_ass(
    edl_data: Dict[str, Any],
    output_ass_path: str,
) -> str:
    """Sinh file .ass chứa Opening Title, Chapter Title, Lower-third Location Tags và Subtitles."""
    part2_start = float(edl_data.get("part2_start_time", 164.04))
    captions: List[Dict[str, Any]] = edl_data.get("captions", [])

    header = """[Script Info]
Title: JAPAN - Pressure and Precision Documentary
ScriptType: v4.00+
PlayResX: 1920
PlayResY: 1080
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: DocSubtitle,Georgia,42,&H00F2F7FA,&H000000FF,&H44080808,&H66000000,0,0,0,0,100,100,0.6,0,1,2.0,1.5,2,140,140,62,1
Style: HeroTitleMain,Georgia,96,&H00FFFFFF,&H000000FF,&H55000000,&H77000000,1,0,0,0,100,100,18.0,0,1,2.2,2.5,8,100,100,210,1
Style: HeroTitleSub,Georgia,32,&H00B8E2F2,&H000000FF,&H55000000,&H77000000,0,0,0,0,100,100,6.5,0,1,1.6,1.8,8,100,100,325,1
Style: ChapterHeader,Georgia,56,&H00FFFFFF,&H000000FF,&H55000000,&H77000000,1,0,0,0,100,100,9.0,0,1,2.0,2.2,8,100,100,235,1
Style: ChapterSub,Georgia,28,&H00B8E2F2,&H000000FF,&H55000000,&H77000000,0,1,0,0,100,100,5.0,0,1,1.5,1.5,8,100,100,305,1
Style: LocationBadge,Georgia,25,&H00D8EEF8,&H000000FF,&H55000000,&H66000000,0,0,0,0,100,100,3.5,0,1,1.4,1.2,7,75,75,58,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""

    events: List[str] = []

    # 1. Opening Cinematic Title (01.20s -> 06.80s) trên cảnh toàn núi Phú Sĩ thoáng đãng
    events.append(
        f"Dialogue: 2,{_sec_to_ass_time(1.20)},{_sec_to_ass_time(6.80)},HeroTitleMain,,0,0,0,,"
        r"{\fad(900,900)}J A P A N"
    )
    events.append(
        f"Dialogue: 2,{_sec_to_ass_time(1.80)},{_sec_to_ass_time(6.80)},HeroTitleSub,,0,0,0,,"
        r"{\fad(900,900)}A COUNTRY BUILT AROUND PRESSURE AND PRECISION"
    )

    # 2. Chapter 1 Title Card tại điểm chuyển sang Part 1 (chính xác lúc bắt đầu Part 1)
    ch1_start = part2_start + 0.15
    ch1_end = ch1_start + 5.2
    events.append(
        f"Dialogue: 2,{_sec_to_ass_time(ch1_start)},{_sec_to_ass_time(ch1_end)},ChapterHeader,,0,0,0,,"
        r"{\fad(800,800)}PART I — THE GEOGRAPHY OF LIMITS"
    )
    events.append(
        f"Dialogue: 2,{_sec_to_ass_time(ch1_start + 0.4)},{_sec_to_ass_time(ch1_end)},ChapterSub,,0,0,0,,"
        r"{\fad(800,800)}MOUNTAINS, FAULT LINES & THE COASTAL ARCHIPELAGO"
    )

    # 3. Subtle Lower/Upper Location Badges cho các địa danh nổi bật (chuẩn Planet Vista 4K)
    shown_badges = set()
    for shot in edl_data.get("timeline", []):
        if shot["start"] < 8.0 or abs(shot["start"] - part2_start) < 6.0:
            continue
        cid = shot["clip_id"].lower()
        badge_label = None
        if "shirakawa" in cid:
            badge_label = "SHIRAKAWA-GO · GIFU PREFECTURE"
        elif "niseko" in cid:
            badge_label = "NISEKO · HOKKAIDO WINTER"
        elif "nachi" in cid:
            badge_label = "NACHI FALLS · WAKAYAMA FOREST"
        elif "ine-cho" in cid or "ine_cho" in cid:
            badge_label = "INE-CHO · KYOTO COASTAL VILLAGE"
        elif "sakurajima" in cid:
            badge_label = "SAKURAJIMA · ACTIVE VOLCANO, KAGOSHIMA"
        elif "takoyaki" in cid:
            badge_label = "OSAKA · CULINARY CRAFT"
        elif "bullet-train" in cid or "shinkansen" in cid:
            badge_label = "TOKAIDO SHINKANSEN · HIGH-SPEED RAIL"
        elif "shibuya" in cid:
            badge_label = "SHIBUYA · TOKYO METROPOLIS"
        elif "fuji" in cid:
            badge_label = "MOUNT FUJI · HONSHU"

        if badge_label and badge_label not in shown_badges and shot["duration"] >= 4.0:
            shown_badges.add(badge_label)
            b_st = shot["start"] + 0.35
            b_ed = min(shot["end"] - 0.25, b_st + 4.2)
            events.append(
                f"Dialogue: 1,{_sec_to_ass_time(b_st)},{_sec_to_ass_time(b_ed)},LocationBadge,,0,0,0,,"
                rf"{{\fad(500,500)}}▸ {badge_label}"
            )

    # 4. Word-accurate Documentary Subtitles
    for cap in captions:
        st = _sec_to_ass_time(cap["start"])
        ed = _sec_to_ass_time(cap["end"])
        txt = _escape_ass_text(cap["text"])
        if not txt:
            continue
        events.append(
            f"Dialogue: 0,{st},{ed},DocSubtitle,,0,0,0,,"
            rf"{{\fad(120,120)}}{txt}"
        )

    os.makedirs(os.path.dirname(os.path.abspath(output_ass_path)), exist_ok=True)
    with open(output_ass_path, "w", encoding="utf-8") as f:
        f.write(header + "\n".join(events) + "\n")

    return output_ass_path
