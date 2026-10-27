"""
=============================================================================
CONTACT SHEET & FFPROBE MEDIA SCANNER
=============================================================================
- Quét toàn bộ video B-roll (.mp4, .mov, .mkv) trong thư mục nguồn.
- Đo thời lượng chính xác, độ phân giải, FPS qua ffprobe.
- Trích xuất 9 khung hình trải đều (5% -> 95%) ghép thành lưới 3x3 JPEG (~100KB)
  để gửi lên Multimodal LLM mà không cần tải video nặng hay dùng Local Vision.
=============================================================================
"""

import concurrent.futures
import hashlib
import json
import os
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional

VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".webm"}


def probe_video_metadata(video_path: str) -> Dict[str, Any]:
    """Lấy thông số kỹ thuật chính xác của video bằng ffprobe."""
    cmd = [
        "ffprobe",
        "-v", "error",
        "-select_streams", "v:0",
        "-show_entries", "stream=width,height,r_frame_rate,codec_name:format=duration,size",
        "-of", "json",
        video_path,
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if res.returncode != 0 or not res.stdout.strip():
        return {"duration": 0.0, "width": 0, "height": 0, "fps": 30.0, "valid": False}

    try:
        data = json.loads(res.stdout)
        stream = (data.get("streams") or [{}])[0]
        fmt = data.get("format") or {}
        dur = float(fmt.get("duration") or 0.0)
        width = int(stream.get("width") or 0)
        height = int(stream.get("height") or 0)
        fps_raw = stream.get("r_frame_rate", "30/1")
        if "/" in fps_raw:
            n, d = fps_raw.split("/", 1)
            fps = round(float(n) / max(float(d), 1.0), 2)
        else:
            fps = float(fps_raw)
        return {
            "duration": round(dur, 3),
            "width": width,
            "height": height,
            "fps": fps,
            "codec": stream.get("codec_name", "unknown"),
            "size_mb": round(float(fmt.get("size") or 0) / (1024 * 1024), 2),
            "valid": dur > 1.5 and width > 0,
        }
    except Exception:
        return {"duration": 0.0, "width": 0, "height": 0, "fps": 30.0, "valid": False}


def generate_contact_sheet_3x3(video_path: str, out_jpg_path: str, duration: float) -> bool:
    """Tạo ảnh lưới 3x3 (1440x810) gồm 9 khung hình phân bổ đều trên thời lượng clip."""
    if os.path.exists(out_jpg_path) and os.path.getsize(out_jpg_path) > 5000:
        return True

    os.makedirs(os.path.dirname(out_jpg_path), exist_ok=True)
    safe_dur = max(duration, 2.0)
    fps_sample = 9.0 / (safe_dur * 0.92)
    vf_chain = (
        f"fps={fps_sample:.4f},"
        "scale=480:270:force_original_aspect_ratio=increase,"
        "crop=480:270,"
        "tile=3x3:margin=4:padding=2"
    )
    cmd = [
        "ffmpeg",
        "-y",
        "-v", "error",
        "-ss", f"{safe_dur * 0.04:.2f}",
        "-i", video_path,
        "-vf", vf_chain,
        "-frames:v", "1",
        "-q:v", "4",
        out_jpg_path,
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=False)
    return res.returncode == 0 and os.path.exists(out_jpg_path)


def _process_single_clip(video_file: Path, sheet_dir: Path) -> Optional[Dict[str, Any]]:
    meta = probe_video_metadata(str(video_file))
    if not meta.get("valid"):
        return None

    clip_hash = hashlib.md5(str(video_file).encode("utf-8")).hexdigest()[:8]
    sheet_name = f"{video_file.stem}_{clip_hash}_3x3.jpg"
    sheet_path = sheet_dir / sheet_name
    ok = generate_contact_sheet_3x3(str(video_file), str(sheet_path), meta["duration"])

    return {
        "clip_id": video_file.name,
        "stem": video_file.stem,
        "path": str(video_file),
        "folder": video_file.parent.name,
        "duration": meta["duration"],
        "max_clean_duration": round(max(meta["duration"] - 0.6, 1.0), 2),
        "width": meta["width"],
        "height": meta["height"],
        "fps": meta["fps"],
        "size_mb": meta["size_mb"],
        "contact_sheet": str(sheet_path) if ok else None,
    }


def scan_media_directory(
    media_dir: str,
    output_catalog_path: Optional[str] = None,
    max_workers: int = 6,
) -> Dict[str, Any]:
    """Quét toàn bộ thư mục video, tạo Contact Sheet 3x3 và lưu catalog cơ sở."""
    root = Path(media_dir)
    if not root.exists():
        raise FileNotFoundError(f"Media directory not found: {media_dir}")

    sheet_dir = root.parent / "contact_sheets"
    sheet_dir.mkdir(parents=True, exist_ok=True)

    video_files: List[Path] = []
    for p in sorted(root.rglob("*")):
        if p.is_file() and p.suffix.lower() in VIDEO_EXTS:
            video_files.append(p)

    # Deduplicate by filename stem (keep highest size/valid file)
    unique_map: Dict[str, Path] = {}
    for vf in video_files:
        key = vf.stem.lower()
        if key not in unique_map or vf.stat().st_size > unique_map[key].stat().st_size:
            unique_map[key] = vf

    deduped_files = list(unique_map.values())
    clips: List[Dict[str, Any]] = []

    with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures = [pool.submit(_process_single_clip, vf, sheet_dir) for vf in deduped_files]
        for fut in concurrent.futures.as_completed(futures):
            item = fut.result()
            if item:
                clips.append(item)

    clips.sort(key=lambda x: (x["folder"], x["clip_id"]))

    catalog = {
        "media_dir": str(root),
        "total_clips": len(clips),
        "total_duration_s": round(sum(c["duration"] for c in clips), 2),
        "contact_sheet_dir": str(sheet_dir),
        "clips": clips,
    }

    if output_catalog_path:
        os.makedirs(os.path.dirname(os.path.abspath(output_catalog_path)), exist_ok=True)
        with open(output_catalog_path, "w", encoding="utf-8") as f:
            json.dump(catalog, f, indent=2, ensure_ascii=False)

    return catalog


def generate_multi_clip_catalog_sheets(
    catalog_path: str,
    output_sheet_dir: Optional[str] = None,
    clips_per_sheet: int = 12,
) -> Dict[str, Any]:
    """
    Ghép mỗi `clips_per_sheet` (mặc định 12) video clips vào 1 tấm ảnh lưới tổng hợp
    (Multi-Clip Catalog Sheet) gồm [Mã Clip | Thời lượng | 3 khung hình Đầu-Giữa-Cuối]
    để chính Agent (AGY) dùng tool `read_file` nhìn trực tiếp toàn bộ kho B-roll.
    """
    from PIL import Image, ImageDraw, ImageFont

    if not os.path.exists(catalog_path):
        raise FileNotFoundError(f"Catalog file not found: {catalog_path}")

    with open(catalog_path, "r", encoding="utf-8") as f:
        catalog = json.load(f)

    clips = catalog.get("clips") or []
    if not output_sheet_dir:
        output_sheet_dir = str(Path(catalog_path).resolve().parent / "agent_catalog_sheets")
    os.makedirs(output_sheet_dir, exist_ok=True)

    try:
        font_title = ImageFont.truetype("arialbd.ttf", 18)
        font_body = ImageFont.truetype("arial.ttf", 14)
    except Exception:
        font_title = ImageFont.load_default()
        font_body = ImageFont.load_default()

    row_h = 156
    info_w = 480
    thumb_w = 272
    thumb_h = 148
    sheet_w = info_w + (thumb_w * 3) + 24

    sheet_paths: List[str] = []
    total_sheets = max(1, (len(clips) + clips_per_sheet - 1) // clips_per_sheet)

    for s_idx in range(total_sheets):
        batch = clips[s_idx * clips_per_sheet : (s_idx + 1) * clips_per_sheet]
        if not batch:
            continue

        header_h = 44
        sheet_h = header_h + len(batch) * row_h + 12
        canvas = Image.new("RGB", (sheet_w, sheet_h), (18, 20, 26))
        draw = ImageDraw.Draw(canvas)

        draw.rectangle([0, 0, sheet_w, header_h], fill=(30, 35, 48))
        header_txt = (
            f"AGY B-ROLL VISUAL CATALOG  |  SHEET {s_idx + 1:02d}/{total_sheets:02d}  "
            f"|  CLIPS {s_idx * clips_per_sheet + 1} - {s_idx * clips_per_sheet + len(batch)} OF {len(clips)}"
        )
        draw.text((16, 12), header_txt, fill=(235, 240, 255), font=font_title)

        for r_idx, clip in enumerate(batch):
            global_idx = s_idx * clips_per_sheet + r_idx + 1
            y0 = header_h + r_idx * row_h
            bg_col = (24, 27, 34) if r_idx % 2 == 0 else (30, 34, 42)
            draw.rectangle([4, y0 + 2, sheet_w - 4, y0 + row_h - 2], fill=bg_col)

            clip_id = str(clip.get("clip_id") or clip.get("name") or f"clip_{global_idx}")
            dur = float(clip.get("duration") or 0.0)
            folder = str(clip.get("folder") or "")
            sem = clip.get("semantic") or {}
            summary = str(sem.get("summary") or "")[:62]
            subjects = ", ".join((sem.get("subjects") or [])[:5])[:58]

            draw.text(
                (14, y0 + 8),
                f"[{global_idx:03d}] {clip_id[:36]}",
                fill=(110, 215, 255),
                font=font_title,
            )
            if len(clip_id) > 36:
                draw.text(
                    (14, y0 + 28),
                    f"      {clip_id[36:76]}",
                    fill=(145, 225, 255),
                    font=font_body,
                )
            draw.text(
                (14, y0 + 48),
                f"Duration: {dur:.2f}s  |  MaxClean: {max(1.0, dur - 0.5):.2f}s  |  {folder}",
                fill=(180, 235, 175),
                font=font_body,
            )
            if subjects:
                draw.text((14, y0 + 70), f"Tags: {subjects}", fill=(220, 220, 230), font=font_body)
            if summary:
                draw.text((14, y0 + 92), f"Note: {summary}", fill=(175, 180, 195), font=font_body)

            cs_path = clip.get("contact_sheet")
            if cs_path and os.path.exists(cs_path):
                try:
                    with Image.open(cs_path) as cs_img:
                        cw, ch = cs_img.size
                        cell_w, cell_h = cw // 3, ch // 3
                        coords = [
                            (0, 0, cell_w, cell_h),
                            (cell_w, cell_h, cell_w * 2, cell_h * 2),
                            (cell_w * 2, cell_h * 2, cw, ch),
                        ]
                        for t_i, box in enumerate(coords):
                            crop_img = cs_img.crop(box).resize((thumb_w, thumb_h))
                            tx = info_w + t_i * (thumb_w + 6)
                            ty = y0 + 4
                            canvas.paste(crop_img, (tx, ty))
                except Exception:
                    pass
            else:
                for t_i in range(3):
                    tx = info_w + t_i * (thumb_w + 6)
                    ty = y0 + 4
                    draw.rectangle([tx, ty, tx + thumb_w, ty + thumb_h], outline=(80, 85, 95))
                    draw.text((tx + 20, ty + 60), "Cloud Thumbnail", fill=(130, 135, 145), font=font_body)

        out_file = os.path.join(output_sheet_dir, f"catalog_sheet_{s_idx + 1:02d}.jpg")
        canvas.save(out_file, "JPEG", quality=86)
        sheet_paths.append(out_file)

    return {
        "status": "ok",
        "catalog_path": catalog_path,
        "output_sheet_dir": output_sheet_dir,
        "total_clips": len(clips),
        "clips_per_sheet": clips_per_sheet,
        "sheet_count": len(sheet_paths),
        "sheet_paths": sheet_paths,
    }
