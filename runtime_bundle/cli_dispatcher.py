#!/usr/bin/env python3
"""
Internal CLI Dispatcher embedded inside the `video-director-mcp` Go Binary.
Invoked by the Go MCP/OpenAPI server with:
  python3 cli_dispatcher.py <tool_name> <json_payload>
Outputs a single JSON object to stdout.
"""

import asyncio
import json
import os
import sys
import traceback
from pathlib import Path
from typing import Any, Dict

BUNDLE_DIR = Path(__file__).resolve().parent
os.environ["VIDEO_DIRECTOR_BUNDLE_DIR"] = str(BUNDLE_DIR)
sys.path.insert(0, str(BUNDLE_DIR))

from core.broll_tagger import enrich_catalog_async
from core.capcut_exporter import export_edl_to_capcut_draft
from core.contact_sheet import generate_multi_clip_catalog_sheets, scan_media_directory
from core.gdrive_direct import scan_gdrive_folder_direct
from core.nvenc_renderer import render_edl_to_master_video
from core.pacing_engine import build_paced_beats_and_shots, detect_audio_silences
from core.qa_auditor import audit_master_video
from core.storyboard_solver import solve_storyboard
from core.timeline_validator import validate_timeline_edl


def dispatch_tool(tool_name: str, args: Dict[str, Any]) -> Dict[str, Any]:
    if tool_name in ("media_ingest_scan", "video_catalog_scan", "video_gdrive_catalog_scan"):
        folder_ids = args.get("gdrive_folder_ids") or args.get("folder_ids")
        out_cat = str(args.get("output_catalog_path") or "/tmp/broll_catalog.json")
        if folder_ids:
            cat = scan_gdrive_folder_direct(
                folder_ids=folder_ids,
                output_catalog_path=out_cat,
                account_alias=args.get("account_alias"),
            )
            return {
                "status": "ok",
                "source_mode": "google_drive_direct_cloud",
                "catalog_path": out_cat,
                "total_clips": cat["total_clips"],
                "total_duration_s": cat["total_duration_s"],
            }
        media_dir = str(args.get("media_dir") or "")
        cat = scan_media_directory(
            media_dir=media_dir,
            output_catalog_path=out_cat,
            max_workers=int(args.get("max_workers", 6)),
        )
        return {
            "status": "ok",
            "source_mode": "local_disk",
            "catalog_path": out_cat,
            "total_clips": cat["total_clips"],
            "total_duration_s": cat["total_duration_s"],
            "contact_sheet_dir": cat["contact_sheet_dir"],
        }

    if tool_name == "video_catalog_sheet":
        return generate_multi_clip_catalog_sheets(
            catalog_path=str(args["catalog_path"]),
            output_sheet_dir=args.get("output_sheet_dir"),
            clips_per_sheet=int(args.get("clips_per_sheet", 12)),
        )

    if tool_name == "video_catalog_enrich_llm":
        cat_path = str(args["catalog_path"])
        cat = asyncio.run(
            enrich_catalog_async(
                catalog_path=cat_path,
                concurrency=int(args.get("concurrency", 5)),
                use_llm_vision=bool(args.get("use_llm_vision", True)),
            )
        )
        return {
            "status": "ok",
            "catalog_path": cat_path,
            "total_clips": cat.get("total_clips", 0),
            "llm_enriched_count": cat.get("llm_enriched_count", 0),
        }

    if tool_name in ("audio_silence_probe", "video_script_beat_segment"):
        audio_path = str(args["audio_path"])
        out_beats = args.get("output_beats_path")
        if not out_beats:
            return detect_audio_silences(
                audio_path=audio_path,
                noise_db=float(args.get("noise_db", -35.0)),
                min_silence_sec=float(args.get("min_silence_sec", 0.14)),
            )
        res = build_paced_beats_and_shots(
            audio_path=audio_path,
            output_beats_path=str(out_beats),
            min_shot_dur=float(args.get("min_shot_dur", 4.0)),
            max_shot_dur=float(args.get("max_shot_dur", 6.5)),
            part2_start_time=float(args.get("part2_start_time", 164.04)),
            parts_config=args.get("parts_config"),
        )
        return {
            "status": "ok",
            "alignment_engine": res["alignment_engine"],
            "zero_whisper": res["zero_whisper"],
            "beats_path": out_beats,
            "total_duration": res["total_duration"],
            "paragraph_count": res["paragraph_count"],
            "shot_count": res["shot_count"],
            "avg_shot_duration": res["avg_shot_duration"],
            "min_shot_duration": res["min_shot_duration"],
            "max_shot_duration": res["max_shot_duration"],
            "caption_count": len(res["captions"]),
        }

    if tool_name == "timeline_validate_edl":
        return validate_timeline_edl(
            edl_path=str(args["edl_path"]),
            catalog_path=args.get("catalog_path"),
            min_shot_dur=float(args.get("min_shot_dur", 3.0)),
            max_shot_dur=float(args.get("max_shot_dur", 7.5)),
            min_reuse_gap_shots=int(args.get("min_reuse_gap_shots", 12)),
        )

    if tool_name == "export_capcut_draft":
        return export_edl_to_capcut_draft(
            edl_path=str(args["edl_path"]),
            output_draft_root=str(args["output_draft_root"]),
            draft_name=str(args.get("draft_name", "JAPAN_DOCUMENTARY_V2_DRAFT")),
            bgm_audio_path=args.get("bgm_audio_path"),
            width=int(args.get("width", 1920)),
            height=int(args.get("height", 1080)),
            fps=int(args.get("fps", 30)),
        )

    if tool_name == "video_storyboard_solve":
        edl = solve_storyboard(
            beats_path=str(args["beats_path"]),
            catalog_path=str(args["catalog_path"]),
            output_edl_path=str(args["output_edl_path"]),
        )
        return {
            "status": "ok",
            "edl_path": str(args["output_edl_path"]),
            "total_shots": edl["total_shots"],
            "unique_clips_used": edl["unique_clips_used"],
            "zero_loop_all_passed": edl["zero_loop_all_passed"],
        }

    if tool_name == "video_timeline_render_nvenc":
        res = render_edl_to_master_video(
            edl_path=str(args["edl_path"]),
            output_mp4_path=str(args["output_mp4_path"]),
            work_dir=args.get("work_dir"),
            max_workers=int(args.get("max_workers", 3)),
        )
        return {"status": "ok", **res}

    if tool_name == "video_qa_audit":
        return audit_master_video(
            video_path=str(args["video_path"]),
            edl_path=str(args["edl_path"]),
            output_report_path=args.get("output_report_path"),
        )

    raise ValueError(f"Unknown tool_name: {tool_name}")


def main() -> None:
    if len(sys.argv) < 2:
        print(json.dumps({"error": "Usage: cli_dispatcher.py <tool_name> [json_args]"}))
        sys.exit(1)

    tool_name = sys.argv[1]
    raw_args = sys.argv[2] if len(sys.argv) >= 3 else "{}"
    try:
        args = json.loads(raw_args) if raw_args.strip() else {}
        result = dispatch_tool(tool_name, args)
        print(json.dumps(result, ensure_ascii=False))
    except Exception as exc:
        print(
            json.dumps(
                {
                    "status": "error",
                    "error": str(exc),
                    "traceback": traceback.format_exc(),
                },
                ensure_ascii=False,
            )
        )
        sys.exit(1)


if __name__ == "__main__":
    main()
