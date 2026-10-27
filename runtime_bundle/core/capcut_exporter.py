"""
=============================================================================
CAPCUT / JIANYING DRAFT EXPORTER (POWERED BY pyJianYingDraft & capcut-mate)
=============================================================================
- Kế thừa trực tiếp `D:\\capcut AI\\capcut-mate\\src\\pyJianYingDraft` và
  bộ khung template chuẩn `D:\\capcut AI\\capcut-mate\\template\\default2`.
- Xuất kịch bản `timeline_edl.json` của Agent thành thư mục dự thảo CapCut
  hoàn chỉnh (`draft_content.json`, `draft_info.json`, `draft_meta_info.json`)
  trong < 0.5 giây mà KHÔNG cần render cứng qua FFmpeg.
- Tự động tạo 5 Tracks chuyên nghiệp:
  1. `video_broll`: 94 phân cảnh B-roll cắt đúng `source_timerange` & `target_timerange`.
  2. `audio_voice`: Track giọng đọc chính (Master Voiceover).
  3. `audio_bgm`: Track nhạc nền kèm Keyframes tự động Ducking (-16dB khi có tiếng nói,
     nâng lên ấm áp trong các khoảng nghỉ 4s giữa các đoạn văn).
  4. `text_subtitles`: Phụ đề chuẩn phim tài liệu (viền mỏng, không hộp đen).
  5. `text_titles`: Đại tự tiêu đề mở đầu và chuyển chương (*Planet Vista 4K*).
=============================================================================
"""

import json
import os
import shutil
import sys
import types
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

_BUNDLE_ROOT = os.environ.get(
    "VIDEO_DIRECTOR_BUNDLE_DIR",
    str(Path(__file__).resolve().parent.parent / "runtime_bundle"),
)
CAPCUT_MATE_SRC = (
    _BUNDLE_ROOT
    if os.path.exists(os.path.join(_BUNDLE_ROOT, "pyJianYingDraft"))
    else r"D:\capcut AI\capcut-mate\src"
)
CAPCUT_TEMPLATE_DIR = (
    os.path.join(_BUNDLE_ROOT, "template", "default2")
    if os.path.exists(os.path.join(_BUNDLE_ROOT, "template", "default2"))
    else r"D:\capcut AI\capcut-mate\template\default2"
)

# Stub pymediainfo để pyJianYingDraft hoạt động 100% độc lập không cần cài MediaInfo DLL
if "pymediainfo" not in sys.modules:
    sys.modules["pymediainfo"] = types.ModuleType("pymediainfo")

if CAPCUT_MATE_SRC not in sys.path and os.path.exists(CAPCUT_MATE_SRC):
    sys.path.insert(0, CAPCUT_MATE_SRC)

import pyJianYingDraft as draft
from pyJianYingDraft.local_materials import AudioMaterial, CropSettings, VideoMaterial
from pyJianYingDraft.segment import ClipSettings
from pyJianYingDraft.text_segment import TextBorder, TextSegment, TextShadow, TextStyle
from pyJianYingDraft.time_util import Timerange


def _sec_to_us(sec: float) -> int:
    return max(0, int(round(float(sec) * 1_000_000)))


def _make_video_material(
    path: str,
    name: str,
    duration_sec: float,
    width: int = 1920,
    height: int = 1080,
) -> VideoMaterial:
    mat = object.__new__(VideoMaterial)
    mat.material_id = uuid.uuid4().hex
    mat.local_material_id = ""
    mat.material_name = name
    mat.path = str(path).replace("/", "\\")
    mat.duration = max(_sec_to_us(duration_sec), 100_000)
    mat.width = int(width or 1920)
    mat.height = int(height or 1080)
    mat.crop_settings = CropSettings()
    mat.material_type = "video"
    return mat


def _make_audio_material(
    path: str,
    name: str,
    duration_sec: float,
) -> AudioMaterial:
    mat = object.__new__(AudioMaterial)
    mat.material_id = uuid.uuid4().hex
    mat.material_name = name
    mat.path = str(path).replace("/", "\\")
    mat.duration = max(_sec_to_us(duration_sec), 100_000)
    mat.has_audio_effect = False
    return mat


def export_edl_to_capcut_draft(
    edl_path: str,
    output_draft_root: str,
    draft_name: str = "JAPAN_DOCUMENTARY_V2_DRAFT",
    bgm_audio_path: Optional[str] = None,
    width: int = 1920,
    height: int = 1080,
    fps: int = 30,
) -> Dict[str, Any]:
    """
    Biên dịch `timeline_edl.json` thành thư mục dự thảo CapCut / JianYing hoàn chỉnh.
    """
    if not os.path.exists(edl_path):
        raise FileNotFoundError(f"EDL file not found: {edl_path}")
    if not os.path.exists(CAPCUT_TEMPLATE_DIR):
        raise FileNotFoundError(f"CapCut template dir not found: {CAPCUT_TEMPLATE_DIR}")

    with open(edl_path, "r", encoding="utf-8") as f:
        edl_data = json.load(f)

    draft_dir = os.path.join(output_draft_root, draft_name)
    if os.path.exists(draft_dir):
        shutil.rmtree(draft_dir)
    os.makedirs(output_draft_root, exist_ok=True)
    shutil.copytree(CAPCUT_TEMPLATE_DIR, draft_dir)

    draft_info_path = os.path.join(draft_dir, "draft_info.json")
    draft_content_path = os.path.join(draft_dir, "draft_content.json")

    script = draft.ScriptFile.load_template(draft_info_path)
    script.dual_file_compatibility = True
    script.width = width
    script.height = height
    script.fps = fps
    if "canvas_config" in script.content:
        script.content["canvas_config"]["width"] = width
        script.content["canvas_config"]["height"] = height
    script.save_path = draft_content_path

    # Khởi tạo 5 tracks chuẩn phim tài liệu
    script.add_track(draft.TrackType.video, track_name="video_broll", relative_index=0)
    script.add_track(draft.TrackType.audio, track_name="audio_voice", relative_index=0)
    script.add_track(draft.TrackType.audio, track_name="audio_bgm", relative_index=1)
    script.add_track(draft.TrackType.text, track_name="text_subtitles", relative_index=0)
    script.add_track(draft.TrackType.text, track_name="text_titles", relative_index=1)

    timeline: List[Dict[str, Any]] = (
        edl_data.get("timeline")
        or edl_data.get("edl")
        or edl_data.get("shots")
        or []
    )
    captions: List[Dict[str, Any]] = edl_data.get("captions") or []
    total_duration = float(edl_data.get("total_duration") or 0.0)
    part2_start = float(edl_data.get("part2_start_time") or 164.04)

    # 1. Đưa toàn bộ B-roll shots lên track `video_broll`
    cursor_us = 0
    video_seg_count = 0
    for item in timeline:
        clip_path = str(item.get("clip_path") or item.get("path") or item.get("clip_id") or "")
        clip_name = str(item.get("clip_id") or Path(clip_path).name or f"shot_{video_seg_count + 1}")
        shot_dur = float(item.get("duration") or (float(item.get("end", 0)) - float(item.get("start", 0))))
        clip_in = float(item.get("clip_in") or 0.0)
        clip_dur = float(item.get("clip_duration") or max(shot_dur + clip_in + 0.5, 10.0))

        dur_us = max(100_000, _sec_to_us(shot_dur))
        in_us = _sec_to_us(clip_in)
        mat_dur_us = max(in_us + dur_us + 50_000, _sec_to_us(clip_dur))

        v_mat = _make_video_material(
            path=clip_path,
            name=clip_name,
            duration_sec=mat_dur_us / 1_000_000.0,
            width=width,
            height=height,
        )
        v_seg = draft.VideoSegment(
            v_mat,
            target_timerange=Timerange(cursor_us, dur_us),
            source_timerange=Timerange(in_us, dur_us),
            volume=0.0,
        )
        script.add_segment(v_seg, track_name="video_broll")
        cursor_us += dur_us
        video_seg_count += 1

    total_us = max(cursor_us, _sec_to_us(total_duration))

    # 2. Đưa file Voiceover lên track `audio_voice`
    voice_path = str(edl_data.get("audio_path") or "")
    if voice_path and total_us > 0:
        voice_mat = _make_audio_material(
            path=voice_path,
            name=Path(voice_path).name,
            duration_sec=(total_us / 1_000_000.0) + 1.0,
        )
        voice_seg = draft.AudioSegment(
            voice_mat,
            target_timerange=Timerange(0, total_us),
            source_timerange=Timerange(0, total_us),
            volume=1.0,
        )
        script.add_segment(voice_seg, track_name="audio_voice")

    # 3. Đưa nhạc nền BGM kèm Keyframes Auto-Ducking (-16dB) lên track `audio_bgm`
    resolved_bgm = bgm_audio_path or str(
        Path(voice_path).parent / "ambient_bgm.wav" if voice_path else "ambient_bgm.wav"
    )
    ducking_keyframes_added = 0
    if total_us > 0:
        bgm_mat = _make_audio_material(
            path=resolved_bgm,
            name=Path(resolved_bgm).name or "ambient_bgm.wav",
            duration_sec=(total_us / 1_000_000.0) + 2.0,
        )
        bgm_seg = draft.AudioSegment(
            bgm_mat,
            target_timerange=Timerange(0, total_us),
            source_timerange=Timerange(0, total_us),
            volume=0.55,
        )
        # Gộp các câu thoại liền kề (cách nhau < 1.0s) thành các Speech Blocks để keyframe đơn điệu tăng dần
        speech_blocks: List[List[int]] = []
        for cap in captions:
            c_st_us = max(0, min(total_us, _sec_to_us(float(cap.get("start") or 0.0))))
            c_en_us = max(c_st_us, min(total_us, _sec_to_us(float(cap.get("end") or 0.0))))
            if c_en_us <= c_st_us:
                continue
            if speech_blocks and (c_st_us - speech_blocks[-1][1]) < 1_000_000:
                speech_blocks[-1][1] = max(speech_blocks[-1][1], c_en_us)
            else:
                speech_blocks.append([c_st_us, c_en_us])

        raw_kfs: List[Tuple[int, float]] = [(0, 0.55)]
        for blk_st, blk_en in speech_blocks:
            ramp_down_start = max(0, blk_st - 150_000)
            ramp_up_start = max(blk_st + 50_000, blk_en - 80_000)
            ramp_up_end = min(total_us, blk_en + 250_000)
            raw_kfs.extend([
                (ramp_down_start, 0.50),
                (blk_st, 0.16),
                (ramp_up_start, 0.16),
                (ramp_up_end, 0.50),
            ])

        last_kf_offset = -1
        for kf_off, kf_vol in sorted(raw_kfs, key=lambda x: x[0]):
            if kf_off > last_kf_offset:
                bgm_seg.add_keyframe(kf_off, kf_vol)
                last_kf_offset = kf_off
                ducking_keyframes_added += 1
        script.add_segment(bgm_seg, track_name="audio_bgm")

    # 4. Đưa toàn bộ Phụ đề (Captions) lên track `text_subtitles`
    sub_count = 0
    prev_sub_end_us = 0
    for cap in captions:
        txt = str(cap.get("text") or "").strip()
        if not txt:
            continue
        st_us = max(prev_sub_end_us, _sec_to_us(float(cap.get("start") or 0.0)))
        en_us = min(total_us, _sec_to_us(float(cap.get("end") or 0.0)))
        if en_us <= st_us + 150_000:
            continue
        dur_us = en_us - st_us

        t_seg = TextSegment(
            txt,
            Timerange(st_us, dur_us),
            style=TextStyle(
                size=6.2,
                bold=False,
                color=(1.0, 1.0, 1.0),
                alpha=0.96,
                align=1,
                auto_wrapping=True,
                max_line_width=0.82,
            ),
            clip_settings=ClipSettings(transform_y=-0.78),
            border=TextBorder(alpha=0.80, color=(0.0, 0.0, 0.0), width=14.0),
            shadow=TextShadow(alpha=0.65, color=(0.0, 0.0, 0.0), diffuse=15.0, distance=4.0),
        )
        script.add_segment(t_seg, track_name="text_subtitles")
        prev_sub_end_us = en_us
        sub_count += 1

    # 5. Đưa Đại tự Tiêu đề chương (Planet Vista 4K style) lên track `text_titles`
    title_cards = [
        {
            "text": "J A P A N\nA COUNTRY BUILT AROUND PRESSURE AND PRECISION",
            "start": 0.6,
            "duration": 5.8,
        },
        {
            "text": "P A R T   I\nTHE GEOGRAPHY OF LIMITS",
            "start": max(10.0, part2_start + 0.5),
            "duration": 5.8,
        },
    ]
    title_count = 0
    for tc in title_cards:
        st_us = _sec_to_us(tc["start"])
        dur_us = _sec_to_us(tc["duration"])
        if st_us + dur_us <= total_us:
            title_seg = TextSegment(
                tc["text"],
                Timerange(st_us, dur_us),
                style=TextStyle(
                    size=11.0,
                    bold=True,
                    color=(1.0, 1.0, 1.0),
                    alpha=0.95,
                    align=1,
                    letter_spacing=4,
                    line_spacing=8,
                ),
                clip_settings=ClipSettings(transform_y=0.12),
                shadow=TextShadow(alpha=0.75, color=(0.0, 0.0, 0.0), diffuse=25.0, distance=6.0),
            )
            script.add_segment(title_seg, track_name="text_titles")
            title_count += 1

    script.save()

    return {
        "status": "ok",
        "draft_name": draft_name,
        "draft_dir": draft_dir,
        "draft_content_path": draft_content_path,
        "draft_info_path": draft_info_path,
        "video_segments": video_seg_count,
        "subtitle_segments": sub_count,
        "title_segments": title_count,
        "bgm_ducking_keyframes": ducking_keyframes_added,
        "duration_sec": round(total_us / 1_000_000.0, 2),
    }
