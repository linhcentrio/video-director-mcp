---
name: video-director-mcp
description: Agent-Centric Documentary Video Editing & CapCut Draft Automation MCP Server (Go Single-Binary v2.0). Supports Streamable HTTP (/mcp), SSE (/sse), OpenAPI 3.1.0 (/openapi.json), and Stdio (--stdio) for Antigravity (AGY), Claude, Cursor, and ChatGPT Custom GPT Actions.
---

# Video Director MCP v2.0 — Multi-Protocol Agentic Video Engine

## 1. Endpoints & Protocols
- **MCP Streamable HTTP (AGY, Claude, Cursor, OpenCode):** `https://video-mcp.centrioai.app/mcp`
- **MCP SSE Transport:** `https://video-mcp.centrioai.app/sse`
- **OpenAPI 3.1.0 Schema (ChatGPT Custom GPT Actions):** `https://video-mcp.centrioai.app/openapi.json`
- **REST Tool Execution:** `POST https://video-mcp.centrioai.app/api/tools/{tool_name}`
- **Health Check:** `GET https://video-mcp.centrioai.app/health`

## 2. Core Tools (100% Zero Local AI Dependencies)
1. `media_ingest_scan`: Scan local B-roll directories or Google Drive folders (`videoMediaMetadata` + `thumbnailLink`) in `< 2s`.
2. `video_catalog_sheet`: Pack 12 clips per composite JPEG grid sheet (`clip_id`, `duration`, Start/Mid/End keyframes) for direct Agent Multimodal vision (`read_file`).
3. `audio_silence_probe`: Lock `.txt` script paragraphs and sentences to exact `ffmpeg -af silencedetect` acoustic pauses (`< 0.2s`, 0% Whisper) and segment into 4.0–6.5s shots.
4. `timeline_validate_edl`: Deterministic mathematical validator checking Zero-Loop (`shot_duration <= clip_duration`), 4–7s pacing bounds, timeline continuity, and clip reuse distance.
5. `export_capcut_draft`: Export `timeline_edl.json` directly into a complete CapCut / JianYing project draft (`draft_content.json` & `draft_info.json`) with 5 tracks and BGM `-16dB` auto-ducking volume keyframes in `< 0.5s`.
6. `video_storyboard_solve`: Match shots to B-roll clips honoring Agent `preferred_clip_id` & `agent_visual_keywords` overrides with 100% Zero-Loop guarantee.
7. `video_timeline_render_nvenc`: Render master `.mp4` with `h264_nvenc` (or CPU `libx264` fallback on headless VPS), sidechain `-16dB` audio ducking, and Planet Vista 4K `.ass` typography.
8. `video_qa_audit`: Verify rendered video duration, 0% loop, `blackdetect`, and extract verification snapshots.
9. `video_job_status` & `video_job_wait`: Poll asynchronous background jobs (prevents 45s timeout on ChatGPT Actions).
