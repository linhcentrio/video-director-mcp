"""
=============================================================================
ANTIGRAVITY OAUTH MULTIMODAL LLM CLIENT (ZERO-API-KEY & ZERO-LOCAL-VISION)
=============================================================================
- Tái sử dụng OAuth2 Bearer Token từ ~/.gemini/antigravity/oauth_creds.json.
- Hỗ trợ gửi ảnh Contact Sheet 3x3 (inlineData base64 JPEG) trực tiếp lên
  Google Antigravity CloudCode PA (gemini-3.8-flash-low / gemini-3.1-flash-lite).
- Tự động refresh token khi hết hạn và bóc tách JSON an toàn.
=============================================================================
"""

import asyncio
import base64
import json
import logging
import os
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx

logger = logging.getLogger("VideoDirector.OAuthLLM")

OAUTH_CLIENT_ID = "1071006060591-tmhssin2h21lcre235vtolojh4g403ep.apps.googleusercontent.com"
OAUTH_CLIENT_SECRET = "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"
OAUTH_REFRESH_URL = "https://oauth2.googleapis.com/token"

ANTIGRAVITY_BASE_URLS = [
    "https://daily-cloudcode-pa.googleapis.com/v1internal",
    "https://daily-cloudcode-pa.sandbox.googleapis.com/v1internal",
]

ANTIGRAVITY_MODELS = [
    os.getenv("ANTIGRAVITY_MODEL", "gemini-3.8-flash-low"),
    "gemini-3.1-flash-lite",
    "gemini-2.5-flash-lite",
]

ANTIGRAVITY_HEADERS = {
    "Content-Type": "application/json",
    "User-Agent": "antigravity/cli/1.2.7 (aidev_client; os_type=linux; arch=arm64; cl=984112147; auth_method=consumer)",
    "X-Goog-Api-Client": "google-cloud-sdk vscode_cloudshelleditor/0.1",
    "Client-Metadata": '{"ideType":"IDE_UNSPECIFIED","platform":"PLATFORM_UNSPECIFIED","pluginType":"GEMINI"}',
}


class AntigravityOAuthClient:
    """Quản lý xác thực OAuth và gọi Multimodal LLM của Antigravity."""

    def __init__(self, creds_path: Optional[str] = None):
        self._access_token: Optional[str] = None
        self._expiry_time: float = 0.0
        self._project_id: str = "aicode-consumers"
        self._lock = asyncio.Lock()
        self._custom_creds_path = Path(creds_path) if creds_path else None
        self._creds_path: Optional[Path] = None
        self._http_client: Optional[httpx.AsyncClient] = None

    def _get_http_client(self) -> httpx.AsyncClient:
        if self._http_client is None or self._http_client.is_closed:
            self._http_client = httpx.AsyncClient(
                timeout=httpx.Timeout(connect=5.0, read=45.0, write=10.0, pool=10.0),
                limits=httpx.Limits(max_keepalive_connections=15, max_connections=30, keepalive_expiry=120.0),
            )
        return self._http_client

    def _locate_creds_path(self) -> Path:
        candidates = []
        if self._custom_creds_path:
            candidates.append(self._custom_creds_path)
        env_path = os.getenv("ANTIGRAVITY_OAUTH_CREDS_PATH")
        if env_path:
            candidates.append(Path(env_path))
        candidates.extend([
            Path.home() / ".gemini" / "antigravity" / "oauth_creds.json",
            Path.home() / ".antigravity" / "oauth_creds.json",
            Path(r"C:\Users\admin\.gemini\antigravity\oauth_creds.json"),
            Path(r"G:\Other computers\LinhAI.dev\AI.dev\CentrioAI_VPS_Infrastructure\antigravity_python_sdk_oauth_vps1\oauth_creds.json"),
        ])
        for p in candidates:
            if p.exists() and p.is_file():
                return p
        return candidates[0]

    def _load_creds(self) -> Dict[str, Any]:
        if not self._creds_path or not self._creds_path.exists():
            self._creds_path = self._locate_creds_path()
        with open(self._creds_path, "r", encoding="utf-8") as f:
            return json.load(f)

    def _save_creds(self, creds: Dict[str, Any]) -> None:
        if not self._creds_path:
            self._creds_path = self._locate_creds_path()
        try:
            with open(self._creds_path, "w", encoding="utf-8") as f:
                json.dump(creds, f, indent=2)
        except Exception as e:
            logger.warning(f"Cannot save refreshed token to {self._creds_path}: {e}")

    async def get_valid_token(self, force_refresh: bool = False) -> str:
        now = time.time()
        if not force_refresh and self._access_token and (self._expiry_time - now > 300):
            return self._access_token

        async with self._lock:
            now = time.time()
            if not force_refresh and self._access_token and (self._expiry_time - now > 300):
                return self._access_token

            creds = self._load_creds()
            self._project_id = creds.get("project_id", "aicode-consumers")
            refresh_token = creds.get("refresh_token")
            access_token = creds.get("access_token")
            expiry_date = creds.get("expiry_date", 0)

            if not force_refresh and access_token and (expiry_date / 1000.0 - now > 300):
                self._access_token = access_token
                self._expiry_time = expiry_date / 1000.0
                return self._access_token

            if not refresh_token:
                raise ValueError("Missing refresh_token in oauth_creds.json")

            data = {
                "client_id": OAUTH_CLIENT_ID,
                "client_secret": OAUTH_CLIENT_SECRET,
                "refresh_token": refresh_token,
                "grant_type": "refresh_token",
            }
            client = self._get_http_client()
            resp = await client.post(OAUTH_REFRESH_URL, data=data)
            if resp.status_code != 200:
                raise RuntimeError(f"OAuth token refresh failed ({resp.status_code}): {resp.text}")

            res_json = resp.json()
            new_token = res_json["access_token"]
            expires_in = res_json.get("expires_in", 3600)
            self._access_token = new_token
            self._expiry_time = now + expires_in

            creds["access_token"] = new_token
            creds["expiry_date"] = int((now + expires_in) * 1000)
            self._save_creds(creds)
            return self._access_token

    async def get_headers(self, force_refresh: bool = False) -> Dict[str, str]:
        token = await self.get_valid_token(force_refresh=force_refresh)
        headers = dict(ANTIGRAVITY_HEADERS)
        headers["Authorization"] = f"Bearer {token}"
        return headers

    async def generate_multimodal(
        self,
        prompt: str,
        image_path: Optional[str] = None,
        system_instruction: Optional[str] = None,
        max_output_tokens: int = 1024,
        temperature: float = 0.1,
    ) -> str:
        """Gửi prompt (kèm ảnh Contact Sheet tùy chọn) lên Antigravity CloudCode PA."""
        parts: List[Dict[str, Any]] = [{"text": prompt}]
        if image_path and os.path.exists(image_path):
            with open(image_path, "rb") as f:
                b64_data = base64.b64encode(f.read()).decode("ascii")
            mime = "image/png" if image_path.lower().endswith(".png") else "image/jpeg"
            parts.append({"inlineData": {"mimeType": mime, "data": b64_data}})

        headers = await self.get_headers()
        client = self._get_http_client()
        sys_prompt = system_instruction or (
            "You are an expert Documentary Film Director and Visual Editor. "
            "Always respond with valid, clean JSON matching the requested schema."
        )

        last_err = None
        for model in ANTIGRAVITY_MODELS:
            body = {
                "model": model,
                "project": self._project_id,
                "userAgent": "antigravity",
                "requestType": "agent",
                "requestId": f"req-vd-{int(time.time() * 1000)}",
                "request": {
                    "contents": [{"role": "user", "parts": parts}],
                    "system_instruction": {"parts": [{"text": sys_prompt}]},
                    "generationConfig": {
                        "temperature": temperature,
                        "maxOutputTokens": max_output_tokens,
                    },
                },
            }
            for base_url in ANTIGRAVITY_BASE_URLS:
                url = f"{base_url}:streamGenerateContent?alt=sse"
                try:
                    chunks: List[str] = []
                    async with client.stream("POST", url, headers=headers, json=body, timeout=35.0) as resp:
                        if resp.status_code == 401:
                            headers = await self.get_headers(force_refresh=True)
                            continue
                        if resp.status_code != 200:
                            err_body = await resp.aread()
                            last_err = f"HTTP {resp.status_code}: {err_body.decode('utf-8', errors='replace')[:200]}"
                            continue
                        async for line in resp.aiter_lines():
                            if not line or not line.startswith("data:"):
                                continue
                            raw_str = line[5:].strip()
                            if not raw_str or raw_str == "[DONE]":
                                continue
                            try:
                                evt = json.loads(raw_str)
                                cand_parts = (
                                    evt.get("response", {})
                                    .get("candidates", [{}])[0]
                                    .get("content", {})
                                    .get("parts", [])
                                )
                                for p in cand_parts:
                                    if not p.get("thought") and "text" in p:
                                        chunks.append(p["text"])
                            except Exception:
                                continue
                    full_text = "".join(chunks).strip()
                    if full_text:
                        return full_text
                except Exception as e:
                    last_err = str(e)
                    continue

        raise RuntimeError(f"All Antigravity LLM endpoints failed. Last error: {last_err}")

    @staticmethod
    def extract_json(text: str) -> Dict[str, Any]:
        """Trích xuất JSON an toàn từ chuỗi markdown của LLM."""
        cleaned = text.strip()
        fence_match = re.search(r"```(?:json)?\s*(\{.*?\}|\[.*?\])\s*```", cleaned, re.DOTALL)
        if fence_match:
            cleaned = fence_match.group(1)
        else:
            brace_start = cleaned.find("{")
            brace_end = cleaned.rfind("}")
            if brace_start != -1 and brace_end != -1 and brace_end > brace_start:
                cleaned = cleaned[brace_start : brace_end + 1]
        return json.loads(cleaned)


oauth_llm_client = AntigravityOAuthClient()
