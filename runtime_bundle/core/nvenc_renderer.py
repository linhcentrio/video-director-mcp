"""
=============================================================================
DETERMINISTIC FFMPEG NVENC RENDERER & SIDECHAIN AUDIO DUCKING ENGINE
=============================================================================
- Stage 1: Cắt và chuẩn hóa song song từng Shot B-roll về 1920x1080@30fps
  bằng GPU h264_nvenc (tự động fallback libx264 nếu vượt số phiên NVENC).
- Stage 2: Tạo nhạc nền Ambient Cinematic êm dịu và trộn với Voice-over qua
  bộ lọc FFmpeg `sidechaincompress` (Auto-Ducking -16dB khi có tiếng đọc,
  tự động dâng nhẹ ở khoảng nghỉ) + chuẩn hóa âm lượng -14 LUFS.
- Stage 3: Ghép toàn bộ segments và burn-in Typography .ass chuẩn điện ảnh.
=============================================================================
"""

import concurrent.futures
import hashlib
import json
import os
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional

from core.typography_ass import generate_cinematic_ass


def _render_single_shot_segment(
    shot: Dict[str, Any],
    seg_dir: Path,
    use_nvenc: bool = True,
) -> str:
    """Cắt chính xác 1 phân cảnh từ in_point với độ dài duration, tuyệt đối KHÔNG loop."""
    dur = float(shot.get("duration") or (float(shot.get("end", 0.0)) - float(shot.get("start", 0.0))))
    in_pt = float(shot.get("in_point") or shot.get("clip_in") or 0.0)
    clip_src = str(shot.get("clip_path") or shot.get("path") or "")
    is_opening = bool(shot.get("is_chapter_opening", False))

    seg_hash = hashlib.md5(
        f"{clip_src}_{in_pt}_{dur}_{is_opening}".encode("utf-8")
    ).hexdigest()[:10]
    seg_file = seg_dir / f"{shot.get('shot_id', 'shot')}_{seg_hash}.mp4"

    if seg_file.exists() and seg_file.stat().st_size > 25000:
        return str(seg_file)

    extra_input_headers: List[str] = []

    if clip_src.startswith("gdrive://") or not os.path.exists(clip_src):
        from core.gdrive_direct import get_gdrive_auth_and_service
        fid = shot.get("gdrive_file_id") or clip_src.replace("gdrive://", "").split("/")[0]
        token, _ = get_gdrive_auth_and_service()
        extra_input_headers = ["-headers", f"Authorization: Bearer {token}\r\n"]
        clip_src = f"https://www.googleapis.com/drive/v3/files/{fid}?alt=media"

    # Hiệu ứng chuyển tiếp tinh tế: mở đầu chương có fade-in mượt, các cut giữa có micro-fade 0.18s chống chớp hình
    fade_in_d = 0.85 if shot.get("is_chapter_opening") else 0.15
    fade_out_st = max(0.1, dur - 0.15)
    vf_chain = (
        "scale=1920:1080:force_original_aspect_ratio=increase,"
        "crop=1920:1080,"
        "fps=30,"
        "setsar=1,"
        "format=yuv420p,"
        f"fade=t=in:st=0:d={fade_in_d:.2f},"
        f"fade=t=out:st={fade_out_st:.2f}:d=0.15"
    )

    if use_nvenc:
        cmd_nvenc = [
            "ffmpeg", "-y", "-v", "error",
            *extra_input_headers,
            "-ss", f"{in_pt:.3f}",
            "-t", f"{dur:.3f}",
            "-i", clip_src,
            "-an",
            "-vf", vf_chain,
            "-c:v", "h264_nvenc",
            "-preset", "p4",
            "-cq", "19",
            "-b:v", "10M",
            "-pix_fmt", "yuv420p",
            str(seg_file),
        ]
        res = subprocess.run(cmd_nvenc, capture_output=True, text=True, check=False)
        if res.returncode == 0 and seg_file.exists() and seg_file.stat().st_size > 10000:
            return str(seg_file)

    # Fallback CPU libx264 nếu phiên NVENC bận
    cmd_cpu = [
        "ffmpeg", "-y", "-v", "error",
        *extra_input_headers,
        "-ss", f"{in_pt:.3f}",
        "-t", f"{dur:.3f}",
        "-i", clip_src,
        "-an",
        "-vf", vf_chain,
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-crf", "19",
        "-pix_fmt", "yuv420p",
        str(seg_file),
    ]
    res = subprocess.run(cmd_cpu, capture_output=True, text=True, check=False)
    if res.returncode != 0 or not seg_file.exists():
        raise RuntimeError(f"Failed rendering shot {shot['shot_id']}: {res.stderr}")

    return str(seg_file)


def build_ducked_master_audio(
    voice_path: str,
    total_duration: float,
    output_audio_aac: str,
) -> str:
    """
    Tạo track âm thanh Master kết hợp:
    1. Giọng đọc Voice-over rõ nét, được lọc cao tần nhẹ và nén chuẩn truyền hình.
    2. Nhạc nền Ambient Documentary (hợp âm ấm áp Nhật Bản: D2 + A2 + E3 + F#3 + A3
       kết hợp tiếng gió không gian mềm mại) tự động giảm âm lượng (Sidechain Ducking)
       khi có giọng đọc và nổi nhẹ lên ở các khoảng nghỉ giữa đoạn.
    """
    if os.path.exists(output_audio_aac) and os.path.getsize(output_audio_aac) > 100000:
        return output_audio_aac

    dur_str = f"{total_duration:.3f}"
    # Hợp âm Ambient ấm áp kiểu Planet Vista 4K (D major 9 / pentatonic pad) + Sidechain Ducking
    filter_complex = (
        f"aevalsrc='0.028*sin(2*PI*146.83*t)*(0.7+0.3*sin(2*PI*0.08*t))"
        f"+0.022*sin(2*PI*220.00*t)*(0.7+0.3*cos(2*PI*0.06*t))"
        f"+0.016*sin(2*PI*329.63*t)*(0.6+0.4*sin(2*PI*0.05*t))"
        f"+0.012*sin(2*PI*369.99*t)*(0.6+0.4*cos(2*PI*0.04*t))"
        f"+0.010*sin(2*PI*440.00*t)':s=48000:c=stereo:d={dur_str},"
        f"lowpass=f=900,afade=t=in:st=0:d=3.0,afade=t=out:st={max(0.0, total_duration - 4.0):.2f}:d=4.0[bgm_raw];"
        "[0:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
        "highpass=f=75,acompressor=threshold=-18dB:ratio=2.5:attack=15:release=200:makeup=2dB,"
        "asplit=2[vo_main][vo_sc];"
        "[bgm_raw][vo_sc]sidechaincompress=threshold=0.022:ratio=6:attack=80:release=650:makeup=1.0[bgm_ducked];"
        "[vo_main][bgm_ducked]amix=inputs=2:duration=first:dropout_transition=2:weights='1.25 0.55',"
        "loudnorm=I=-14:TP=-1.5:LRA=11[aout]"
    )

    cmd = [
        "ffmpeg", "-y", "-v", "error",
        "-i", voice_path,
        "-filter_complex", filter_complex,
        "-map", "[aout]",
        "-c:a", "aac",
        "-b:a", "256k",
        "-t", dur_str,
        output_audio_aac,
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if res.returncode != 0:
        raise RuntimeError(f"Audio ducking master failed: {res.stderr}")

    return output_audio_aac


def render_edl_to_master_video(
    edl_path: str,
    output_mp4_path: str,
    work_dir: Optional[str] = None,
    max_workers: int = 3,
) -> Dict[str, Any]:
    """Biên dịch toàn bộ EDL JSON thành video Master 1080p@30fps kèm Typography & Auto-Ducking."""
    with open(edl_path, "r", encoding="utf-8") as f:
        edl = json.load(f)

    base_work = Path(work_dir) if work_dir else Path(output_mp4_path).parent / "build_v2"
    seg_dir = base_work / "segments"
    seg_dir.mkdir(parents=True, exist_ok=True)

    timeline: List[Dict[str, Any]] = edl["timeline"]
    total_dur = float(edl["total_duration"])

    # 1. Render song song toàn bộ các Shot segments (GPU NVENC + CPU Fallback)
    ordered_seg_files: List[Optional[str]] = [None] * len(timeline)
    with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as pool:
        fut_to_idx = {
            pool.submit(_render_single_shot_segment, shot, seg_dir, True): idx
            for idx, shot in enumerate(timeline)
        }
        for fut in concurrent.futures.as_completed(fut_to_idx):
            idx = fut_to_idx[fut]
            ordered_seg_files[idx] = fut.result()

    # 2. Tạo file concat list
    concat_txt = base_work / "concat_segments.txt"
    with open(concat_txt, "w", encoding="utf-8") as f:
        for seg_p in ordered_seg_files:
            escaped = str(seg_p).replace("\\", "/")
            f.write(f"file '{escaped}'\n")

    # 3. Tạo track âm thanh Auto-Ducking Master
    ducked_audio_path = str(base_work / "master_ducked_audio.m4a")
    build_ducked_master_audio(edl["audio_path"], total_dur, ducked_audio_path)

    # 4. Tạo file Typography .ass chuẩn Planet Vista 4K
    ass_path = str(base_work / "documentary_typography.ass")
    generate_cinematic_ass(edl, ass_path)

    # Escape đường dẫn file .ass cho bộ lọc subtitles/ass của FFmpeg trên Windows
    ass_escaped = ass_path.replace("\\", "/").replace(":", "\\:")

    # 5. Ghép toàn bộ segments + burn-in Typography .ass + mux Ducked Audio bằng h264_nvenc
    os.makedirs(os.path.dirname(os.path.abspath(output_mp4_path)), exist_ok=True)
    cmd_final = [
        "ffmpeg", "-y", "-v", "error",
        "-f", "concat", "-safe", "0",
        "-i", str(concat_txt),
        "-i", ducked_audio_path,
        "-vf", f"ass='{ass_escaped}'",
        "-map", "0:v:0",
        "-map", "1:a:0",
        "-c:v", "h264_nvenc",
        "-preset", "p5",
        "-cq", "18",
        "-b:v", "12M",
        "-maxrate", "16M",
        "-bufsize", "24M",
        "-pix_fmt", "yuv420p",
        "-c:a", "copy",
        "-movflags", "+faststart",
        "-shortest",
        output_mp4_path,
    ]
    res = subprocess.run(cmd_final, capture_output=True, text=True, check=False)
    if res.returncode != 0:
        # Fallback sang libx264 nếu h264_nvenc bận
        cmd_final_cpu = [
            "ffmpeg", "-y", "-v", "error",
            "-f", "concat", "-safe", "0",
            "-i", str(concat_txt),
            "-i", ducked_audio_path,
            "-vf", f"ass='{ass_escaped}'",
            "-map", "0:v:0",
            "-map", "1:a:0",
            "-c:v", "libx264",
            "-preset", "fast",
            "-crf", "18",
            "-pix_fmt", "yuv420p",
            "-c:a", "copy",
            "-movflags", "+faststart",
            "-shortest",
            output_mp4_path,
        ]
        res2 = subprocess.run(cmd_final_cpu, capture_output=True, text=True, check=False)
        if res2.returncode != 0:
            raise RuntimeError(f"Final video render failed: {res2.stderr}")

    size_mb = round(os.path.getsize(output_mp4_path) / (1024 * 1024), 2)
    return {
        "output_video": output_mp4_path,
        "size_mb": size_mb,
        "total_shots_rendered": len(ordered_seg_files),
        "ass_typography_path": ass_path,
        "ducked_audio_path": ducked_audio_path,
    }
