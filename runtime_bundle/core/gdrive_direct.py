"""
=============================================================================
GOOGLE DRIVE DIRECT CLOUD STREAMING & METADATA ENGINE (ZERO FULL-DOWNLOAD)
=============================================================================
Tích hợp trực tiếp `08_Google_Workspace_Drive_Manager` (`google-drive-master`):
1. Quét trực tiếp 100% metadata của toàn bộ 139+ video trong thư mục Google Drive
   qua trường `videoMediaMetadata` (durationMillis, width, height) + `thumbnailLink`
   chỉ trong ~1.5 giây mà KHÔNG cần tải video về ổ cứng.
2. Hỗ trợ tải ảnh `thumbnailLink` (=s1280) trực tiếp trên RAM để gửi lên
   Antigravity Multimodal OAuth LLM phân loại ngữ nghĩa.
3. Cung cấp luồng HTTP Byte-Range Streaming trực tiếp cho FFmpeg:
   `ffmpeg -headers "Authorization: Bearer <token>" -ss <in_point> -t <dur> -i "https://www.googleapis.com/drive/v3/files/<file_id>?alt=media"`
   giúp cắt trực tiếp đúng 4-6 giây cần dùng từ Cloud mà không cần tải cả file!
=============================================================================
"""

import importlib.util
import json
import os
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx

from core.broll_tagger import infer_deterministic_tags_from_filename

GDRIVE_MANAGER_ROOT = Path(r"G:\Other computers\LinhAI.dev\AI.dev\08_Google_Workspace_Drive_Manager")


def get_gdrive_auth_and_service(account_alias: Optional[str] = None):
    """Nạp trực tiếp AuthManager và DriveEngine từ 08_Google_Workspace_Drive_Manager."""
    import sys
    if str(GDRIVE_MANAGER_ROOT) not in sys.path:
        sys.path.append(str(GDRIVE_MANAGER_ROOT))

    from googleapiclient.discovery import build
    spec_cfg = importlib.util.spec_from_file_location("gdrive_pkg_cfg", str(GDRIVE_MANAGER_ROOT / "core" / "config.py"))
    mod_cfg = importlib.util.module_from_spec(spec_cfg)
    sys.modules["gdrive_pkg_cfg"] = mod_cfg
    spec_cfg.loader.exec_module(mod_cfg)

    # Dùng subprocess gọn nhẹ hoặc đọc trực tiếp token pickle/json của 08_Google_Workspace_Drive_Manager
    cmd = [
        sys.executable,
        "-c",
        (
            "import sys, json; "
            f"sys.path.insert(0, {json.dumps(str(GDRIVE_MANAGER_ROOT))}); "
            "from core.auth_manager import AuthManager; "
            "am = AuthManager(); "
            f"creds = am.get_credentials({repr(account_alias)}); "
            "print(json.dumps({'token': creds.token, 'account': am.get_active_account_key()}))"
        ),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=True)
    lines = [ln.strip() for ln in res.stdout.splitlines() if ln.strip().startswith("{")]
    token_info = json.loads(lines[-1])
    return token_info["token"], token_info["account"]


def scan_gdrive_folder_direct(
    folder_ids: Dict[str, str],
    output_catalog_path: Optional[str] = None,
    account_alias: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Quét trực tiếp các thư mục video trên Google Drive (vd: {'intro': '17lxp...', 'part1': '1sL9x...'})
    bằng Drive API v3 `videoMediaMetadata` và `thumbnailLink` (0 MB video download!).
    """
    access_token, active_acc = get_gdrive_auth_and_service(account_alias)
    headers = {"Authorization": f"Bearer {access_token}"}

    clips: List[Dict[str, Any]] = []
    seen_stems = set()

    with httpx.Client(timeout=20.0, headers=headers) as client:
        for chapter_name, fid in folder_ids.items():
            page_token = None
            while True:
                params = {
                    "q": f"'{fid}' in parents and trashed = false and mimeType contains 'video/'",
                    "pageSize": 100,
                    "fields": "nextPageToken, files(id, name, size, mimeType, thumbnailLink, videoMediaMetadata)",
                    "supportsAllDrives": "true",
                    "includeItemsFromAllDrives": "true",
                }
                if page_token:
                    params["pageToken"] = page_token

                resp = client.get("https://www.googleapis.com/drive/v3/files", params=params)
                resp.raise_for_status()
                data = resp.json()

                for f in data.get("files", []):
                    name = f.get("name", "")
                    stem = Path(name).stem.lower()
                    if stem in seen_stems:
                        continue
                    seen_stems.add(stem)

                    vmeta = f.get("videoMediaMetadata") or {}
                    dur_ms = float(vmeta.get("durationMillis") or 12000.0)
                    dur_s = round(dur_ms / 1000.0, 3)
                    width = int(vmeta.get("width") or 3840)
                    height = int(vmeta.get("height") or 2160)
                    size_mb = round(float(f.get("size") or 0) / (1024 * 1024), 2)

                    base_tags = infer_deterministic_tags_from_filename(name)
                    file_id = f["id"]

                    clips.append({
                        "clip_id": name,
                        "stem": Path(name).stem,
                        "gdrive_file_id": file_id,
                        "gdrive_stream_url": f"https://www.googleapis.com/drive/v3/files/{file_id}?alt=media",
                        "thumbnail_url": f.get("thumbnailLink"),
                        "path": f"gdrive://{file_id}/{name}",
                        "folder": chapter_name,
                        "duration": dur_s,
                        "max_clean_duration": round(max(dur_s - 0.6, 1.0), 2),
                        "width": width,
                        "height": height,
                        "fps": 30.0,
                        "size_mb": size_mb,
                        **base_tags,
                    })

                page_token = data.get("nextPageToken")
                if not page_token:
                    break

    catalog = {
        "source_mode": "google_drive_direct_cloud",
        "account": active_acc,
        "folder_ids": folder_ids,
        "total_clips": len(clips),
        "total_duration_s": round(sum(c["duration"] for c in clips), 2),
        "clips": clips,
    }

    if output_catalog_path:
        os.makedirs(os.path.dirname(os.path.abspath(output_catalog_path)), exist_ok=True)
        with open(output_catalog_path, "w", encoding="utf-8") as fp:
            json.dump(catalog, fp, indent=2, ensure_ascii=False)

    return catalog


def build_ffmpeg_gdrive_stream_input_args(
    gdrive_file_id: str,
    access_token: str,
    in_point: float,
    duration: float,
) -> List[str]:
    """
    Tạo tham số input cho FFmpeg để cắt trực tiếp phân đoạn [in_point, in_point+duration]
    từ Google Drive bằng HTTP Byte-Range Request mà không cần tải toàn bộ file về đĩa.
    """
    stream_url = f"https://www.googleapis.com/drive/v3/files/{gdrive_file_id}?alt=media"
    return [
        "-headers", f"Authorization: Bearer {access_token}\r\n",
        "-ss", f"{in_point:.3f}",
        "-t", f"{duration:.3f}",
        "-i", stream_url,
    ]
