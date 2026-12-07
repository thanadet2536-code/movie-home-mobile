#!/usr/bin/env python3
"""HomeStream PC - LAN media server, UDP discovery, and VLC-themed Tkinter GUI.

Zero third-party dependencies (Python 3 stdlib only).
Can be imported cleanly in headless/CI environments without tkinter or DISPLAY.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import mimetypes
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Iterable
from urllib.parse import parse_qs, urlparse

APP_VERSION = "0.1.0"
GITHUB_REPO = "thanadet2536-code/movie-home-mobile"
DEFAULT_HTTP_PORT = 8765
DEFAULT_DISCOVERY_PORT = 8766
DISCOVERY_MAGIC = b"HOMESTREAM_DISCOVER"

VIDEO = frozenset({".mp4", ".mkv", ".webm", ".mov", ".avi", ".m4v", ".ts"})
AUDIO = frozenset({".mp3", ".flac", ".m4a", ".ogg", ".wav", ".aac"})
SUB_EXTS = frozenset({".srt", ".vtt"})

MIME_TYPES = {
    ".mp4": "video/mp4",
    ".mkv": "video/x-matroska",
    ".webm": "video/webm",
    ".mov": "video/quicktime",
    ".avi": "video/x-msvideo",
    ".m4v": "video/x-m4v",
    ".ts": "video/mp2t",
    ".mp3": "audio/mpeg",
    ".flac": "audio/flac",
    ".m4a": "audio/mp4",
    ".ogg": "audio/ogg",
    ".wav": "audio/wav",
    ".aac": "audio/aac",
}

_BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_CONFIG_PATH = os.path.join(_BASE_DIR, "folders.json")
DEFAULT_PLAYER_HTML_PATH = os.path.join(_BASE_DIR, "player.html")

_LANG_MAP = {
    "th": ("th", "ไทย"),
    "tha": ("th", "ไทย"),
    "thai": ("th", "ไทย"),
    "en": ("en", "English"),
    "eng": ("en", "English"),
    "english": ("en", "English"),
    "ja": ("ja", "日本語"),
    "jp": ("ja", "日本語"),
    "jpn": ("ja", "日本語"),
    "japanese": ("ja", "日本語"),
    "zh": ("zh", "中文"),
    "zho": ("zh", "中文"),
    "chi": ("zh", "中文"),
    "cn": ("zh", "中文"),
    "chs": ("zh", "中文 (简体)"),
    "cht": ("zh", "中文 (繁體)"),
    "chinese": ("zh", "中文"),
    "ko": ("ko", "한국어"),
    "kor": ("ko", "한국어"),
    "korean": ("ko", "한국어"),
    "fr": ("fr", "Français"),
    "fre": ("fr", "Français"),
    "fra": ("fr", "Français"),
    "de": ("de", "Deutsch"),
    "ger": ("de", "Deutsch"),
    "deu": ("de", "Deutsch"),
    "es": ("es", "Español"),
    "spa": ("es", "Español"),
    "vi": ("vi", "Tiếng Việt"),
    "vie": ("vi", "Tiếng Việt"),
    "id": ("id", "Bahasa Indonesia"),
    "ind": ("id", "Bahasa Indonesia"),
    "ms": ("ms", "Bahasa Melayu"),
    "msa": ("ms", "Bahasa Melayu"),
    "may": ("ms", "Bahasa Melayu"),
}
_NON_LANG_TAGS = frozenset({"cc", "sdh", "hi", "forced", "full", "default", "sub", "subs", "hd", "sd"})
_STREAM_CHUNK_SIZE = 262144


def natural_sort_key(text: str) -> tuple[list[tuple[int, Any]], str]:
    """Return a deterministic natural sort key for filenames."""
    folded = text.casefold()
    tokens: list[tuple[int, Any]] = []
    for part in re.split(r"(\d+)", folded):
        if not part:
            continue
        if part.isdigit():
            tokens.append((0, int(part)))
        else:
            tokens.append((1, part))
    return (tokens, folded)


def parse_version(version_str: str) -> tuple[int, int, int]:
    """Parse semver-like version strings (e.g., 'v0.1.0', '1.2.3-beta') into (major, minor, patch)."""
    if not isinstance(version_str, str):
        return (0, 0, 0)
    cleaned = version_str.strip()
    if cleaned.startswith(("v", "V")):
        cleaned = cleaned[1:]
    core = cleaned.split("+", 1)[0].split("-", 1)[0]
    if not core:
        return (0, 0, 0)
    parts: list[int] = []
    for seg in core.split(".")[:3]:
        m = re.match(r"^\d+", seg.strip())
        parts.append(int(m.group(0)) if m else 0)
    while len(parts) < 3:
        parts.append(0)
    return (parts[0], parts[1], parts[2])


def is_allowed_path(
    path: str,
    roots: Iterable[str],
    allowed_exts: set[str] | frozenset[str] | None = None,
) -> bool:
    """Strictly validate that path is an existing regular file under one of roots with an allowed ext."""
    if not path or not isinstance(path, str) or "\x00" in path:
        return False
    try:
        target_real = os.path.normcase(os.path.realpath(path))
    except (OSError, ValueError, TypeError):
        return False

    if not os.path.isfile(target_real):
        return False

    if allowed_exts is not None:
        raw_ext = os.path.splitext(path)[1].lower()
        real_ext = os.path.splitext(target_real)[1].lower()
        if raw_ext not in allowed_exts or real_ext not in allowed_exts:
            return False

    for root in roots:
        if not root or not isinstance(root, str) or "\x00" in root:
            continue
        try:
            root_real = os.path.normcase(os.path.realpath(root))
            if not os.path.isdir(root_real):
                continue
            if os.path.commonpath([root_real, target_real]) == root_real:
                return True
        except (OSError, ValueError, TypeError):
            continue
    return False


def decode_subtitle_bytes(raw: bytes) -> str:
    """Decode subtitle bytes trying utf-16 (if BOM), utf-8-sig, cp874, then latin-1."""
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            return raw.decode("utf-16")
        except UnicodeDecodeError:
            pass
    for enc in ("utf-8-sig", "cp874", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1", errors="replace")


def srt_to_vtt(text: str) -> str:
    """Convert SubRip (.srt) text into valid WebVTT (.vtt)."""
    cleaned = text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n").lstrip("\n")
    converted = re.sub(r"(\d{1,2}:\d{2}:\d{2}),(\d{3})", r"\1.\2", cleaned)
    return "WEBVTT\n\n" + converted


def _extract_subtitle_meta(tag: str, ext: str) -> tuple[str, str]:
    ext_upper = ext[1:].upper()
    if not tag:
        return ("und", f"Default ({ext_upper})")

    tokens = [t for t in re.split(r"[._-]+", tag) if t]
    if not tokens:
        return ("und", f"Default ({ext_upper})")

    first_lower = tokens[0].lower()
    if first_lower in _LANG_MAP:
        lang, lang_name = _LANG_MAP[first_lower]
        rest = " ".join(tokens[1:])
        suffix = f" - {rest}" if rest else ""
        return (lang, f"{lang_name}{suffix} ({ext_upper})")

    if len(first_lower) == 2 and first_lower.isascii() and first_lower.isalpha() and first_lower not in _NON_LANG_TAGS:
        rest = " ".join(tokens[1:])
        suffix = f" - {rest}" if rest else ""
        return (first_lower, f"{first_lower.upper()}{suffix} ({ext_upper})")

    for idx, tok in enumerate(tokens[1:], start=1):
        t_low = tok.lower()
        if t_low in _LANG_MAP:
            lang, lang_name = _LANG_MAP[t_low]
            others = [t for j, t in enumerate(tokens) if j != idx]
            suffix = f" - {' '.join(others)}" if others else ""
            return (lang, f"{lang_name}{suffix} ({ext_upper})")

    return ("und", f"{tag} ({ext_upper})")


def _match_subtitles(
    media_filename: str,
    dir_subs: list[tuple[str, str, str]],
    other_media_stems_folded: set[str],
) -> list[dict[str, str]]:
    stem = os.path.splitext(media_filename)[0]
    stem_folded = stem.casefold()
    stem_len = len(stem)
    matched: list[tuple[tuple[int, int, tuple[list[tuple[int, Any]], str]], dict[str, str]]] = []

    for sub_filename, sub_path, sub_ext in dir_subs:
        sub_stem = os.path.splitext(sub_filename)[0]
        sub_stem_folded = sub_stem.casefold()

        exact = sub_stem_folded == stem_folded
        if exact:
            tag = ""
        elif (
            len(sub_stem) > stem_len + 1
            and sub_stem_folded.startswith(stem_folded)
            and sub_stem[stem_len] in (".", "_", "-")
        ):
            if sub_stem_folded in other_media_stems_folded:
                continue
            tag = sub_stem[stem_len + 1 :]
        else:
            continue

        lang, label = _extract_subtitle_meta(tag, sub_ext)
        lang_priority = 0 if lang == "th" else (1 if exact else 2)
        ext_priority = 0 if sub_ext == ".vtt" else 1
        sort_tuple = (lang_priority, ext_priority, natural_sort_key(sub_filename))
        matched.append(
            (
                sort_tuple,
                {
                    "path": sub_path,
                    "label": label,
                    "lang": lang,
                    "ext": sub_ext,
                },
            )
        )

    matched.sort(key=lambda pair: pair[0])
    return [entry for _, entry in matched]


def scan_media(roots: Iterable[str]) -> list[dict[str, Any]]:
    """Recursively scan roots for supported video/audio files and matching subtitles."""
    media_exts = VIDEO | AUDIO
    items: list[dict[str, Any]] = []
    seen_real_paths: set[str] = set()

    for root in roots:
        if not root or not isinstance(root, str):
            continue
        root_abs = os.path.abspath(root)
        root_real = os.path.normcase(os.path.realpath(root_abs))
        if not os.path.isdir(root_real):
            continue

        for dp, dirnames, filenames in os.walk(root_abs, followlinks=False):
            dirnames.sort(key=natural_sort_key)

            media_files: list[tuple[str, str, str]] = []
            dir_subs: list[tuple[str, str, str]] = []
            media_stems_folded: set[str] = set()

            for fn in filenames:
                ext = os.path.splitext(fn)[1].lower()
                full_path = os.path.abspath(os.path.join(dp, fn))
                if ext in media_exts:
                    if is_allowed_path(full_path, (root_abs,), media_exts):
                        media_files.append((fn, full_path, ext))
                        media_stems_folded.add(os.path.splitext(fn)[0].casefold())
                elif ext in SUB_EXTS:
                    if is_allowed_path(full_path, (root_abs,), SUB_EXTS):
                        dir_subs.append((fn, full_path, ext))

            for fn, full_path, ext in media_files:
                norm_real = os.path.normcase(os.path.realpath(full_path))
                if norm_real in seen_real_paths:
                    continue
                seen_real_paths.add(norm_real)

                try:
                    stat_res = os.stat(norm_real)
                except OSError:
                    continue

                stem = os.path.splitext(fn)[0]
                other_stems = media_stems_folded - {stem.casefold()}
                subs = _match_subtitles(fn, dir_subs, other_stems)
                rel_dir = os.path.relpath(dp, root_abs)
                item_id = hashlib.sha1(norm_real.encode("utf-8")).hexdigest()

                items.append(
                    {
                        "id": item_id,
                        "name": fn,
                        "title": stem,
                        "path": full_path,
                        "kind": "video" if ext in VIDEO else "audio",
                        "ext": ext,
                        "size": int(stat_res.st_size),
                        "mtime": int(stat_res.st_mtime),
                        "folder": rel_dir if rel_dir else ".",
                        "root": root_abs,
                        "subs": subs,
                    }
                )

    items.sort(key=lambda item: (natural_sort_key(item["name"]), item["path"].casefold()))
    return items


def _is_valid_ipv4(ip: str) -> bool:
    if not ip or ip == "0.0.0.0":
        return False
    try:
        socket.inet_aton(ip)
    except OSError:
        return False
    return True


def _lan_priority(ip: str) -> int:
    if ip.startswith("192.168."):
        return 0
    if ip.startswith("10."):
        return 1
    if ip.startswith("172."):
        try:
            second = int(ip.split(".")[1])
            if 16 <= second <= 31:
                return 2
        except (IndexError, ValueError):
            pass
    if ip.startswith("169.254."):
        return 4
    return 3


def get_local_ips() -> list[str]:
    """Discover local LAN IPv4 addresses reliably even without internet connectivity."""
    candidates: list[str] = []

    def add_ip(ip: str) -> None:
        if _is_valid_ipv4(ip) and ip not in candidates:
            candidates.append(ip)

    # Probe offline/LAN routing targets first; UDP connect sends no packets.
    for target in (("10.255.255.255", 1), ("192.168.1.1", 80), ("172.16.0.1", 80), ("8.8.8.8", 80)):
        sock = None
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.settimeout(0.2)
            sock.connect(target)
            add_ip(sock.getsockname()[0])
        except OSError:
            pass
        finally:
            if sock is not None:
                try:
                    sock.close()
                except OSError:
                    pass

    hostname = socket.gethostname()
    try:
        _, _, ip_list = socket.gethostbyname_ex(hostname)
        for ip in ip_list:
            add_ip(ip)
    except OSError:
        pass

    try:
        for info in socket.getaddrinfo(hostname, None, socket.AF_INET):
            add_ip(info[4][0])
    except OSError:
        pass

    non_loopback = [ip for ip in candidates if not ip.startswith("127.")]
    if non_loopback:
        non_link_local = [ip for ip in non_loopback if not ip.startswith("169.254.")]
        ordered = non_link_local if non_link_local else non_loopback
        # Preserve probed default-route IP first if it is private LAN, otherwise sort by LAN priority.
        if ordered and _lan_priority(ordered[0]) <= 2:
            rest = sorted(ordered[1:], key=_lan_priority)
            return [ordered[0]] + rest
        return sorted(ordered, key=_lan_priority)

    return ["127.0.0.1"]


def check_github_update(
    current_version: str = APP_VERSION,
    repo: str = GITHUB_REPO,
    timeout: float = 5.0,
) -> dict[str, Any] | None:
    """Check GitHub Releases latest endpoint for a newer stable release."""
    url = f"https://api.github.com/repos/{repo}/releases/latest"
    req = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": f"HomeStream-PC/{current_version}",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if getattr(resp, "status", 200) != 200:
                return None
            data = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError, ValueError):
        return None

    if not isinstance(data, dict):
        return None
    if data.get("draft") or data.get("prerelease"):
        return None

    tag_name = str(data.get("tag_name") or "").strip()
    if not tag_name:
        return None
    # Skip tagged pre-releases such as v0.2.0-rc1
    if "-" in tag_name.lstrip("vV"):
        return None

    if parse_version(tag_name) > parse_version(current_version):
        return {
            "version": tag_name.lstrip("vV"),
            "tag": tag_name,
            "name": str(data.get("name") or tag_name),
            "url": str(data.get("html_url") or f"https://github.com/{repo}/releases/latest"),
            "notes": str(data.get("body") or ""),
            "assets": data.get("assets") if isinstance(data.get("assets"), list) else [],
        }
    return None


def load_folders_config(cfg_path: str = DEFAULT_CONFIG_PATH) -> list[str]:
    """Load saved shared folder list safely."""
    if not os.path.isfile(cfg_path):
        return []
    try:
        with open(cfg_path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if not isinstance(data, list):
            return []
        result: list[str] = []
        seen: set[str] = set()
        for entry in data:
            if isinstance(entry, str) and entry.strip():
                norm = os.path.normcase(os.path.abspath(entry))
                if norm not in seen:
                    seen.add(norm)
                    result.append(os.path.abspath(entry))
        return result
    except (OSError, ValueError):
        return []


def save_folders_config(cfg_path: str, folders: Iterable[str]) -> None:
    """Atomically persist shared folder list using tempfile + os.replace."""
    abs_cfg = os.path.abspath(cfg_path)
    parent = os.path.dirname(abs_cfg) or "."
    os.makedirs(parent, exist_ok=True)
    payload = [os.path.abspath(f) for f in folders if isinstance(f, str) and f.strip()]

    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=parent,
            prefix=".folders_",
            suffix=".tmp",
            delete=False,
        ) as tmp:
            tmp_path = tmp.name
            json.dump(payload, tmp, ensure_ascii=False, indent=2)
            tmp.write("\n")
            tmp.flush()
            os.fsync(tmp.fileno())
        os.replace(tmp_path, abs_cfg)
        tmp_path = None
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


def _parse_single_range(range_header: str | None, file_size: int) -> tuple[str, int, int]:
    """Parse RFC 7233 single byte range. Returns ('none'|'ok'|'invalid', start, end)."""
    if not range_header:
        return ("none", 0, max(0, file_size - 1))

    hdr = range_header.strip()
    if not hdr.lower().startswith("bytes="):
        return ("none", 0, max(0, file_size - 1))

    if file_size <= 0:
        return ("invalid", 0, 0)

    spec = hdr[6:].strip()
    if "," in spec or "-" not in spec:
        return ("invalid", 0, 0)

    start_str, _, end_str = spec.partition("-")
    start_str = start_str.strip()
    end_str = end_str.strip()

    if not start_str and not end_str:
        return ("invalid", 0, 0)

    if not start_str:
        if not end_str.isdigit():
            return ("invalid", 0, 0)
        suffix = int(end_str)
        if suffix <= 0:
            return ("invalid", 0, 0)
        start = max(0, file_size - suffix)
        return ("ok", start, file_size - 1)

    if not start_str.isdigit():
        return ("invalid", 0, 0)
    start = int(start_str)
    if start >= file_size:
        return ("invalid", 0, 0)

    if not end_str:
        return ("ok", start, file_size - 1)

    if not end_str.isdigit():
        return ("invalid", 0, 0)
    end = int(end_str)
    if start > end:
        return ("invalid", 0, 0)
    return ("ok", start, min(end, file_size - 1))


def _guess_media_mime(path: str) -> str:
    ext = os.path.splitext(path)[1].lower()
    if ext in MIME_TYPES:
        return MIME_TYPES[ext]
    guessed, _ = mimetypes.guess_type(path)
    return guessed or "application/octet-stream"


class MediaRequestHandler(BaseHTTPRequestHandler):
    """HTTP request handler serving HomeStream web player, JSON APIs, media stream, and subtitles."""

    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:
        return

    def finish(self) -> None:
        try:
            super().finish()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass

    def _add_cors_headers(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, HEAD, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Range, Content-Type")
        self.send_header(
            "Access-Control-Expose-Headers",
            "Content-Range, Accept-Ranges, Content-Length, Content-Type",
        )

    def _send_bytes(
        self,
        data: bytes,
        content_type: str,
        code: int = 200,
        cors: bool = False,
        head_only: bool = False,
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        if cors:
            self._add_cors_headers()
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        if not head_only and data:
            try:
                self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass

    def _send_json(self, obj: Any, code: int = 200, head_only: bool = False) -> None:
        payload = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self._send_bytes(payload, "application/json; charset=utf-8", code=code, cors=True, head_only=head_only)

    def _send_status(self, code: int, message: str, cors: bool = False, head_only: bool = False) -> None:
        body = json.dumps({"error": message, "status": code}, ensure_ascii=False).encode("utf-8")
        self._send_bytes(body, "application/json; charset=utf-8", code=code, cors=cors, head_only=head_only)

    def _load_player_html(self) -> bytes:
        html_path = self.server.player_html_path  # type: ignore[attr-defined]
        if html_path and os.path.isfile(html_path):
            try:
                with open(html_path, "r", encoding="utf-8") as fh:
                    return fh.read().encode("utf-8")
            except OSError:
                pass
        return b"<!doctype html><html lang='th'><meta charset='utf-8'><title>HomeStream</title><body><h1>HomeStream</h1></body></html>"

    def do_OPTIONS(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path.startswith("/api/") or parsed.path in ("/stream", "/subtitle"):
            self.send_response(204)
            self._add_cors_headers()
            self.send_header("Content-Length", "0")
            self.end_headers()
        else:
            self._send_status(404, "Not found")

    def do_HEAD(self) -> None:
        self._handle_request(head_only=True)

    def do_GET(self) -> None:
        self._handle_request(head_only=False)

    def _handle_request(self, head_only: bool = False) -> None:
        parsed = urlparse(self.path)
        query = parse_qs(parsed.query, keep_blank_values=True)
        roots = self.server.get_roots()  # type: ignore[attr-defined]

        if parsed.path == "/":
            self._send_bytes(
                self._load_player_html(),
                "text/html; charset=utf-8",
                code=200,
                head_only=head_only,
            )
            return

        if parsed.path == "/api/info":
            items = scan_media(roots)
            video_count = sum(1 for item in items if item["kind"] == "video")
            audio_count = sum(1 for item in items if item["kind"] == "audio")
            info = {
                "name": self.server.server_name_label,  # type: ignore[attr-defined]
                "version": APP_VERSION,
                "port": int(self.server.server_port),
                "folders": len(roots),
                "counts": {"video": video_count, "audio": audio_count},
                "ffmpeg": bool(shutil.which("ffmpeg")),
            }
            self._send_json(info, code=200, head_only=head_only)
            return

        if parsed.path == "/api/list":
            items = scan_media(roots)
            self._send_json(items, code=200, head_only=head_only)
            return

        if parsed.path == "/subtitle":
            raw_path = query.get("path", [""])[0]
            if not is_allowed_path(raw_path, roots, SUB_EXTS):
                self._send_status(404, "Subtitle not found", cors=True, head_only=head_only)
                return

            target_real = os.path.realpath(raw_path)
            try:
                with open(target_real, "rb") as fh:
                    raw_bytes = fh.read()
            except OSError:
                self._send_status(404, "Subtitle unreadable", cors=True, head_only=head_only)
                return

            fmt = query.get("format", [""])[0].lower()
            text = decode_subtitle_bytes(raw_bytes)
            if fmt == "raw":
                ctype = "text/vtt; charset=utf-8" if target_real.lower().endswith(".vtt") else "text/plain; charset=utf-8"
                self._send_bytes(text.encode("utf-8"), ctype, code=200, cors=True, head_only=head_only)
                return

            if target_real.lower().endswith(".srt"):
                text = srt_to_vtt(text)
            else:
                text = text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
                if not text.lstrip().startswith("WEBVTT"):
                    text = "WEBVTT\n\n" + text.lstrip("\n")

            self._send_bytes(
                text.encode("utf-8"),
                "text/vtt; charset=utf-8",
                code=200,
                cors=True,
                head_only=head_only,
            )
            return

        if parsed.path == "/stream":
            raw_path = query.get("path", [""])[0]
            if not is_allowed_path(raw_path, roots, VIDEO | AUDIO):
                self._send_status(404, "Media not found", cors=True, head_only=head_only)
                return

            target_real = os.path.realpath(raw_path)
            transcode = query.get("transcode", ["0"])[0].lower() in ("1", "true", "yes")
            if transcode:
                self._serve_transcode(target_real, head_only=head_only)
                return

            self._serve_file_stream(target_real, head_only=head_only)
            return

        self._send_status(404, "Not found", head_only=head_only)

    def _serve_file_stream(self, target_real: str, head_only: bool = False) -> None:
        try:
            size = os.path.getsize(target_real)
        except OSError:
            self._send_status(404, "Media unreadable", cors=True, head_only=head_only)
            return

        range_hdr = self.headers.get("Range")
        status_kind, start, end = _parse_single_range(range_hdr, size)

        if status_kind == "invalid":
            self.send_response(416)
            self._add_cors_headers()
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Range", f"bytes */{size}")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        mime = _guess_media_mime(target_real)
        content_length = (end - start + 1) if size > 0 else 0

        self.send_response(206 if status_kind == "ok" else 200)
        self._add_cors_headers()
        self.send_header("Content-Type", mime)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(content_length))
        if status_kind == "ok":
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()

        if head_only or content_length <= 0:
            return

        try:
            with open(target_real, "rb") as fh:
                fh.seek(start)
                left = content_length
                while left > 0:
                    chunk = fh.read(min(_STREAM_CHUNK_SIZE, left))
                    if not chunk:
                        break
                    try:
                        self.wfile.write(chunk)
                    except (BrokenPipeError, ConnectionResetError, OSError):
                        break
                    left -= len(chunk)
        except OSError:
            pass

    def _serve_transcode(self, target_real: str, head_only: bool = False) -> None:
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            self._send_status(501, "ffmpeg not available", cors=True, head_only=head_only)
            return

        self.close_connection = True
        self.send_response(200)
        self._add_cors_headers()
        self.send_header("Content-Type", "video/mp4")
        self.send_header("Accept-Ranges", "none")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()

        if head_only:
            return

        cmd = [
            ffmpeg,
            "-v",
            "error",
            "-i",
            target_real,
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "23",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-ac",
            "2",
            "-movflags",
            "frag_keyframe+empty_moov+default_base_moof",
            "-f",
            "mp4",
            "pipe:1",
        ]
        proc: subprocess.Popen[bytes] | None = None
        try:
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            assert proc.stdout is not None
            while True:
                chunk = proc.stdout.read(_STREAM_CHUNK_SIZE)
                if not chunk:
                    break
                try:
                    self.wfile.write(chunk)
                except (BrokenPipeError, ConnectionResetError, OSError):
                    break
        except OSError:
            pass
        finally:
            if proc is not None:
                if proc.stdout is not None:
                    try:
                        proc.stdout.close()
                    except OSError:
                        pass
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait()


class MediaServer(ThreadingHTTPServer):
    """Multi-threaded HomeStream HTTP server."""

    allow_reuse_address = True
    daemon_threads = True

    def __init__(
        self,
        roots: Iterable[str] | None = None,
        host: str = "0.0.0.0",
        port: int = DEFAULT_HTTP_PORT,
        player_html_path: str | None = None,
        server_name: str | None = None,
    ) -> None:
        self._roots_lock = threading.RLock()
        self.roots: list[str] = [os.path.abspath(r) for r in (roots or []) if isinstance(r, str) and r.strip()]
        self.player_html_path = player_html_path or DEFAULT_PLAYER_HTML_PATH
        self.server_name_label = server_name or socket.gethostname() or "HomeStream-PC"
        self._thread: threading.Thread | None = None
        super().__init__((host, int(port)), MediaRequestHandler)

    def get_roots(self) -> list[str]:
        with self._roots_lock:
            return list(self.roots)

    def set_roots(self, roots: Iterable[str]) -> None:
        with self._roots_lock:
            self.roots = [os.path.abspath(r) for r in roots if isinstance(r, str) and r.strip()]

    def start_background(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self.serve_forever, name="HomeStreamHTTP", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        try:
            self.shutdown()
        except OSError:
            pass
        try:
            self.server_close()
        except OSError:
            pass
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=2.0)

    def __enter__(self) -> "MediaServer":
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        self.stop()


class DiscoveryResponder:
    """UDP LAN discovery responder on port 8766."""

    def __init__(
        self,
        http_port: int = DEFAULT_HTTP_PORT,
        discovery_port: int = DEFAULT_DISCOVERY_PORT,
        host: str = "0.0.0.0",
        server_name: str | None = None,
    ) -> None:
        self.http_port = int(http_port)
        self.requested_port = int(discovery_port)
        self.port = int(discovery_port)
        self.host = host
        self.server_name = server_name or socket.gethostname() or "HomeStream-PC"
        self._sock: socket.socket | None = None
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self.active = False

    def start(self) -> bool:
        if self.active:
            return True
        self._stop_event.clear()
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            sock.settimeout(0.5)
            sock.bind((self.host, self.requested_port))
            self.port = int(sock.getsockname()[1])
        except OSError:
            try:
                sock.close()
            except OSError:
                pass
            self.active = False
            return False

        self._sock = sock
        self.active = True
        self._thread = threading.Thread(target=self._serve_loop, name="HomeStreamUDP", daemon=True)
        self._thread.start()
        return True

    def _build_reply(self) -> bytes:
        payload = {
            "service": "homestream",
            "name": self.server_name,
            "port": self.http_port,
            "version": APP_VERSION,
        }
        return json.dumps(payload, ensure_ascii=False).encode("utf-8")

    def _serve_loop(self) -> None:
        assert self._sock is not None
        while not self._stop_event.is_set():
            try:
                data, addr = self._sock.recvfrom(1024)
            except socket.timeout:
                continue
            except OSError:
                break
            if data.strip() == DISCOVERY_MAGIC or data.strip().startswith(DISCOVERY_MAGIC):
                try:
                    self._sock.sendto(self._build_reply(), addr)
                except OSError:
                    pass

    def stop(self) -> None:
        self._stop_event.set()
        self.active = False
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=2.0)

    def __enter__(self) -> "DiscoveryResponder":
        self.start()
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        self.stop()


def launch_gui(cfg_path: str = DEFAULT_CONFIG_PATH, port: int = DEFAULT_HTTP_PORT) -> int:
    """Launch the VLC-themed Tkinter GUI (imports tkinter lazily)."""
    try:
        import tkinter as tk
        from tkinter import filedialog, font as tkfont, messagebox
        import webbrowser
    except ImportError as exc:
        print(f"ไม่สามารถเปิดโหมดหน้าต่างได้ ({exc}). ใช้ --headless เพื่อรันแบบไม่มีหน้าต่าง", file=sys.stderr)
        return 1

    BG = "#181818"
    SURFACE = "#242424"
    SURFACE_ALT = "#2E2E2E"
    ACCENT = "#FF8800"
    ACCENT_HOVER = "#FFA033"
    ACCENT_DARK = "#E65100"
    TEXT = "#F5F5F5"
    TEXT_MUTED = "#A8A8A8"
    BORDER = "#383838"
    GREEN = "#4CAF50"
    STOP_BG = "#C62828"

    class HomeStreamApp(tk.Tk):
        def __init__(self) -> None:
            super().__init__()
            self.cfg_path = cfg_path
            self.port = int(port)
            self.roots: list[str] = []
            self.server: MediaServer | None = None
            self.discovery: DiscoveryResponder | None = None
            self.update_url: str | None = None
            self._current_url: str = ""
            self._closing = False

            self.title(f"HomeStream PC v{APP_VERSION}")
            self.geometry("660x620")
            self.minsize(560, 520)
            self.configure(bg=BG)
            self.protocol("WM_DELETE_WINDOW", self.on_close)

            font_family = self._pick_font_family()
            self.f_title = (font_family, 18, "bold")
            self.f_heading = (font_family, 12, "bold")
            self.f_body = (font_family, 10)
            self.f_small = (font_family, 9)
            self.f_btn_big = (font_family, 13, "bold")
            self.f_url = (font_family, 13, "bold")

            self._build_ui()
            for folder in load_folders_config(self.cfg_path):
                self._add_folder(folder)
            self.refresh_counts_async()
            self._check_updates_async()

        def _pick_font_family(self) -> str:
            try:
                available = set(tkfont.families(self))
            except tk.TclError:
                available = set()
            for candidate in ("Leelawadee UI", "Noto Sans Thai", "Tahoma", "Sarabun", "Segoe UI", "DejaVu Sans"):
                if candidate in available:
                    return candidate
            return "TkDefaultFont"

        def _build_ui(self) -> None:
            # Header
            self.header = tk.Frame(self, bg=BG)
            self.header.pack(fill="x", padx=18, pady=(16, 8))

            cone = tk.Canvas(self.header, width=42, height=42, bg=BG, highlightthickness=0)
            cone.pack(side="left", padx=(0, 12))
            cone.create_polygon(21, 3, 5, 36, 37, 36, fill=ACCENT, outline=ACCENT_DARK, width=1)
            cone.create_polygon(14, 17, 28, 17, 31, 24, 11, 24, fill="#FFFFFF", outline="")
            cone.create_rectangle(3, 35, 39, 40, fill=ACCENT_DARK, outline="")

            title_box = tk.Frame(self.header, bg=BG)
            title_box.pack(side="left", fill="x", expand=True)
            tk.Label(
                title_box,
                text="HomeStream PC",
                font=self.f_title,
                bg=BG,
                fg=TEXT,
                anchor="w",
            ).pack(anchor="w")
            tk.Label(
                title_box,
                text=f"สตรีมหนัง ซีรีส์ และเพลงในบ้านผ่าน Wi-Fi  •  v{APP_VERSION}",
                font=self.f_small,
                bg=BG,
                fg=TEXT_MUTED,
                anchor="w",
            ).pack(anchor="w")

            # Update Banner (hidden until newer GitHub release is found)
            self.update_banner = tk.Frame(self, bg="#2B2114", highlightbackground=ACCENT, highlightthickness=1)
            self.update_label = tk.Label(
                self.update_banner,
                text="",
                font=self.f_body,
                bg="#2B2114",
                fg=ACCENT_HOVER,
                anchor="w",
            )
            self.update_label.pack(side="left", padx=12, pady=8, fill="x", expand=True)
            self.update_btn = tk.Button(
                self.update_banner,
                text="ดาวน์โหลดอัปเดต",
                font=self.f_small,
                bg=ACCENT,
                fg="#121212",
                activebackground=ACCENT_HOVER,
                activeforeground="#121212",
                relief="flat",
                padx=10,
                pady=4,
                cursor="hand2",
                command=self._open_update_url,
            )
            self.update_btn.pack(side="right", padx=10, pady=6)

            # Folders Section
            folders_card = tk.Frame(self, bg=SURFACE, highlightbackground=BORDER, highlightthickness=1)
            folders_card.pack(fill="both", expand=True, padx=18, pady=(6, 10))

            folders_top = tk.Frame(folders_card, bg=SURFACE)
            folders_top.pack(fill="x", padx=14, pady=(12, 6))
            tk.Label(
                folders_top,
                text="โฟลเดอร์หนัง / เพลง",
                font=self.f_heading,
                bg=SURFACE,
                fg=TEXT,
            ).pack(side="left")
            self.counts_label = tk.Label(
                folders_top,
                text="วิดีโอ 0 ไฟล์  •  เพลง 0 ไฟล์",
                font=self.f_small,
                bg=SURFACE,
                fg=ACCENT_HOVER,
            )
            self.counts_label.pack(side="right")

            list_wrap = tk.Frame(folders_card, bg=SURFACE)
            list_wrap.pack(fill="both", expand=True, padx=14, pady=(0, 8))
            scrollbar = tk.Scrollbar(list_wrap, orient="vertical")
            self.listbox = tk.Listbox(
                list_wrap,
                height=7,
                bg=BG,
                fg=TEXT,
                selectbackground=ACCENT,
                selectforeground="#121212",
                highlightthickness=1,
                highlightbackground=BORDER,
                highlightcolor=ACCENT,
                relief="flat",
                font=self.f_body,
                activestyle="none",
                yscrollcommand=scrollbar.set,
            )
            scrollbar.config(command=self.listbox.yview)
            self.listbox.pack(side="left", fill="both", expand=True)
            scrollbar.pack(side="right", fill="y")

            btn_row = tk.Frame(folders_card, bg=SURFACE)
            btn_row.pack(fill="x", padx=14, pady=(0, 12))
            self._make_sec_button(btn_row, "+ เลือกโฟลเดอร์", self.add_folder).pack(side="left", padx=(0, 8))
            self._make_sec_button(btn_row, "ลบที่เลือก", self.remove_folder).pack(side="left", padx=(0, 8))
            self._make_sec_button(btn_row, "สแกนใหม่", self.refresh_counts_async).pack(side="left")

            # Big Start / Stop Button
            self.toggle_btn = tk.Button(
                self,
                text="▶  เริ่มแชร์ไปมือถือ",
                font=self.f_btn_big,
                bg=ACCENT,
                fg="#121212",
                activebackground=ACCENT_HOVER,
                activeforeground="#121212",
                relief="flat",
                padx=20,
                pady=12,
                cursor="hand2",
                command=self.toggle_server,
            )
            self.toggle_btn.pack(fill="x", padx=18, pady=(0, 10))

            # Connection & Status Card
            status_card = tk.Frame(self, bg=SURFACE, highlightbackground=BORDER, highlightthickness=1)
            status_card.pack(fill="x", padx=18, pady=(0, 16))

            self.status_label = tk.Label(
                status_card,
                text="● ยังไม่ได้เริ่มแชร์ — เลือกโฟลเดอร์แล้วกดปุ่มสีส้มด้านบน",
                font=self.f_body,
                bg=SURFACE,
                fg=TEXT_MUTED,
                anchor="w",
            )
            self.status_label.pack(fill="x", padx=14, pady=(10, 4))

            url_row = tk.Frame(status_card, bg=SURFACE)
            url_row.pack(fill="x", padx=14, pady=(0, 6))
            self.url_label = tk.Label(
                url_row,
                text="http://—",
                font=self.f_url,
                bg=BG,
                fg=ACCENT,
                padx=10,
                pady=6,
                anchor="w",
            )
            self.url_label.pack(side="left", fill="x", expand=True)

            self.copy_btn = self._make_sec_button(url_row, "คัดลอก URL", self.copy_url)
            self.copy_btn.config(state="disabled")
            self.copy_btn.pack(side="left", padx=(8, 0))

            self.open_btn = self._make_sec_button(url_row, "เปิดเว็บ", self.open_browser)
            self.open_btn.config(state="disabled")
            self.open_btn.pack(side="left", padx=(6, 0))

            self.discovery_label = tk.Label(
                status_card,
                text="ค้นหาอัตโนมัติ (UDP 8766): รอเริ่มแชร์",
                font=self.f_small,
                bg=SURFACE,
                fg=TEXT_MUTED,
                anchor="w",
            )
            self.discovery_label.pack(fill="x", padx=14, pady=(0, 2))

            tk.Label(
                status_card,
                text="เคล็ดลับ Windows Firewall: หากมือถือเชื่อมต่อไม่ได้ ให้กด Allow โดยเลือกเฉพาะ Private network",
                font=self.f_small,
                bg=SURFACE,
                fg=TEXT_MUTED,
                anchor="w",
                wraplength=600,
                justify="left",
            ).pack(fill="x", padx=14, pady=(0, 10))

        def _make_sec_button(self, parent: tk.Widget, text: str, cmd: Any) -> tk.Button:
            return tk.Button(
                parent,
                text=text,
                font=self.f_body,
                bg=SURFACE_ALT,
                fg=TEXT,
                activebackground=BORDER,
                activeforeground=TEXT,
                disabledforeground=TEXT_MUTED,
                relief="flat",
                padx=12,
                pady=6,
                cursor="hand2",
                command=cmd,
            )

        def _add_folder(self, path: str) -> bool:
            abs_path = os.path.abspath(path)
            norm = os.path.normcase(abs_path)
            if any(os.path.normcase(r) == norm for r in self.roots):
                return False
            self.roots.append(abs_path)
            self.listbox.insert("end", abs_path)
            if self.server is not None:
                self.server.set_roots(self.roots)
            return True

        def add_folder(self) -> None:
            chosen = filedialog.askdirectory(title="เลือกโฟลเดอร์หนัง / เพลง")
            if chosen and self._add_folder(chosen):
                self._save_config()
                self.refresh_counts_async()

        def remove_folder(self) -> None:
            sel = self.listbox.curselection()
            if not sel:
                return
            idx = sel[0]
            self.roots.pop(idx)
            self.listbox.delete(idx)
            if self.server is not None:
                self.server.set_roots(self.roots)
            self._save_config()
            self.refresh_counts_async()

        def _save_config(self) -> None:
            try:
                save_folders_config(self.cfg_path, self.roots)
            except OSError as exc:
                messagebox.showerror("HomeStream", f"บันทึกการตั้งค่าโฟลเดอร์ไม่สำเร็จ:\n{exc}")

        def refresh_counts_async(self) -> None:
            snapshot = list(self.roots)

            def worker() -> None:
                items = scan_media(snapshot)
                v_cnt = sum(1 for it in items if it["kind"] == "video")
                a_cnt = sum(1 for it in items if it["kind"] == "audio")
                if not self._closing:
                    try:
                        self.after(0, lambda: self._set_counts(v_cnt, a_cnt))
                    except (tk.TclError, RuntimeError):
                        pass

            threading.Thread(target=worker, daemon=True).start()

        def _set_counts(self, video_count: int, audio_count: int) -> None:
            if not self._closing:
                self.counts_label.config(text=f"วิดีโอ {video_count} ไฟล์  •  เพลง {audio_count} ไฟล์")

        def _check_updates_async(self) -> None:
            def worker() -> None:
                info = check_github_update(APP_VERSION, GITHUB_REPO)
                if info and not self._closing:
                    try:
                        self.after(0, lambda: self._show_update_banner(info))
                    except (tk.TclError, RuntimeError):
                        pass

            threading.Thread(target=worker, daemon=True).start()

        def _show_update_banner(self, info: dict[str, Any]) -> None:
            if self._closing:
                return
            self.update_url = info.get("url")
            tag = info.get("tag", "")
            self.update_label.config(text=f"พบเวอร์ชันใหม่ {tag} บน GitHub Releases")
            self.update_banner.pack(fill="x", padx=18, pady=(0, 8), after=self.header)

        def _open_update_url(self) -> None:
            if self.update_url:
                webbrowser.open(self.update_url)

        def toggle_server(self) -> None:
            if self.server is not None:
                self._stop_server()
                return

            if not self.roots:
                messagebox.showwarning("HomeStream", "กรุณาเลือกโฟลเดอร์หนังหรือเพลงอย่างน้อย 1 โฟลเดอร์ก่อนครับ")
                return

            try:
                srv = MediaServer(roots=self.roots, host="0.0.0.0", port=self.port)
                srv.start_background()
            except OSError as exc:
                messagebox.showerror("HomeStream", f"เปิดพอร์ต {self.port} ไม่ได้:\n{exc}")
                return

            self.server = srv
            self.discovery = DiscoveryResponder(http_port=srv.server_port, discovery_port=DEFAULT_DISCOVERY_PORT)
            udp_ok = self.discovery.start()

            ips = get_local_ips()
            primary_ip = ips[0] if ips else "127.0.0.1"
            self._current_url = f"http://{primary_ip}:{srv.server_port}"

            self.toggle_btn.config(
                text="⏹  หยุดแชร์",
                bg=STOP_BG,
                fg=TEXT,
                activebackground="#E53935",
                activeforeground=TEXT,
            )
            self.status_label.config(
                text="● กำลังแชร์อยู่ — เปิดแอป HomeStream บนมือถือแล้วเชื่อมต่ออัตโนมัติหรือใส่ URL ด้านล่าง",
                fg=GREEN,
            )
            self.url_label.config(text=self._current_url)
            self.copy_btn.config(state="normal")
            self.open_btn.config(state="normal")
            if udp_ok:
                self.discovery_label.config(
                    text=f"ค้นหาอัตโนมัติ (UDP {self.discovery.port}): พร้อมใช้งานสำหรับแอปมือถือ",
                    fg=TEXT_MUTED,
                )
            else:
                self.discovery_label.config(
                    text=f"ค้นหาอัตโนมัติ (UDP {DEFAULT_DISCOVERY_PORT}): พอร์ตถูกใช้งานอยู่ (กรอก IP ด้วยตนเองได้)",
                    fg=ACCENT_HOVER,
                )

        def _stop_server(self) -> None:
            if self.discovery is not None:
                self.discovery.stop()
                self.discovery = None
            if self.server is not None:
                self.server.stop()
                self.server = None

            self._current_url = ""
            self.toggle_btn.config(
                text="▶  เริ่มแชร์ไปมือถือ",
                bg=ACCENT,
                fg="#121212",
                activebackground=ACCENT_HOVER,
                activeforeground="#121212",
            )
            self.status_label.config(text="● หยุดแชร์แล้ว", fg=TEXT_MUTED)
            self.url_label.config(text="http://—")
            self.copy_btn.config(text="คัดลอก URL", state="disabled")
            self.open_btn.config(state="disabled")
            self.discovery_label.config(text="ค้นหาอัตโนมัติ (UDP 8766): ปิดอยู่", fg=TEXT_MUTED)

        def copy_url(self) -> None:
            if not self._current_url:
                return
            self.clipboard_clear()
            self.clipboard_append(self._current_url)
            self.copy_btn.config(text="คัดลอกแล้ว!")
            self.after(1500, lambda: self.copy_btn.config(text="คัดลอก URL") if not self._closing else None)

        def open_browser(self) -> None:
            if self.server is not None:
                webbrowser.open(f"http://127.0.0.1:{self.server.server_port}")

        def on_close(self) -> None:
            self._closing = True
            self._stop_server()
            self.destroy()

    app = HomeStreamApp()
    app.mainloop()
    return 0


def run_headless(
    folders: list[str],
    host: str = "0.0.0.0",
    port: int = DEFAULT_HTTP_PORT,
    enable_discovery: bool = True,
) -> int:
    """Run HomeStream server in headless CLI mode until interrupted."""
    if not folders:
        print("Error: --headless requires at least one --folder (or saved folders.json).", file=sys.stderr)
        return 2

    server = MediaServer(roots=folders, host=host, port=port)
    discovery = DiscoveryResponder(http_port=server.server_port, discovery_port=DEFAULT_DISCOVERY_PORT)
    udp_ok = discovery.start() if enable_discovery else False

    ips = get_local_ips()
    print(f"HomeStream PC v{APP_VERSION} (headless)")
    print(f"Sharing {len(folders)} folder(s):")
    for f in server.get_roots():
        print(f"  - {f}")
    for ip in ips:
        print(f"HTTP URL: http://{ip}:{server.server_port}")
    if enable_discovery:
        print(f"UDP Discovery ({discovery.port}): {'active' if udp_ok else 'port busy (skipped)'}")

    stop_requested = threading.Event()

    def _sig_handler(signum: int, frame: Any) -> None:
        stop_requested.set()

    prev_sigint = signal.signal(signal.SIGINT, _sig_handler)
    prev_sigterm = signal.signal(signal.SIGTERM, _sig_handler)

    try:
        server.start_background()
        while not stop_requested.is_set():
            stop_requested.wait(0.5)
    finally:
        signal.signal(signal.SIGINT, prev_sigint)
        signal.signal(signal.SIGTERM, prev_sigterm)
        discovery.stop()
        server.stop()

    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="HomeStream PC home media streaming server")
    parser.add_argument("--headless", action="store_true", help="Run without Tkinter GUI")
    parser.add_argument("--folder", action="append", default=[], help="Folder to share (repeatable)")
    parser.add_argument("--host", default="0.0.0.0", help="Bind host (default: 0.0.0.0)")
    parser.add_argument("--port", type=int, default=DEFAULT_HTTP_PORT, help=f"HTTP port (default: {DEFAULT_HTTP_PORT})")
    parser.add_argument("--config", default=DEFAULT_CONFIG_PATH, help="Path to folders.json")
    parser.add_argument("--no-discovery", action="store_true", help="Disable UDP discovery responder")

    args = parser.parse_args(argv)
    if args.headless:
        folders = args.folder or load_folders_config(args.config)
        return run_headless(
            folders=folders,
            host=args.host,
            port=args.port,
            enable_discovery=not args.no_discovery,
        )

    return launch_gui(cfg_path=args.config, port=args.port)


if __name__ == "__main__":
    raise SystemExit(main())
