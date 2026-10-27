"""
=============================================================================
ACOUSTIC SILENCE & SCRIPT PACING ENGINE (100% ZERO-WHISPER / ZERO-LOCAL-AI)
=============================================================================
- Sử dụng thuần `ffmpeg -af silencedetect` (chạy 0.15s trên CPU) để dò toàn bộ
  khoảng nghỉ đoạn văn (>= 1.8s) và khoảng lấy hơi câu thoại (0.14s - 1.8s).
- Khóa cứng (Acoustic Lock) từng đoạn văn & câu thoại trong file `.txt` kịch bản
  vào đúng mốc sóng âm thực tế mà KHÔNG cần bất kỳ model STT/Whisper nào.
- Phân rã toàn bộ timeline thành các Visual Shots có nhịp dựng chuẩn 4.0s - 6.5s
  bám sát ranh giới câu thoại.
=============================================================================
"""

import json
import math
import os
import re
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


def probe_audio_duration(audio_path: str) -> float:
    cmd = [
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-of", "csv=p=0",
        audio_path,
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=False)
    try:
        return round(float(res.stdout.strip()), 3)
    except Exception:
        return 0.0


def detect_audio_silences(
    audio_path: str,
    noise_db: float = -35.0,
    min_silence_sec: float = 0.14,
) -> Dict[str, Any]:
    """
    Chạy `ffmpeg -af silencedetect` trên file audio để lấy chính xác toàn bộ
    các khoảng lặng (ngắt câu & ngắt đoạn) trong ~0.15 giây.
    """
    if not os.path.exists(audio_path):
        raise FileNotFoundError(f"Audio file not found: {audio_path}")

    duration = probe_audio_duration(audio_path)
    cmd = [
        "ffmpeg", "-hide_banner",
        "-i", audio_path,
        "-af", f"silencedetect=noise={noise_db}dB:d={min_silence_sec}",
        "-f", "null", "-",
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=False)
    stderr = res.stderr or ""

    starts = [float(x) for x in re.findall(r"silence_start:\s*([0-9.]+)", stderr)]
    ends = [float(x) for x in re.findall(r"silence_end:\s*([0-9.]+)", stderr)]
    if len(starts) > len(ends):
        ends.append(duration)

    silences: List[Dict[str, float]] = []
    for s, e in zip(starts, ends):
        s_clamped = max(0.0, min(s, duration))
        e_clamped = max(s_clamped, min(e, duration))
        silences.append({
            "start": round(s_clamped, 3),
            "end": round(e_clamped, 3),
            "duration": round(e_clamped - s_clamped, 3),
        })

    long_pauses = [p for p in silences if p["duration"] >= 1.8]
    breath_pauses = [p for p in silences if p["duration"] < 1.8]

    return {
        "audio_path": audio_path,
        "duration": duration,
        "total_silences": len(silences),
        "long_pauses": long_pauses,
        "breath_pauses": breath_pauses,
        "all_silences": silences,
    }


def _count_syllable_weight(text: str) -> int:
    """Ước lượng trọng số thời lượng phát âm của câu dựa trên nguyên âm và độ dài từ."""
    clean = re.sub(r"[^a-zA-Z0-9\s]", "", text.lower())
    words = clean.split()
    if not words:
        return 1
    vowels = sum(len(re.findall(r"[aeiouy]+", w)) or 1 for w in words)
    punct_bonus = len(re.findall(r"[,;—:]", text)) * 2
    return max(1, vowels + punct_bonus)


def align_script_to_audio_silences(
    audio_path: str,
    script_path: str,
    part_id: int = 1,
    time_offset: float = 0.0,
) -> Dict[str, Any]:
    """
    Khóa chính xác từng đoạn văn (Paragraph) và câu thoại (Sentence) trong `script_path`
    vào các mốc khoảng lặng thực tế của `audio_path`.
    """
    if not os.path.exists(script_path):
        raise FileNotFoundError(f"Script file not found: {script_path}")

    raw_text = Path(script_path).read_text(encoding="utf-8").strip()
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", raw_text) if p.strip()]

    probe = detect_audio_silences(audio_path)
    duration = probe["duration"]
    long_pauses = probe["long_pauses"]
    breath_pauses = probe["breath_pauses"]

    # Xác định khung thời gian [p_start, p_end] cho từng đoạn văn
    para_spans: List[Tuple[float, float]] = []
    if len(paragraphs) > 1 and len(long_pauses) == len(paragraphs) - 1:
        # Khớp hoàn hảo 1-1 giữa đoạn văn và khoảng nghỉ dài (~4s)
        p_starts = [0.0] + [p["end"] for p in long_pauses]
        p_ends = [p["start"] for p in long_pauses] + [duration]
        para_spans = list(zip(p_starts, p_ends))
    elif len(paragraphs) > 1 and len(long_pauses) > 0:
        # Khớp theo tỷ lệ trọng số âm tiết kết hợp neo vào long_pauses gần nhất
        weights = [_count_syllable_weight(p) for p in paragraphs]
        total_w = sum(weights)
        cum_w = 0.0
        boundaries = [0.0]
        used_idx = set()
        for w in weights[:-1]:
            cum_w += w
            expected_t = (cum_w / total_w) * duration
            best_idx = None
            best_dist = 9999.0
            for idx, lp in enumerate(long_pauses):
                if idx in used_idx:
                    continue
                mid = 0.5 * (lp["start"] + lp["end"])
                dist = abs(mid - expected_t)
                if dist < best_dist:
                    best_dist = dist
                    best_idx = idx
            if best_idx is not None and best_dist <= 15.0:
                used_idx.add(best_idx)
                boundaries.append(long_pauses[best_idx]["start"])
                boundaries.append(long_pauses[best_idx]["end"])
            else:
                boundaries.append(expected_t)
                boundaries.append(expected_t)
        boundaries.append(duration)
        for i in range(0, len(boundaries), 2):
            para_spans.append((boundaries[i], boundaries[i + 1]))
    else:
        para_spans = [(0.0, duration)]

    captions: List[Dict[str, Any]] = []
    paragraph_records: List[Dict[str, Any]] = []

    for p_idx, (para_text, (p_start, p_end)) in enumerate(zip(paragraphs, para_spans)):
        p_dur = max(0.2, p_end - p_start)
        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", para_text) if s.strip()]
        if not sentences:
            continue

        inner_pauses = [
            bp for bp in breath_pauses
            if (p_start + 0.25) < bp["start"] and bp["end"] < (p_end - 0.25)
        ]

        s_weights = [_count_syllable_weight(s) for s in sentences]
        total_sw = sum(s_weights)

        sent_spans: List[Tuple[float, float]] = []
        if len(sentences) == 1:
            sent_spans = [(p_start, p_end)]
        else:
            # Tính mốc dự kiến theo tỷ lệ âm tiết và snap vào điểm ngắt hơi gần nhất
            cur_s = p_start
            cum_sw = 0.0
            used_bp = set()
            for s_i, sw in enumerate(s_weights[:-1]):
                cum_sw += sw
                expected_cut = p_start + (cum_sw / total_sw) * p_dur
                best_bp_idx = None
                best_dist = 999.0
                for b_i, bp in enumerate(inner_pauses):
                    if b_i in used_bp or bp["start"] <= cur_s + 0.35:
                        continue
                    dist = abs(bp["start"] - expected_cut)
                    if dist < best_dist:
                        best_dist = dist
                        best_bp_idx = b_i
                if best_bp_idx is not None and best_dist <= max(2.2, 0.28 * p_dur):
                    used_bp.add(best_bp_idx)
                    bp = inner_pauses[best_bp_idx]
                    sent_spans.append((round(cur_s, 2), round(bp["start"], 2)))
                    cur_s = bp["end"]
                else:
                    cut_pt = max(cur_s + 0.4, min(expected_cut, p_end - 0.4))
                    sent_spans.append((round(cur_s, 2), round(cut_pt, 2)))
                    cur_s = cut_pt
            sent_spans.append((round(cur_s, 2), round(p_end, 2)))

        for s_text, (s_st, s_en) in zip(sentences, sent_spans):
            abs_st = round(time_offset + s_st, 2)
            abs_en = round(time_offset + s_en, 2)
            captions.append({
                "part": part_id,
                "paragraph_index": p_idx + 1,
                "start": abs_st,
                "end": abs_en,
                "duration": round(abs_en - abs_st, 2),
                "text": s_text,
            })

        paragraph_records.append({
            "part": part_id,
            "paragraph_index": p_idx + 1,
            "start": round(time_offset + p_start, 2),
            "end": round(time_offset + p_end, 2),
            "duration": round(p_end - p_start, 2),
            "sentence_count": len(sentences),
            "text": para_text,
        })

    return {
        "part": part_id,
        "audio_path": audio_path,
        "script_path": script_path,
        "duration": duration,
        "time_offset": time_offset,
        "paragraph_count": len(paragraphs),
        "long_pause_count": len(long_pauses),
        "breath_pause_count": len(breath_pauses),
        "paragraphs": paragraph_records,
        "captions": captions,
        "silences": [
            {
                "start": round(time_offset + s["start"], 3),
                "end": round(time_offset + s["end"], 3),
                "duration": s["duration"],
            }
            for s in probe["all_silences"]
        ],
    }


def _resolve_default_parts(audio_path: str, part2_start_time: float) -> List[Dict[str, Any]]:
    """
    Tự động tìm cặp file voice + script `.txt` trong thư mục dự án nếu người dùng
    truyền vào `master_voice.wav` hoặc 1 file audio đơn lẻ.
    """
    base_dir = Path(audio_path).resolve().parent
    candidates_dirs = [base_dir, base_dir.parent, base_dir.parent / "voice", base_dir / "voice"]

    intro_mp3 = None
    intro_txt = None
    part1_mp3 = None
    part1_txt = None

    for d in candidates_dirs:
        if not d.exists():
            continue
        for f in d.iterdir():
            name_up = f.name.upper()
            if name_up.startswith("INTRO") and f.suffix.lower() == ".mp3":
                intro_mp3 = str(f)
            elif name_up.startswith("INTRO") and f.suffix.lower() == ".txt":
                intro_txt = str(f)
            elif name_up.startswith("PART 1") and f.suffix.lower() == ".mp3":
                part1_mp3 = str(f)
            elif name_up.startswith("PART 1") and f.suffix.lower() == ".txt":
                part1_txt = str(f)

    if intro_mp3 and intro_txt and part1_mp3 and part1_txt:
        intro_dur = probe_audio_duration(intro_mp3)
        offset_p2 = part2_start_time if part2_start_time > 0 else intro_dur
        return [
            {
                "part": 1,
                "audio_path": intro_mp3,
                "script_path": intro_txt,
                "time_offset": 0.0,
            },
            {
                "part": 2,
                "audio_path": part1_mp3,
                "script_path": part1_txt,
                "time_offset": round(offset_p2, 3),
            },
        ]

    # Fallback: tìm file .txt cùng tên với audio_path
    txt_candidate = str(Path(audio_path).with_suffix(".txt"))
    return [
        {
            "part": 1,
            "audio_path": audio_path,
            "script_path": txt_candidate if os.path.exists(txt_candidate) else "",
            "time_offset": 0.0,
        }
    ]


def build_paced_beats_and_shots(
    audio_path: str,
    output_beats_path: str,
    min_shot_dur: float = 4.0,
    max_shot_dur: float = 6.5,
    part2_start_time: float = 164.04,
    parts_config: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """
    Căn nhịp kịch bản vào sóng âm bằng `ffmpeg silencedetect` (0% Whisper) và
    chia toàn bộ timeline thành các Visual Shots có độ dài chuẩn 4.0s - 6.5s.
    """
    total_duration = probe_audio_duration(audio_path)
    parts = parts_config or _resolve_default_parts(audio_path, part2_start_time)

    captions: List[Dict[str, Any]] = []
    paragraphs: List[Dict[str, Any]] = []
    all_silences: List[Dict[str, Any]] = []

    for p_cfg in parts:
        p_audio = p_cfg["audio_path"]
        p_script = p_cfg.get("script_path", "")
        p_id = int(p_cfg.get("part", 1))
        p_offset = float(p_cfg.get("time_offset", 0.0))

        if p_script and os.path.exists(p_script):
            aligned = align_script_to_audio_silences(
                audio_path=p_audio,
                script_path=p_script,
                part_id=p_id,
                time_offset=p_offset,
            )
            captions.extend(aligned["captions"])
            paragraphs.extend(aligned["paragraphs"])
            all_silences.extend(aligned["silences"])
        else:
            probe = detect_audio_silences(p_audio)
            all_silences.extend(probe["all_silences"])

    if total_duration <= 0 and parts:
        total_duration = round(
            sum(probe_audio_duration(p["audio_path"]) for p in parts), 3
        )

    # Xây dựng các mốc neo ranh giới ưu tiên tại đầu/cuối câu thoại để không cắt lệch ngữ cảnh
    anchor_points = [0.0]
    for cap in captions:
        if 0.0 < cap["start"] < total_duration:
            anchor_points.append(round(cap["start"], 2))
        if 0.0 < cap["end"] < total_duration:
            anchor_points.append(round(cap["end"], 2))
    anchor_points.append(round(total_duration, 3))
    anchor_points = sorted(set(anchor_points))

    # Gộp các câu ngắn liên tiếp và tách các khoảng dài thành các Visual Shots 4.0s - 6.5s
    coarse_spans: List[Tuple[float, float]] = []
    cur_s = 0.0
    for pt in anchor_points[1:]:
        gap = pt - cur_s
        if gap >= min_shot_dur or pt == anchor_points[-1]:
            coarse_spans.append((cur_s, pt))
            cur_s = pt

    if len(coarse_spans) >= 2 and (coarse_spans[-1][1] - coarse_spans[-1][0]) < 3.2:
        prev_s, _ = coarse_spans[-2]
        coarse_spans[-2] = (prev_s, coarse_spans[-1][1])
        coarse_spans.pop()

    shots: List[Dict[str, Any]] = []
    shot_idx = 1
    target_mid = 0.5 * (min_shot_dur + max_shot_dur)

    for span_s, span_e in coarse_spans:
        span_dur = span_e - span_s
        if span_dur <= max_shot_dur:
            sub_count = 1
        else:
            sub_count = max(2, int(round(span_dur / target_mid)))
            while (span_dur / sub_count) > max_shot_dur:
                sub_count += 1
            while sub_count > 1 and (span_dur / sub_count) < max(3.5, min_shot_dur - 0.5):
                sub_count -= 1

        step = span_dur / sub_count
        for i in range(sub_count):
            st = round(span_s + i * step, 2)
            en = round(span_e if i == sub_count - 1 else (span_s + (i + 1) * step), 2)
            dur = round(en - st, 2)

            active_texts = []
            for cap in captions:
                ov = min(en, cap["end"]) - max(st, cap["start"])
                cap_len = max(0.1, cap["end"] - cap["start"])
                if ov >= min(0.65, 0.4 * cap_len):
                    active_texts.append(cap["text"])

            part_id = 1 if st < (part2_start_time - 0.5) else 2
            shots.append({
                "shot_id": f"shot_{shot_idx:03d}",
                "shot_index": shot_idx,
                "part": part_id,
                "start": st,
                "end": en,
                "duration": dur,
                "spoken_text": " ".join(active_texts).strip(),
                "is_chapter_opening": (
                    abs(st - 0.0) < 0.25 or abs(st - part2_start_time) < 2.6
                ),
            })
            shot_idx += 1

    durations = [s["duration"] for s in shots]
    result = {
        "alignment_engine": "ffmpeg_silencedetect_acoustic_lock_v2",
        "zero_whisper": True,
        "audio_path": audio_path,
        "total_duration": total_duration,
        "part2_start_time": part2_start_time,
        "shot_count": len(shots),
        "min_shot_duration": min(durations) if durations else 0.0,
        "max_shot_duration": max(durations) if durations else 0.0,
        "avg_shot_duration": round(sum(durations) / max(1, len(durations)), 2),
        "paragraph_count": len(paragraphs),
        "paragraphs": paragraphs,
        "shots": shots,
        "captions": captions,
        "silences": all_silences,
    }

    os.makedirs(os.path.dirname(os.path.abspath(output_beats_path)), exist_ok=True)
    with open(output_beats_path, "w", encoding="utf-8") as f:
        json.dump(result, f, indent=2, ensure_ascii=False)

    return result
