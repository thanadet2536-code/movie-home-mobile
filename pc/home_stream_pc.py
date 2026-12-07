#!/usr/bin/env python3
"""HomeStream PC - LAN media server, UDP discovery, and VLC-themed Tkinter GUI.

Zero third-party dependencies (Python 3 stdlib only).
Can be imported cleanly in headless/CI environments without tkinter or DISPLAY.
"""

from __future__ import annotations

import argparse
import ctypes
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

APP_VERSION = "0.3.0"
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
_MAX_POST_BYTES = 65536
_WINDOWS_HIDDEN_DIRS = frozenset(
    {
        "$recycle.bin",
        "system volume information",
        "recovery",
        "config.msi",
        "$windows.~bt",
        "$windows.~ws",
        "msocache",
        "perflogs",
    }
)


def normalize_dir_path(path: str) -> str:
    """Normalize a directory path, preserving Windows drive roots like 'E:\\'."""
    cleaned = path.strip()
    if os.name == "nt" and re.match(r"^[A-Za-z]:$", cleaned):
        cleaned = f"{cleaned}\\"
    return os.path.abspath(cleaned)


def _has_parent_traversal(path: str) -> bool:
    return ".." in re.split(r"[\\/]+", path)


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


def _is_under_any_root(target_real: str, roots: Iterable[str]) -> bool:
    for root in roots:
        if not root or not isinstance(root, str) or "\x00" in root:
            continue
        try:
            root_real = os.path.normcase(os.path.realpath(normalize_dir_path(root)))
            if not os.path.isdir(root_real):
                continue
            if os.path.commonpath([root_real, target_real]) == root_real:
                return True
        except (OSError, ValueError, TypeError):
            continue
    return False


def is_allowed_browse_media_path(
    path: str,
    allowed_exts: set[str] | frozenset[str],
    browse_roots: Iterable[str] | None = None,
) -> bool:
    """Validate that path is an existing media/subtitle file without traversal and within optional browse_roots."""
    if not path or not isinstance(path, str) or "\x00" in path or _has_parent_traversal(path):
        return False
    try:
        target_real = os.path.normcase(os.path.realpath(path))
    except (OSError, ValueError, TypeError):
        return False

    if not os.path.isfile(target_real):
        return False

    raw_ext = os.path.splitext(path)[1].lower()
    real_ext = os.path.splitext(target_real)[1].lower()
    if raw_ext not in allowed_exts or real_ext not in allowed_exts:
        return False

    if browse_roots is not None:
        return _is_under_any_root(target_real, browse_roots)
    return True


def is_allowed_browse_dir(
    path: str,
    configured_roots: Iterable[str],
    allow_pc_browse: bool,
    browse_roots: Iterable[str] | None = None,
) -> bool:
    """Validate that a directory path is safe to browse under current server policy."""
    if not path or not isinstance(path, str) or "\x00" in path or _has_parent_traversal(path):
        return False
    try:
        norm = normalize_dir_path(path)
        target_real = os.path.normcase(os.path.realpath(norm))
    except (OSError, ValueError, TypeError):
        return False

    if not os.path.isdir(target_real):
        return False

    if browse_roots is not None and not _is_under_any_root(target_real, browse_roots):
        return False

    if allow_pc_browse:
        return True

    return _is_under_any_root(target_real, configured_roots)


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


def scan_media(roots: Iterable[str], excluded: Iterable[str] | None = None) -> list[dict[str, Any]]:
    """Recursively scan roots for supported video/audio files and matching subtitles."""
    media_exts = VIDEO | AUDIO
    items: list[dict[str, Any]] = []
    seen_real_paths: set[str] = set()
    excluded_real: set[str] = set()
    for ex in excluded or ():
        if isinstance(ex, str) and ex.strip():
            try:
                excluded_real.add(os.path.normcase(os.path.realpath(normalize_dir_path(ex))))
            except (OSError, ValueError, TypeError):
                continue

    for root in roots:
        if not root or not isinstance(root, str):
            continue
        root_abs = normalize_dir_path(root)
        root_real = os.path.normcase(os.path.realpath(root_abs))
        if not os.path.isdir(root_real) or root_real in excluded_real:
            continue

        for dp, dirnames, filenames in os.walk(root_abs, followlinks=False):
            dp_real = os.path.normcase(os.path.realpath(dp))
            if dp_real in excluded_real:
                dirnames[:] = []
                continue

            filtered_dirs: list[str] = []
            for d in sorted(dirnames, key=natural_sort_key):
                sub_real = os.path.normcase(os.path.realpath(os.path.join(dp, d)))
                if sub_real not in excluded_real:
                    filtered_dirs.append(d)
            dirnames[:] = filtered_dirs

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


def scan_library(folder_entries: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Scan enabled folder entries while honoring each entry's excluded subfolder list."""
    items: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for entry in folder_entries:
        if not isinstance(entry, dict) or not entry.get("enabled", True):
            continue
        root_path = entry.get("path")
        if not isinstance(root_path, str) or not root_path.strip():
            continue
        excluded = entry.get("excluded") if isinstance(entry.get("excluded"), list) else []
        for item in scan_media([root_path], excluded=excluded):
            if item["id"] in seen_ids:
                continue
            seen_ids.add(item["id"])
            items.append(item)

    items.sort(key=lambda item: (natural_sort_key(item["name"]), item["path"].casefold()))
    return items


def list_pc_drives(browse_roots: Iterable[str] | None = None) -> list[dict[str, str]]:
    """List browsable drives (or explicit browse_roots when scoped for tests)."""
    if browse_roots is not None:
        result: list[dict[str, str]] = []
        for r in browse_roots:
            if not isinstance(r, str) or not r.strip():
                continue
            norm = normalize_dir_path(r)
            if os.path.isdir(norm):
                name = os.path.basename(norm.rstrip("\\/")) or norm
                result.append({"name": name, "path": norm, "label": norm})
        return result

    if os.name == "nt":
        drives: list[dict[str, str]] = []
        try:
            kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
            mask = kernel32.GetLogicalDrives()
        except Exception:
            mask = 0

        for idx in range(26):
            if not (mask & (1 << idx)):
                continue
            letter = chr(ord("A") + idx)
            drive_path = f"{letter}:\\"
            try:
                dtype = int(kernel32.GetDriveTypeW(drive_path))
            except Exception:
                dtype = 0
            # Include REMOVABLE(2), FIXED(3), REMOTE(4), RAMDISK(6); skip CDROM(5) to avoid empty-tray dialogs
            if dtype not in (2, 3, 4, 6):
                continue
            try:
                if not os.path.isdir(drive_path):
                    continue
            except OSError:
                continue

            vol_name = ""
            try:
                vol_buf = ctypes.create_unicode_buffer(261)
                ok = kernel32.GetVolumeInformationW(
                    drive_path,
                    vol_buf,
                    len(vol_buf),
                    None,
                    None,
                    None,
                    None,
                    0,
                )
                if ok:
                    vol_name = vol_buf.value.strip()
            except Exception:
                vol_name = ""

            label = f"ไดรฟ์ {letter}: ({vol_name})" if vol_name else f"ไดรฟ์ {letter}:"
            drives.append({"name": f"{letter}:", "path": drive_path, "label": label})

        if drives:
            return drives

    return [{"name": "/", "path": "/", "label": "Root (/)"}]


def _build_folder_status_payload(folder_entries: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    payload: list[dict[str, Any]] = []
    for entry in folder_entries:
        if not isinstance(entry, dict):
            continue
        raw_path = entry.get("path")
        if not isinstance(raw_path, str) or not raw_path.strip():
            continue
        norm = normalize_dir_path(raw_path)
        excl_list = [
            normalize_dir_path(e)
            for e in (entry.get("excluded") or [])
            if isinstance(e, str) and e.strip()
        ]
        name = os.path.basename(norm.rstrip("\\/")) or norm
        try:
            exists = os.path.isdir(norm)
        except OSError:
            exists = False
        payload.append(
            {
                "path": norm,
                "name": name,
                "enabled": bool(entry.get("enabled", True)),
                "exists": exists,
                "excluded": excl_list,
                "excludedCount": len(excl_list),
            }
        )
    return payload


def _inspect_dir_against_library(
    dir_abs: str,
    folder_entries: list[dict[str, Any]],
) -> tuple[bool, bool, bool, str | None]:
    """Return (is_shared, is_enabled, is_excluded, shared_root_path) for dir_abs."""
    try:
        dir_real = os.path.normcase(os.path.realpath(dir_abs))
    except (OSError, ValueError, TypeError):
        return (False, False, False, None)

    exact_entry: dict[str, Any] | None = None
    ancestors: list[tuple[int, dict[str, Any]]] = []
    for entry in folder_entries:
        root_raw = entry.get("path")
        if not isinstance(root_raw, str) or not root_raw.strip():
            continue
        try:
            root_abs = normalize_dir_path(root_raw)
            root_real = os.path.normcase(os.path.realpath(root_abs))
            if root_real == dir_real:
                exact_entry = entry
            elif os.path.commonpath([root_real, dir_real]) == root_real:
                ancestors.append((len(root_real), entry))
        except (OSError, ValueError, TypeError):
            continue

    is_shared = exact_entry is not None
    is_enabled = bool(exact_entry.get("enabled", True)) if exact_entry is not None else False

    shared_root: str | None = None
    is_excluded = False
    if ancestors:
        ancestors.sort(key=lambda pair: pair[0], reverse=True)
        deepest_root = ancestors[0][1]
        shared_root = normalize_dir_path(deepest_root["path"])
        for _, anc_entry in ancestors:
            for ex in anc_entry.get("excluded") or []:
                if not isinstance(ex, str) or not ex.strip():
                    continue
                try:
                    ex_real = os.path.normcase(os.path.realpath(normalize_dir_path(ex)))
                    if os.path.commonpath([ex_real, dir_real]) == ex_real:
                        is_excluded = True
                        break
                except (OSError, ValueError, TypeError):
                    continue
            if is_excluded:
                break

    return (is_shared, is_enabled, is_excluded, shared_root)


def browse_directory(
    dir_path: str,
    folder_entries: list[dict[str, Any]],
    allow_pc_browse: bool,
    browse_roots: Iterable[str] | None = None,
) -> dict[str, Any]:
    """List immediate subdirectories and media files in dir_path (non-recursive)."""
    dir_abs = normalize_dir_path(dir_path)
    dir_real = os.path.normcase(os.path.realpath(dir_abs))

    is_shared, is_enabled, is_excluded, shared_root = _inspect_dir_against_library(dir_abs, folder_entries)

    parent: str | None
    raw_parent = os.path.dirname(dir_abs)
    try:
        parent_real = os.path.normcase(os.path.realpath(raw_parent))
    except (OSError, ValueError, TypeError):
        parent_real = dir_real

    at_fs_root = parent_real == dir_real
    at_browse_boundary = False
    if browse_roots is not None:
        for br in browse_roots:
            try:
                if os.path.normcase(os.path.realpath(normalize_dir_path(br))) == dir_real:
                    at_browse_boundary = True
                    break
            except (OSError, ValueError, TypeError):
                continue

    at_configured_boundary = False
    if not allow_pc_browse and shared_root is None:
        at_configured_boundary = True

    if at_fs_root or at_browse_boundary or at_configured_boundary:
        parent = None
    else:
        parent = normalize_dir_path(raw_parent)

    dirs: list[dict[str, Any]] = []
    media_files: list[tuple[str, str, str]] = []
    dir_subs: list[tuple[str, str, str]] = []
    media_stems_folded: set[str] = set()
    media_exts = VIDEO | AUDIO

    with os.scandir(dir_abs) as scanner:
        for entry in scanner:
            name = entry.name
            try:
                if entry.is_dir(follow_symlinks=False):
                    if name.lower() in _WINDOWS_HIDDEN_DIRS:
                        continue
                    sub_abs = normalize_dir_path(entry.path)
                    sub_shared, sub_enabled, sub_excluded, _ = _inspect_dir_against_library(sub_abs, folder_entries)
                    dirs.append(
                        {
                            "name": name,
                            "path": sub_abs,
                            "isShared": sub_shared,
                            "isEnabled": sub_enabled,
                            "isExcluded": sub_excluded,
                        }
                    )
                elif entry.is_file(follow_symlinks=False):
                    ext = os.path.splitext(name)[1].lower()
                    full_path = os.path.abspath(entry.path)
                    if ext in media_exts:
                        media_files.append((name, full_path, ext))
                        media_stems_folded.add(os.path.splitext(name)[0].casefold())
                    elif ext in SUB_EXTS:
                        dir_subs.append((name, full_path, ext))
            except OSError:
                continue

    dirs.sort(key=lambda d: (natural_sort_key(d["name"]), d["path"].casefold()))

    items: list[dict[str, Any]] = []
    folder_display = os.path.basename(dir_abs.rstrip("\\/")) or dir_abs
    item_root = shared_root or dir_abs

    for fn, full_path, ext in media_files:
        try:
            norm_real = os.path.normcase(os.path.realpath(full_path))
            stat_res = os.stat(norm_real)
        except OSError:
            continue
        stem = os.path.splitext(fn)[0]
        other_stems = media_stems_folded - {stem.casefold()}
        subs = _match_subtitles(fn, dir_subs, other_stems)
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
                "folder": folder_display,
                "root": item_root,
                "subs": subs,
            }
        )

    items.sort(key=lambda item: (natural_sort_key(item["name"]), item["path"].casefold()))

    return {
        "mode": "dir",
        "allow_pc_browse": allow_pc_browse,
        "path": dir_abs,
        "parent": parent,
        "isShared": is_shared,
        "isEnabled": is_enabled,
        "isExcluded": is_excluded,
        "sharedRoot": shared_root,
        "folders": _build_folder_status_payload(folder_entries),
        "drives": [],
        "dirs": dirs,
        "items": items,
    }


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


def _normalize_folder_entries(raw_entries: Iterable[Any]) -> list[dict[str, Any]]:
    """Normalize folder config entries while deduplicating by case-normalized path."""
    result: list[dict[str, Any]] = []
    seen_roots: set[str] = set()
    for raw in raw_entries:
        if isinstance(raw, str):
            raw_path = raw
            enabled = True
            raw_excluded: list[Any] = []
        elif isinstance(raw, dict):
            raw_path = raw.get("path")
            enabled = bool(raw.get("enabled", True))
            raw_excluded = raw.get("excluded") if isinstance(raw.get("excluded"), list) else []
        else:
            continue

        if not isinstance(raw_path, str) or not raw_path.strip():
            continue
        norm_path = normalize_dir_path(raw_path)
        key = os.path.normcase(norm_path)
        if key in seen_roots:
            continue
        seen_roots.add(key)

        excluded: list[str] = []
        seen_excl: set[str] = set()
        for ex in raw_excluded:
            if not isinstance(ex, str) or not ex.strip():
                continue
            ex_abs = normalize_dir_path(ex)
            ex_key = os.path.normcase(ex_abs)
            if ex_key not in seen_excl:
                seen_excl.add(ex_key)
                excluded.append(ex_abs)

        result.append(
            {
                "path": norm_path,
                "enabled": enabled,
                "excluded": excluded,
            }
        )
    return result


def load_library_config(cfg_path: str = DEFAULT_CONFIG_PATH) -> dict[str, Any]:
    """Load folders.json (supporting both legacy list[str] and v2 dict schema)."""
    default_cfg: dict[str, Any] = {
        "version": 2,
        "allow_pc_browse": True,
        "folders": [],
    }
    if not os.path.isfile(cfg_path):
        return default_cfg
    try:
        with open(cfg_path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return default_cfg

    if isinstance(data, list):
        return {
            "version": 2,
            "allow_pc_browse": True,
            "folders": _normalize_folder_entries(data),
        }

    if isinstance(data, dict):
        raw_folders = data.get("folders")
        folders = _normalize_folder_entries(raw_folders) if isinstance(raw_folders, list) else []
        return {
            "version": 2,
            "allow_pc_browse": bool(data.get("allow_pc_browse", True)),
            "folders": folders,
        }

    return default_cfg


def save_library_config(cfg_path: str, config: dict[str, Any]) -> None:
    """Atomically persist v2 library config using tempfile + os.replace."""
    abs_cfg = os.path.abspath(cfg_path)
    parent = os.path.dirname(abs_cfg) or "."
    os.makedirs(parent, exist_ok=True)
    raw_folders = config.get("folders") if isinstance(config.get("folders"), list) else []
    payload = {
        "version": 2,
        "allow_pc_browse": bool(config.get("allow_pc_browse", True)),
        "folders": _normalize_folder_entries(raw_folders),
    }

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


def load_folders_config(cfg_path: str = DEFAULT_CONFIG_PATH) -> list[str]:
    """Load saved enabled shared folder list safely."""
    cfg = load_library_config(cfg_path)
    return [entry["path"] for entry in cfg["folders"] if entry.get("enabled", True)]


def save_folders_config(cfg_path: str, folders: Iterable[str]) -> None:
    """Atomically persist shared folder list using tempfile + os.replace."""
    existing = load_library_config(cfg_path) if os.path.isfile(cfg_path) else {"allow_pc_browse": True}
    entries = [
        {"path": normalize_dir_path(f), "enabled": True, "excluded": []}
        for f in folders
        if isinstance(f, str) and f.strip()
    ]
    save_library_config(
        cfg_path,
        {
            "version": 2,
            "allow_pc_browse": bool(existing.get("allow_pc_browse", True)),
            "folders": entries,
        },
    )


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
        self.send_header("Access-Control-Allow-Methods", "GET, HEAD, POST, OPTIONS")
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

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        if not parsed.path.startswith("/api/folders/"):
            self._send_status(404, "Not found", cors=True)
            return

        body = self._read_json_body()
        if body is None:
            self._send_status(400, "Invalid JSON body", cors=True)
            return

        srv: MediaServer = self.server  # type: ignore[assignment]

        if parsed.path == "/api/folders/add":
            if not srv.get_allow_pc_browse():
                self._send_status(403, "PC browsing is disabled", cors=True)
                return
            raw_path = body.get("path")
            if not isinstance(raw_path, str) or not is_allowed_browse_dir(
                raw_path,
                srv.get_all_configured_roots(),
                allow_pc_browse=True,
                browse_roots=srv.browse_roots,
            ):
                self._send_status(400, "Invalid or inaccessible folder path", cors=True)
                return
            enabled = bool(body.get("enabled", True))
            srv.add_folder_entry(raw_path, enabled=enabled)
            self._send_json(srv.build_folders_payload(), code=200)
            return

        if parsed.path == "/api/folders/remove":
            raw_path = body.get("path")
            if not isinstance(raw_path, str) or not raw_path.strip():
                self._send_status(400, "Missing folder path", cors=True)
                return
            if not srv.remove_folder_entry(raw_path):
                self._send_status(404, "Folder not found", cors=True)
                return
            self._send_json(srv.build_folders_payload(), code=200)
            return

        if parsed.path == "/api/folders/toggle":
            raw_path = body.get("path")
            if not isinstance(raw_path, str) or not raw_path.strip():
                self._send_status(400, "Missing folder path", cors=True)
                return
            enabled_val = body.get("enabled")
            enabled_arg: bool | None = bool(enabled_val) if isinstance(enabled_val, bool) else None
            if not srv.toggle_folder_entry(raw_path, enabled=enabled_arg):
                self._send_status(404, "Folder not found", cors=True)
                return
            self._send_json(srv.build_folders_payload(), code=200)
            return

        if parsed.path == "/api/folders/exclude":
            raw_root = body.get("root")
            raw_sub = body.get("path")
            excluded = bool(body.get("excluded", True))
            if not isinstance(raw_root, str) or not isinstance(raw_sub, str) or not raw_root.strip() or not raw_sub.strip():
                self._send_status(400, "Missing root or path", cors=True)
                return
            if _has_parent_traversal(raw_sub) or "\x00" in raw_sub:
                self._send_status(400, "Invalid path", cors=True)
                return
            if not srv.set_subfolder_excluded(raw_root, raw_sub, excluded=excluded):
                self._send_status(400, "Subfolder must be inside the specified root folder", cors=True)
                return
            self._send_json(srv.build_folders_payload(), code=200)
            return

        self._send_status(404, "Not found", cors=True)

    def _read_json_body(self) -> dict[str, Any] | None:
        raw_len = self.headers.get("Content-Length", "0").strip()
        try:
            length = int(raw_len)
        except ValueError:
            return None
        if length <= 0 or length > _MAX_POST_BYTES:
            return None
        try:
            raw = self.rfile.read(length)
            parsed = json.loads(raw.decode("utf-8"))
        except (OSError, UnicodeDecodeError, ValueError):
            return None
        return parsed if isinstance(parsed, dict) else None

    def _handle_request(self, head_only: bool = False) -> None:
        parsed = urlparse(self.path)
        query = parse_qs(parsed.query, keep_blank_values=True)
        srv: MediaServer = self.server  # type: ignore[assignment]
        roots = srv.get_roots()
        configured_roots = srv.get_all_configured_roots()
        folder_entries = srv.get_folder_entries()
        allow_pc_browse = srv.get_allow_pc_browse()

        if parsed.path == "/":
            self._send_bytes(
                self._load_player_html(),
                "text/html; charset=utf-8",
                code=200,
                head_only=head_only,
            )
            return

        if parsed.path == "/api/info":
            items = scan_library(folder_entries)
            video_count = sum(1 for item in items if item["kind"] == "video")
            audio_count = sum(1 for item in items if item["kind"] == "audio")
            info = {
                "name": srv.server_name_label,
                "version": APP_VERSION,
                "port": int(srv.server_port),
                "folders": len(roots),
                "total_folders": len(folder_entries),
                "allow_pc_browse": allow_pc_browse,
                "counts": {"video": video_count, "audio": audio_count},
                "ffmpeg": bool(shutil.which("ffmpeg")),
            }
            self._send_json(info, code=200, head_only=head_only)
            return

        if parsed.path == "/api/list":
            items = scan_library(folder_entries)
            self._send_json(items, code=200, head_only=head_only)
            return

        if parsed.path == "/api/folders":
            self._send_json(srv.build_folders_payload(), code=200, head_only=head_only)
            return

        if parsed.path == "/api/browse":
            raw_path = query.get("path", [""])[0]
            if not raw_path or not raw_path.strip():
                home_payload = {
                    "mode": "home",
                    "allow_pc_browse": allow_pc_browse,
                    "path": "",
                    "parent": None,
                    "isShared": False,
                    "isEnabled": False,
                    "isExcluded": False,
                    "sharedRoot": None,
                    "folders": _build_folder_status_payload(folder_entries),
                    "drives": list_pc_drives(srv.browse_roots) if allow_pc_browse else [],
                    "dirs": [],
                    "items": [],
                }
                self._send_json(home_payload, code=200, head_only=head_only)
                return

            if not is_allowed_browse_dir(
                raw_path,
                configured_roots=configured_roots,
                allow_pc_browse=allow_pc_browse,
                browse_roots=srv.browse_roots,
            ):
                if _has_parent_traversal(raw_path) or "\x00" in raw_path:
                    code = 404
                else:
                    code = 403 if not allow_pc_browse and os.path.isdir(normalize_dir_path(raw_path)) else 404
                self._send_status(code, "Directory not accessible", cors=True, head_only=head_only)
                return

            try:
                dir_payload = browse_directory(
                    raw_path,
                    folder_entries=folder_entries,
                    allow_pc_browse=allow_pc_browse,
                    browse_roots=srv.browse_roots,
                )
            except OSError as exc:
                self._send_status(403, f"Cannot read directory: {exc}", cors=True, head_only=head_only)
                return
            self._send_json(dir_payload, code=200, head_only=head_only)
            return

        if parsed.path == "/subtitle":
            raw_path = query.get("path", [""])[0]
            allowed_sub = (
                is_allowed_browse_media_path(raw_path, SUB_EXTS, browse_roots=srv.browse_roots)
                if allow_pc_browse
                else is_allowed_path(raw_path, roots, SUB_EXTS)
            )
            if not allowed_sub:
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
            allowed_media = (
                is_allowed_browse_media_path(raw_path, VIDEO | AUDIO, browse_roots=srv.browse_roots)
                if allow_pc_browse
                else is_allowed_path(raw_path, roots, VIDEO | AUDIO)
            )
            if not allowed_media:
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
        folder_entries: Iterable[dict[str, Any]] | None = None,
        allow_pc_browse: bool = False,
        config_path: str | None = None,
        browse_roots: Iterable[str] | None = None,
        on_config_changed: Any = None,
    ) -> None:
        self._roots_lock = threading.RLock()
        if folder_entries is not None:
            self._folder_entries = _normalize_folder_entries(folder_entries)
        else:
            self._folder_entries = _normalize_folder_entries(roots or [])
        self.roots: list[str] = [e["path"] for e in self._folder_entries if e.get("enabled", True)]
        self.allow_pc_browse = bool(allow_pc_browse)
        self.config_path = config_path
        self.browse_roots = (
            [normalize_dir_path(r) for r in browse_roots if isinstance(r, str) and r.strip()]
            if browse_roots is not None
            else None
        )
        self.on_config_changed = on_config_changed
        self.player_html_path = player_html_path or DEFAULT_PLAYER_HTML_PATH
        self.server_name_label = server_name or socket.gethostname() or "HomeStream-PC"
        self._thread: threading.Thread | None = None
        super().__init__((host, int(port)), MediaRequestHandler)

    def _sync_roots_unlocked(self) -> None:
        self.roots = [e["path"] for e in self._folder_entries if e.get("enabled", True)]

    def _persist_and_notify(self) -> None:
        if self.config_path:
            with self._roots_lock:
                cfg = {
                    "version": 2,
                    "allow_pc_browse": self.allow_pc_browse,
                    "folders": [
                        {"path": e["path"], "enabled": bool(e.get("enabled", True)), "excluded": list(e.get("excluded") or [])}
                        for e in self._folder_entries
                    ],
                }
            save_library_config(self.config_path, cfg)
        if callable(self.on_config_changed):
            try:
                self.on_config_changed()
            except Exception:
                pass

    def get_roots(self) -> list[str]:
        with self._roots_lock:
            return [e["path"] for e in self._folder_entries if e.get("enabled", True)]

    def get_all_configured_roots(self) -> list[str]:
        with self._roots_lock:
            return [e["path"] for e in self._folder_entries]

    def set_roots(self, roots: Iterable[str]) -> None:
        with self._roots_lock:
            self._folder_entries = _normalize_folder_entries(roots)
            self._sync_roots_unlocked()

    def get_folder_entries(self) -> list[dict[str, Any]]:
        with self._roots_lock:
            return [
                {"path": e["path"], "enabled": bool(e.get("enabled", True)), "excluded": list(e.get("excluded") or [])}
                for e in self._folder_entries
            ]

    def set_folder_entries(self, entries: Iterable[dict[str, Any]]) -> None:
        with self._roots_lock:
            self._folder_entries = _normalize_folder_entries(entries)
            self._sync_roots_unlocked()

    def get_allow_pc_browse(self) -> bool:
        with self._roots_lock:
            return self.allow_pc_browse

    def set_allow_pc_browse(self, enabled: bool) -> None:
        with self._roots_lock:
            self.allow_pc_browse = bool(enabled)

    def add_folder_entry(self, path: str, enabled: bool = True) -> bool:
        norm = normalize_dir_path(path)
        key = os.path.normcase(norm)
        changed = False
        with self._roots_lock:
            existing = next((e for e in self._folder_entries if os.path.normcase(e["path"]) == key), None)
            if existing is None:
                self._folder_entries.append({"path": norm, "enabled": bool(enabled), "excluded": []})
                self._sync_roots_unlocked()
                changed = True
            elif existing.get("enabled", True) != bool(enabled):
                existing["enabled"] = bool(enabled)
                self._sync_roots_unlocked()
                changed = True
        if changed:
            self._persist_and_notify()
        return True

    def remove_folder_entry(self, path: str) -> bool:
        key = os.path.normcase(normalize_dir_path(path))
        with self._roots_lock:
            before = len(self._folder_entries)
            self._folder_entries = [e for e in self._folder_entries if os.path.normcase(e["path"]) != key]
            removed = len(self._folder_entries) < before
            if removed:
                self._sync_roots_unlocked()
        if removed:
            self._persist_and_notify()
        return removed

    def toggle_folder_entry(self, path: str, enabled: bool | None = None) -> bool:
        key = os.path.normcase(normalize_dir_path(path))
        with self._roots_lock:
            target = next((e for e in self._folder_entries if os.path.normcase(e["path"]) == key), None)
            if target is None:
                return False
            new_state = (not bool(target.get("enabled", True))) if enabled is None else bool(enabled)
            target["enabled"] = new_state
            self._sync_roots_unlocked()
        self._persist_and_notify()
        return True

    def set_subfolder_excluded(self, root_path: str, sub_path: str, excluded: bool) -> bool:
        root_norm = normalize_dir_path(root_path)
        sub_norm = normalize_dir_path(sub_path)
        root_key = os.path.normcase(root_norm)
        sub_key = os.path.normcase(sub_norm)
        try:
            root_real = os.path.normcase(os.path.realpath(root_norm))
            sub_real = os.path.normcase(os.path.realpath(sub_norm))
            if root_real == sub_real or os.path.commonpath([root_real, sub_real]) != root_real:
                return False
        except (OSError, ValueError, TypeError):
            return False

        with self._roots_lock:
            target = next((e for e in self._folder_entries if os.path.normcase(e["path"]) == root_key), None)
            if target is None:
                return False
            excl_list = [normalize_dir_path(x) for x in (target.get("excluded") or []) if isinstance(x, str) and x.strip()]
            if excluded:
                if not any(os.path.normcase(x) == sub_key for x in excl_list):
                    excl_list.append(sub_norm)
            else:
                excl_list = [x for x in excl_list if os.path.normcase(x) != sub_key]
            target["excluded"] = excl_list
        self._persist_and_notify()
        return True

    def build_folders_payload(self) -> dict[str, Any]:
        with self._roots_lock:
            entries = self.get_folder_entries()
            allow_browse = self.allow_pc_browse
        return {
            "allow_pc_browse": allow_browse,
            "folders": _build_folder_status_payload(entries),
            "drives": list_pc_drives(self.browse_roots) if allow_browse else [],
        }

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


def launch_gui(cfg_path: str = DEFAULT_CONFIG_PATH, port: int = DEFAULT_HTTP_PORT, autostart: bool = False) -> int:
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
            self.folder_entries: list[dict[str, Any]] = []
            self.allow_pc_browse_var = tk.BooleanVar(value=True)
            self.server: MediaServer | None = None
            self.discovery: DiscoveryResponder | None = None
            self.update_url: str | None = None
            self._current_url: str = ""
            self._closing = False

            self.title(f"HomeStream PC v{APP_VERSION}")
            self.geometry("740x680")
            self.minsize(620, 560)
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
            cfg = load_library_config(self.cfg_path)
            self.allow_pc_browse_var.set(bool(cfg.get("allow_pc_browse", True)))
            self.folder_entries = list(cfg.get("folders") or [])
            self._render_folder_listbox()
            self.refresh_counts_async()
            self._check_updates_async()
            if autostart and (self.folder_entries or self.allow_pc_browse_var.get()):
                self.after(200, self.toggle_server)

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
            self.listbox.bind("<Double-Button-1>", lambda _e: self.toggle_selected_folder())

            btn_row = tk.Frame(folders_card, bg=SURFACE)
            btn_row.pack(fill="x", padx=14, pady=(0, 8))
            self._make_sec_button(btn_row, "+ เพิ่มโฟลเดอร์", self.add_folder).pack(side="left", padx=(0, 6))
            self._make_sec_button(btn_row, "เปิด/ปิดการแสดง", self.toggle_selected_folder).pack(side="left", padx=(0, 6))
            self._make_sec_button(btn_row, "ซ่อนโฟลเดอร์ย่อย...", self.manage_excluded_subfolders).pack(side="left", padx=(0, 6))
            self._make_sec_button(btn_row, "ลบที่เลือก", self.remove_folder).pack(side="left", padx=(0, 6))
            self._make_sec_button(btn_row, "สแกนใหม่", self.refresh_counts_async).pack(side="left")

            browse_opt_row = tk.Frame(folders_card, bg=SURFACE)
            browse_opt_row.pack(fill="x", padx=14, pady=(0, 10))
            tk.Checkbutton(
                browse_opt_row,
                text='อนุญาตให้แอปเปิดดูไดรฟ์บนคอมและเพิ่ม/ลบโฟลเดอร์ได้เอง ("เลือกจากคอม")',
                variable=self.allow_pc_browse_var,
                command=self._on_toggle_allow_pc_browse,
                font=self.f_small,
                bg=SURFACE,
                fg=TEXT,
                selectcolor=BG,
                activebackground=SURFACE,
                activeforeground=TEXT,
                highlightthickness=0,
                cursor="hand2",
                anchor="w",
            ).pack(side="left", fill="x")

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

        def _render_folder_listbox(self, select_idx: int | None = None) -> None:
            self.listbox.delete(0, "end")
            for idx, entry in enumerate(self.folder_entries):
                path = entry["path"]
                enabled = bool(entry.get("enabled", True))
                excl = entry.get("excluded") or []
                if enabled:
                    suffix = f"  (ซ่อน {len(excl)} โฟลเดอร์ย่อย)" if excl else ""
                    label = f"☑  {path}{suffix}"
                else:
                    label = f"☐  {path}  (ปิดไว้ — ไม่แสดงในแท็บวิดีโอ)"
                self.listbox.insert("end", label)
                try:
                    self.listbox.itemconfig(idx, fg=TEXT if enabled else TEXT_MUTED)
                except tk.TclError:
                    pass
            if select_idx is not None and 0 <= select_idx < len(self.folder_entries):
                self.listbox.selection_set(select_idx)
                self.listbox.activate(select_idx)

        def _sync_server_config(self) -> None:
            if self.server is not None:
                self.server.set_folder_entries(self.folder_entries)
                self.server.set_allow_pc_browse(self.allow_pc_browse_var.get())

        def _on_server_config_changed(self) -> None:
            if not self._closing:
                try:
                    self.after(0, self._sync_ui_from_server)
                except (tk.TclError, RuntimeError):
                    pass

        def _sync_ui_from_server(self) -> None:
            if self._closing or self.server is None:
                return
            sel = self.listbox.curselection()
            sel_idx = sel[0] if sel else None
            self.folder_entries = self.server.get_folder_entries()
            self.allow_pc_browse_var.set(self.server.get_allow_pc_browse())
            self._render_folder_listbox(select_idx=sel_idx)
            self.refresh_counts_async()

        def _add_folder(self, path: str) -> bool:
            abs_path = normalize_dir_path(path)
            norm = os.path.normcase(abs_path)
            if any(os.path.normcase(e["path"]) == norm for e in self.folder_entries):
                return False
            self.folder_entries.append({"path": abs_path, "enabled": True, "excluded": []})
            self._render_folder_listbox(select_idx=len(self.folder_entries) - 1)
            self._sync_server_config()
            return True

        def add_folder(self) -> None:
            chosen = filedialog.askdirectory(title="เลือกโฟลเดอร์หนัง / เพลง")
            if chosen and self._add_folder(chosen):
                self._save_config()
                self.refresh_counts_async()

        def toggle_selected_folder(self) -> None:
            sel = self.listbox.curselection()
            if not sel:
                return
            idx = sel[0]
            if not (0 <= idx < len(self.folder_entries)):
                return
            self.folder_entries[idx]["enabled"] = not bool(self.folder_entries[idx].get("enabled", True))
            self._render_folder_listbox(select_idx=idx)
            self._sync_server_config()
            self._save_config()
            self.refresh_counts_async()

        def _on_toggle_allow_pc_browse(self) -> None:
            self._sync_server_config()
            self._save_config()

        def remove_folder(self) -> None:
            sel = self.listbox.curselection()
            if not sel:
                return
            idx = sel[0]
            if not (0 <= idx < len(self.folder_entries)):
                return
            self.folder_entries.pop(idx)
            next_sel = min(idx, len(self.folder_entries) - 1) if self.folder_entries else None
            self._render_folder_listbox(select_idx=next_sel)
            self._sync_server_config()
            self._save_config()
            self.refresh_counts_async()

        def manage_excluded_subfolders(self) -> None:
            sel = self.listbox.curselection()
            if not sel:
                messagebox.showinfo("HomeStream", "กรุณาเลือกโฟลเดอร์หลักจากรายการด้านบนก่อนครับ")
                return
            idx = sel[0]
            if not (0 <= idx < len(self.folder_entries)):
                return

            entry = self.folder_entries[idx]
            root_path = entry["path"]
            if not os.path.isdir(root_path):
                messagebox.showwarning("HomeStream", f"ไม่พบโฟลเดอร์นี้ในเครื่อง:\n{root_path}")
                return

            root_real = os.path.normcase(os.path.realpath(root_path))
            current_excluded = {
                os.path.normcase(os.path.realpath(normalize_dir_path(e))): normalize_dir_path(e)
                for e in (entry.get("excluded") or [])
                if isinstance(e, str) and e.strip()
            }

            candidates: dict[str, tuple[str, str]] = {}
            try:
                with os.scandir(root_path) as scanner:
                    for item in scanner:
                        try:
                            if not item.is_dir(follow_symlinks=False):
                                continue
                        except OSError:
                            continue
                        if item.name.lower() in _WINDOWS_HIDDEN_DIRS:
                            continue
                        sub_abs = normalize_dir_path(item.path)
                        sub_real = os.path.normcase(os.path.realpath(sub_abs))
                        candidates[sub_real] = (item.name, sub_abs)
            except OSError as exc:
                messagebox.showerror("HomeStream", f"อ่านโฟลเดอร์ย่อยไม่ได้:\n{exc}")
                return

            for ex_real, ex_abs in current_excluded.items():
                if ex_real not in candidates:
                    try:
                        rel = os.path.relpath(ex_abs, root_path)
                    except ValueError:
                        rel = ex_abs
                    candidates[ex_real] = (rel, ex_abs)

            modal = tk.Toplevel(self)
            modal.title("ซ่อนโฟลเดอร์ย่อย")
            modal.geometry("540x430")
            modal.minsize(440, 340)
            modal.configure(bg=BG)
            modal.transient(self)
            modal.grab_set()

            tk.Label(
                modal,
                text=f"จัดการโฟลเดอร์ย่อยใน:\n{root_path}",
                font=self.f_heading,
                bg=BG,
                fg=TEXT,
                anchor="w",
                justify="left",
                wraplength=500,
            ).pack(fill="x", padx=16, pady=(14, 4))

            tk.Label(
                modal,
                text="ติ๊กถูก = แสดงในแท็บวิดีโอ/เพลง  •  เอาติ๊กออก = ซ่อนจากแท็บหลัก (ยังเปิดดูได้ใน 'เลือกจากคอม')",
                font=self.f_small,
                bg=BG,
                fg=TEXT_MUTED,
                anchor="w",
                wraplength=500,
                justify="left",
            ).pack(fill="x", padx=16, pady=(0, 8))

            list_container = tk.Frame(modal, bg=SURFACE, highlightbackground=BORDER, highlightthickness=1)
            list_container.pack(fill="both", expand=True, padx=16, pady=(0, 10))

            canvas = tk.Canvas(list_container, bg=SURFACE, highlightthickness=0)
            vscroll = tk.Scrollbar(list_container, orient="vertical", command=canvas.yview)
            inner = tk.Frame(canvas, bg=SURFACE)
            inner_id = canvas.create_window((0, 0), window=inner, anchor="nw")
            canvas.configure(yscrollcommand=vscroll.set)
            canvas.pack(side="left", fill="both", expand=True)
            vscroll.pack(side="right", fill="y")

            inner.bind("<Configure>", lambda _e: canvas.configure(scrollregion=canvas.bbox("all")))
            canvas.bind("<Configure>", lambda e: canvas.itemconfigure(inner_id, width=e.width))

            row_vars: dict[str, tuple[str, tk.BooleanVar]] = {}

            def rebuild_rows() -> None:
                for child in inner.winfo_children():
                    child.destroy()
                if not candidates:
                    tk.Label(
                        inner,
                        text="ไม่พบโฟลเดอร์ย่อยในโฟลเดอร์นี้",
                        font=self.f_body,
                        bg=SURFACE,
                        fg=TEXT_MUTED,
                        pady=20,
                    ).pack(fill="x")
                    return

                sorted_items = sorted(candidates.items(), key=lambda kv: natural_sort_key(kv[1][0]))
                for sub_real, (disp_name, sub_abs) in sorted_items:
                    if sub_real in row_vars:
                        var = row_vars[sub_real][1]
                    else:
                        var = tk.BooleanVar(value=(sub_real not in current_excluded))
                        row_vars[sub_real] = (sub_abs, var)
                    tk.Checkbutton(
                        inner,
                        text=disp_name,
                        variable=var,
                        font=self.f_body,
                        bg=SURFACE,
                        fg=TEXT,
                        selectcolor=BG,
                        activebackground=SURFACE_ALT,
                        activeforeground=TEXT,
                        highlightthickness=0,
                        anchor="w",
                        padx=8,
                        pady=4,
                        cursor="hand2",
                    ).pack(fill="x", padx=6, pady=1)

            rebuild_rows()

            def add_nested_exclusion() -> None:
                picked = filedialog.askdirectory(parent=modal, initialdir=root_path, title="เลือกโฟลเดอร์ย่อยที่จะซ่อน")
                if not picked:
                    return
                picked_abs = normalize_dir_path(picked)
                picked_real = os.path.normcase(os.path.realpath(picked_abs))
                try:
                    if picked_real == root_real or os.path.commonpath([root_real, picked_real]) != root_real:
                        messagebox.showwarning("HomeStream", "กรุณาเลือกโฟลเดอร์ที่อยู่ภายในโฟลเดอร์หลักนี้ครับ", parent=modal)
                        return
                except ValueError:
                    return
                rel = os.path.relpath(picked_abs, root_path)
                candidates[picked_real] = (rel, picked_abs)
                row_vars[picked_real] = (picked_abs, tk.BooleanVar(value=False))
                rebuild_rows()

            def save_modal() -> None:
                new_excluded: list[str] = []
                for _sub_real, (sub_abs, var) in row_vars.items():
                    if not var.get():
                        new_excluded.append(sub_abs)
                new_excluded.sort(key=natural_sort_key)
                self.folder_entries[idx]["excluded"] = new_excluded
                self._render_folder_listbox(select_idx=idx)
                self._sync_server_config()
                self._save_config()
                self.refresh_counts_async()
                modal.destroy()

            actions = tk.Frame(modal, bg=BG)
            actions.pack(fill="x", padx=16, pady=(0, 14))
            self._make_sec_button(actions, "+ เลือกโฟลเดอร์ย่อยอื่นที่จะซ่อน...", add_nested_exclusion).pack(side="left")
            tk.Button(
                actions,
                text="บันทึก",
                font=self.f_body,
                bg=ACCENT,
                fg="#121212",
                activebackground=ACCENT_HOVER,
                activeforeground="#121212",
                relief="flat",
                padx=16,
                pady=6,
                cursor="hand2",
                command=save_modal,
            ).pack(side="right", padx=(8, 0))
            self._make_sec_button(actions, "ยกเลิก", modal.destroy).pack(side="right")

        def _save_config(self) -> None:
            try:
                save_library_config(
                    self.cfg_path,
                    {
                        "version": 2,
                        "allow_pc_browse": self.allow_pc_browse_var.get(),
                        "folders": self.folder_entries,
                    },
                )
            except OSError as exc:
                messagebox.showerror("HomeStream", f"บันทึกการตั้งค่าโฟลเดอร์ไม่สำเร็จ:\n{exc}")

        def refresh_counts_async(self) -> None:
            snapshot = [
                {"path": e["path"], "enabled": bool(e.get("enabled", True)), "excluded": list(e.get("excluded") or [])}
                for e in self.folder_entries
            ]

            def worker() -> None:
                items = scan_library(snapshot)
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

            allow_browse = self.allow_pc_browse_var.get()
            if not self.folder_entries and not allow_browse:
                messagebox.showwarning("HomeStream", "กรุณาเลือกโฟลเดอร์หนังหรือเพลงอย่างน้อย 1 โฟลเดอร์ก่อนครับ")
                return

            try:
                srv = MediaServer(
                    folder_entries=self.folder_entries,
                    host="0.0.0.0",
                    port=self.port,
                    allow_pc_browse=allow_browse,
                    config_path=self.cfg_path,
                    on_config_changed=self._on_server_config_changed,
                )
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
    folders: list[str] | None = None,
    host: str = "0.0.0.0",
    port: int = DEFAULT_HTTP_PORT,
    enable_discovery: bool = True,
    folder_entries: list[dict[str, Any]] | None = None,
    allow_pc_browse: bool = True,
    config_path: str | None = None,
) -> int:
    """Run HomeStream server in headless CLI mode until interrupted."""
    entries = (
        _normalize_folder_entries(folder_entries)
        if folder_entries is not None
        else _normalize_folder_entries(folders or [])
    )
    if not entries and not allow_pc_browse:
        print("Error: --headless requires at least one --folder (or saved folders.json).", file=sys.stderr)
        return 2

    server = MediaServer(
        folder_entries=entries,
        host=host,
        port=port,
        allow_pc_browse=allow_pc_browse,
        config_path=config_path,
    )
    discovery = DiscoveryResponder(http_port=server.server_port, discovery_port=DEFAULT_DISCOVERY_PORT)
    udp_ok = discovery.start() if enable_discovery else False

    ips = get_local_ips()
    active_roots = server.get_roots()
    print(f"HomeStream PC v{APP_VERSION} (headless)")
    print(f"Sharing {len(active_roots)} enabled folder(s) (PC browse={'on' if allow_pc_browse else 'off'}):")
    for f in active_roots:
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
    parser.add_argument("--autostart", action="store_true", help="Auto-start sharing when GUI opens")
    parser.add_argument("--no-browse", action="store_true", help="Disable full PC drive browsing in headless mode")

    args = parser.parse_args(argv)
    if args.headless:
        if args.folder:
            return run_headless(
                folders=args.folder,
                host=args.host,
                port=args.port,
                enable_discovery=not args.no_discovery,
                allow_pc_browse=not args.no_browse,
            )
        cfg = load_library_config(args.config)
        entries = cfg.get("folders") or []
        if not entries:
            print("Error: --headless requires at least one --folder (or saved folders.json).", file=sys.stderr)
            return 2
        return run_headless(
            folder_entries=entries,
            host=args.host,
            port=args.port,
            enable_discovery=not args.no_discovery,
            allow_pc_browse=(False if args.no_browse else bool(cfg.get("allow_pc_browse", True))),
            config_path=args.config,
        )

    return launch_gui(cfg_path=args.config, port=args.port, autostart=args.autostart)


if __name__ == "__main__":
    raise SystemExit(main())
