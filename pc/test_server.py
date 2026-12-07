#!/usr/bin/env python3
"""Comprehensive stdlib unittest suite for HomeStream PC server."""

from __future__ import annotations

import http.client
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
import urllib.error
from unittest import mock

_PC_DIR = os.path.dirname(os.path.abspath(__file__))
if _PC_DIR not in sys.path:
    sys.path.insert(0, _PC_DIR)

import home_stream_pc as hs  # noqa: E402


class TestHeadlessAndExports(unittest.TestCase):
    def test_required_exports(self) -> None:
        self.assertEqual(hs.APP_VERSION, "0.3.0")
        self.assertIn(".mkv", hs.VIDEO)
        self.assertIn(".mp3", hs.AUDIO)
        self.assertEqual(set(hs.SUB_EXTS), {".srt", ".vtt"})
        for attr in (
            "MediaServer",
            "scan_media",
            "scan_library",
            "is_allowed_path",
            "is_allowed_browse_dir",
            "is_allowed_browse_media_path",
            "browse_directory",
            "list_pc_drives",
            "load_library_config",
            "save_library_config",
            "srt_to_vtt",
            "decode_subtitle_bytes",
            "natural_sort_key",
            "DiscoveryResponder",
            "check_github_update",
            "get_local_ips",
            "parse_version",
            "main",
        ):
            self.assertTrue(hasattr(hs, attr), f"Missing export: {attr}")

    def test_headless_import_without_tkinter_or_display(self) -> None:
        env = dict(os.environ)
        env.pop("DISPLAY", None)
        env.pop("WAYLAND_DISPLAY", None)
        code = (
            "import sys; "
            "sys.modules['tkinter'] = None; "
            f"sys.path.insert(0, {repr(_PC_DIR)}); "
            "import home_stream_pc as hs; "
            "assert hs.APP_VERSION == '0.3.0'; "
            "print('OK')"
        )
        proc = subprocess.run(
            [sys.executable, "-c", code],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        self.assertEqual(proc.stdout.strip(), "OK")

    def test_cli_headless_missing_folders_exits_nonzero(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            missing_cfg = os.path.join(tmpdir, "missing_folders.json")
            buf = io.StringIO()
            with mock.patch("sys.stderr", buf):
                rc = hs.main(["--headless", "--config", missing_cfg])
            self.assertNotEqual(rc, 0)
            self.assertIn("--headless", buf.getvalue())

    def test_cli_headless_serves_and_exits_on_sigterm(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            media = os.path.join(tmpdir, "clip.mp4")
            with open(media, "wb") as fh:
                fh.write(b"mp4bytes")
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
            sock.close()

            proc = subprocess.Popen(
                [
                    sys.executable,
                    os.path.join(_PC_DIR, "home_stream_pc.py"),
                    "--headless",
                    "--folder",
                    tmpdir,
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(port),
                    "--no-discovery",
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            try:
                import time

                deadline = time.monotonic() + 5.0
                info = None
                while time.monotonic() < deadline:
                    try:
                        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=1)
                        conn.request("GET", "/api/info")
                        resp = conn.getresponse()
                        if resp.status == 200:
                            info = json.loads(resp.read().decode("utf-8"))
                            conn.close()
                            break
                        conn.close()
                    except OSError:
                        time.sleep(0.05)
                self.assertIsNotNone(info)
                assert info is not None
                self.assertEqual(info["counts"]["video"], 1)
                self.assertEqual(info["port"], port)
            finally:
                proc.terminate()
                stdout, stderr = proc.communicate(timeout=5)
            self.assertEqual(proc.returncode, 0, msg=stderr)
            self.assertIn("HomeStream PC", stdout)


class TestScanAndNaturalSort(unittest.TestCase):
    def test_natural_sort_order(self) -> None:
        names = ["ep10.mp4", "ep2.mp4", "ep1.mp4", "ep20.mp4", "Movie 10.mkv", "Movie 2.mkv"]
        sorted_names = sorted(names, key=hs.natural_sort_key)
        self.assertEqual(
            sorted_names,
            ["ep1.mp4", "ep2.mp4", "ep10.mp4", "ep20.mp4", "Movie 2.mkv", "Movie 10.mkv"],
        )

    def test_recursive_scan_schema_and_subtitles(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            movies_dir = os.path.join(tmpdir, "Movies", "SciFi")
            music_dir = os.path.join(tmpdir, "Music")
            os.makedirs(movies_dir)
            os.makedirs(music_dir)

            root_vid = os.path.join(tmpdir, "ep2.mp4")
            nested_vid = os.path.join(movies_dir, "ep10.mkv")
            ep1_vid = os.path.join(movies_dir, "ep1.mp4")
            ep1_special = os.path.join(movies_dir, "ep1_special.mp4")
            song_flac = os.path.join(music_dir, "Track 01.flac")
            ignored_txt = os.path.join(tmpdir, "readme.txt")

            for p, content in (
                (root_vid, b"video2"),
                (nested_vid, b"video10"),
                (ep1_vid, b"video1"),
                (ep1_special, b"special1"),
                (song_flac, b"flacdata"),
                (ignored_txt, b"ignore"),
            ):
                with open(p, "wb") as fh:
                    fh.write(content)

            # Subtitles matching ep10.mkv (case-insensitive, exact, th, en, ja)
            sub_exact = os.path.join(movies_dir, "EP10.VTT")
            sub_th = os.path.join(movies_dir, "ep10.th.srt")
            sub_en = os.path.join(movies_dir, "ep10_en.vtt")
            sub_ja = os.path.join(movies_dir, "ep10-ja.srt")
            # Belongs to ep1_special.mp4, NOT ep1.mp4
            sub_special = os.path.join(movies_dir, "ep1_special.srt")
            sub_ep1_th = os.path.join(movies_dir, "ep1.th.srt")

            for sp in (sub_exact, sub_th, sub_en, sub_ja, sub_special, sub_ep1_th):
                with open(sp, "w", encoding="utf-8") as fh:
                    fh.write("1\n00:00:01,000 --> 00:00:02,000\nHi\n")

            missing_dir = os.path.join(tmpdir, "does_not_exist")
            items = hs.scan_media([tmpdir, tmpdir, missing_dir])
            names = [it["name"] for it in items]
            self.assertEqual(names, ["ep1.mp4", "ep1_special.mp4", "ep2.mp4", "ep10.mkv", "Track 01.flac"])

            by_name = {it["name"]: it for it in items}
            self.assertEqual(by_name["ep2.mp4"]["folder"], ".")
            self.assertEqual(by_name["ep2.mp4"]["kind"], "video")
            self.assertEqual(by_name["ep2.mp4"]["ext"], ".mp4")
            self.assertEqual(by_name["ep2.mp4"]["size"], 6)
            self.assertEqual(len(by_name["ep2.mp4"]["id"]), 40)
            self.assertEqual(by_name["ep2.mp4"]["root"], os.path.abspath(tmpdir))

            self.assertEqual(by_name["ep10.mkv"]["folder"], os.path.join("Movies", "SciFi"))
            self.assertEqual(by_name["Track 01.flac"]["kind"], "audio")
            self.assertEqual(by_name["Track 01.flac"]["ext"], ".flac")

            ep10_subs = by_name["ep10.mkv"]["subs"]
            self.assertEqual(len(ep10_subs), 4)
            self.assertEqual(ep10_subs[0]["lang"], "th")  # Thai prioritized first
            langs = {s["lang"] for s in ep10_subs}
            self.assertEqual(langs, {"th", "en", "ja", "und"})
            for sub in ep10_subs:
                self.assertIn(sub["ext"], {".srt", ".vtt"})
                self.assertTrue(sub["label"])

            # Verify ep1.mp4 did NOT swallow ep1_special.srt
            self.assertEqual([os.path.basename(s["path"]) for s in by_name["ep1.mp4"]["subs"]], ["ep1.th.srt"])
            self.assertEqual(
                [os.path.basename(s["path"]) for s in by_name["ep1_special.mp4"]["subs"]],
                ["ep1_special.srt"],
            )


class TestSubtitleDecodingAndVtt(unittest.TestCase):
    def test_decode_encodings(self) -> None:
        thai_text = "สวัสดี HomeStream ภาษาไทย"
        self.assertEqual(hs.decode_subtitle_bytes(b"\xef\xbb\xbf" + thai_text.encode("utf-8")), thai_text)
        self.assertEqual(hs.decode_subtitle_bytes(thai_text.encode("cp874")), thai_text)
        self.assertEqual(hs.decode_subtitle_bytes(thai_text.encode("utf-16")), thai_text)
        self.assertEqual(hs.decode_subtitle_bytes(b"\xff\xfe" + thai_text.encode("utf-16-le")), thai_text)
        self.assertEqual(hs.decode_subtitle_bytes(b"\xfe\xff" + thai_text.encode("utf-16-be")), thai_text)
        # 0xDC and 0xFC are undefined in cp874, exercising latin-1 fallback
        self.assertEqual(hs.decode_subtitle_bytes(bytes([0xDC, 0xFC])), "Üü")

    def test_srt_to_vtt_conversion(self) -> None:
        srt = (
            "\ufeff1\r\n"
            "00:00:01,250 --> 00:00:04,500\r\n"
            "ราคา 1,000 บาท\r\n"
            "\r\n"
            "2\r\n"
            "0:01:02,345 --> 0:01:05,678\r\n"
            "บรรทัดที่สอง\r\n"
        )
        vtt = hs.srt_to_vtt(srt)
        self.assertTrue(vtt.startswith("WEBVTT\n\n"))
        self.assertNotIn("\r", vtt)
        self.assertIn("00:00:01.250 --> 00:00:04.500", vtt)
        self.assertIn("0:01:02.345 --> 0:01:05.678", vtt)
        self.assertIn("ราคา 1,000 บาท", vtt)


class TestPathSecurity(unittest.TestCase):
    def test_traversal_sibling_symlink_and_extensions(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = os.path.join(tmpdir, "media")
            sibling = os.path.join(tmpdir, "media_secret")
            outside = os.path.join(tmpdir, "outside")
            os.makedirs(root)
            os.makedirs(sibling)
            os.makedirs(outside)

            ok_mp4 = os.path.join(root, "ok.mp4")
            ok_srt = os.path.join(root, "ok.srt")
            note_txt = os.path.join(root, "secret.txt")
            sibling_mp4 = os.path.join(sibling, "secret.mp4")
            outside_mp4 = os.path.join(outside, "private.mp4")

            for p in (ok_mp4, ok_srt, note_txt, sibling_mp4, outside_mp4):
                with open(p, "wb") as fh:
                    fh.write(b"data")

            self.assertTrue(hs.is_allowed_path(ok_mp4, [root], hs.VIDEO | hs.AUDIO))
            self.assertTrue(hs.is_allowed_path(ok_srt, [root], hs.SUB_EXTS))

            # Path traversal
            traversal = os.path.join(root, "..", "outside", "private.mp4")
            self.assertFalse(hs.is_allowed_path(traversal, [root], hs.VIDEO | hs.AUDIO))

            # Sibling prefix collision (/tmp/.../media vs /tmp/.../media_secret)
            self.assertFalse(hs.is_allowed_path(sibling_mp4, [root], hs.VIDEO | hs.AUDIO))

            # Disallowed extensions & directory & null byte
            self.assertFalse(hs.is_allowed_path(note_txt, [root], hs.VIDEO | hs.AUDIO))
            self.assertFalse(hs.is_allowed_path(ok_srt, [root], hs.VIDEO | hs.AUDIO))
            self.assertFalse(hs.is_allowed_path(ok_mp4, [root], hs.SUB_EXTS))
            self.assertFalse(hs.is_allowed_path(root, [root], hs.VIDEO | hs.AUDIO))
            self.assertFalse(hs.is_allowed_path("", [root], hs.VIDEO | hs.AUDIO))
            self.assertFalse(hs.is_allowed_path(ok_mp4 + "\x00.mp4", [root], hs.VIDEO | hs.AUDIO))

            # Symlink escape & symlink extension spoof
            if hasattr(os, "symlink"):
                escaped_link = os.path.join(root, "escape.mp4")
                spoofed_link = os.path.join(root, "spoof.mp4")
                try:
                    os.symlink(outside_mp4, escaped_link)
                    os.symlink(note_txt, spoofed_link)
                except OSError:
                    pass
                else:
                    self.assertFalse(hs.is_allowed_path(escaped_link, [root], hs.VIDEO | hs.AUDIO))
                    self.assertFalse(hs.is_allowed_path(spoofed_link, [root], hs.VIDEO | hs.AUDIO))


class TestHttpEndpoints(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.root = os.path.join(self.tmpdir.name, "library")
        self.sibling = os.path.join(self.tmpdir.name, "library_secret")
        os.makedirs(self.root)
        os.makedirs(self.sibling)

        self.video_path = os.path.join(self.root, "Sample Movie.mkv")
        self.video_bytes = b"0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
        with open(self.video_path, "wb") as fh:
            fh.write(self.video_bytes)

        self.empty_mp4 = os.path.join(self.root, "empty.mp4")
        with open(self.empty_mp4, "wb") as fh:
            fh.write(b"")

        self.audio_path = os.path.join(self.root, "Song 01.flac")
        with open(self.audio_path, "wb") as fh:
            fh.write(b"FLACDATA")

        self.thai_srt_path = os.path.join(self.root, "Sample Movie.th.srt")
        srt_text = "1\r\n00:00:01,000 --> 00:00:02,500\r\nสวัสดีครับ\r\n"
        with open(self.thai_srt_path, "wb") as fh:
            fh.write(srt_text.encode("cp874"))

        self.utf8_bom_srt = os.path.join(self.root, "Sample Movie.en.srt")
        with open(self.utf8_bom_srt, "wb") as fh:
            fh.write(b"\xef\xbb\xbf1\n0:00:01,100 --> 0:00:02,200\nHello\n")

        self.note_path = os.path.join(self.root, "notes.txt")
        with open(self.note_path, "wb") as fh:
            fh.write(b"not media")

        self.sibling_mp4 = os.path.join(self.sibling, "secret.mp4")
        with open(self.sibling_mp4, "wb") as fh:
            fh.write(b"secret")

        self.server = hs.MediaServer(roots=[self.root], host="127.0.0.1", port=0, server_name="TestBox")
        self.server.start_background()
        self.port = self.server.server_port

    def tearDown(self) -> None:
        self.server.stop()
        self.tmpdir.cleanup()

    def _request(self, method: str, path: str, headers: dict[str, str] | None = None) -> tuple[int, dict[str, str], bytes]:
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn.request(method, path, headers=headers or {})
            resp = conn.getresponse()
            body = resp.read()
            hdrs = {k.lower(): v for k, v in resp.getheaders()}
            return resp.status, hdrs, body
        finally:
            conn.close()

    def test_root_serves_player_html(self) -> None:
        status, hdrs, body = self._request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn("text/html", hdrs.get("content-type", ""))
        html = body.decode("utf-8")
        self.assertIn("HomeStream", html)
        self.assertIn("#FF8800", html)
        self.assertNotIn('onclick="play(', html)

    def test_api_info_and_list_and_cors(self) -> None:
        status, hdrs, body = self._request("GET", "/api/info")
        self.assertEqual(status, 200)
        self.assertEqual(hdrs.get("access-control-allow-origin"), "*")
        info = json.loads(body.decode("utf-8"))
        self.assertEqual(info["name"], "TestBox")
        self.assertEqual(info["version"], hs.APP_VERSION)
        self.assertEqual(info["port"], self.port)
        self.assertEqual(info["folders"], 1)
        self.assertFalse(info["allow_pc_browse"])
        self.assertEqual(info["counts"], {"video": 2, "audio": 1})
        self.assertIsInstance(info["ffmpeg"], bool)

        status, hdrs, body = self._request("GET", "/api/list")
        self.assertEqual(status, 200)
        self.assertEqual(hdrs.get("access-control-allow-origin"), "*")
        items = json.loads(body.decode("utf-8"))
        self.assertEqual([i["name"] for i in items], ["empty.mp4", "Sample Movie.mkv", "Song 01.flac"])
        mkv = items[1]
        self.assertEqual(mkv["title"], "Sample Movie")
        self.assertEqual(mkv["kind"], "video")
        self.assertEqual(mkv["ext"], ".mkv")
        self.assertEqual(len(mkv["subs"]), 2)

        status, hdrs, _ = self._request("OPTIONS", "/stream")
        self.assertEqual(status, 204)
        self.assertEqual(hdrs.get("access-control-allow-origin"), "*")

    def test_head_and_range_streaming(self) -> None:
        from urllib.parse import quote

        enc = quote(self.video_path, safe="")
        status, hdrs, body = self._request("HEAD", f"/stream?path={enc}")
        self.assertEqual(status, 200)
        self.assertEqual(hdrs.get("content-type"), "video/x-matroska")
        self.assertEqual(hdrs.get("accept-ranges"), "bytes")
        self.assertEqual(hdrs.get("content-length"), str(len(self.video_bytes)))
        self.assertEqual(body, b"")

        # Full GET
        status, hdrs, body = self._request("GET", f"/stream?path={enc}")
        self.assertEqual(status, 200)
        self.assertEqual(body, self.video_bytes)

        # Single byte range
        status, hdrs, body = self._request("GET", f"/stream?path={enc}", {"Range": "bytes=0-9"})
        self.assertEqual(status, 206)
        self.assertEqual(hdrs.get("content-range"), f"bytes 0-9/{len(self.video_bytes)}")
        self.assertEqual(hdrs.get("content-length"), "10")
        self.assertEqual(body, self.video_bytes[:10])

        # Open-ended range
        status, hdrs, body = self._request("GET", f"/stream?path={enc}", {"Range": "bytes=10-"})
        self.assertEqual(status, 206)
        self.assertEqual(hdrs.get("content-range"), f"bytes 10-{len(self.video_bytes) - 1}/{len(self.video_bytes)}")
        self.assertEqual(body, self.video_bytes[10:])

        # Suffix range
        status, hdrs, body = self._request("GET", f"/stream?path={enc}", {"Range": "bytes=-5"})
        self.assertEqual(status, 206)
        self.assertEqual(hdrs.get("content-range"), f"bytes {len(self.video_bytes) - 5}-{len(self.video_bytes) - 1}/{len(self.video_bytes)}")
        self.assertEqual(body, self.video_bytes[-5:])

        # Unsatisfiable ranges -> 416
        for bad_range in ("bytes=99999-", "bytes=10-5", "bytes=-0"):
            status, hdrs, _ = self._request("GET", f"/stream?path={enc}", {"Range": bad_range})
            self.assertEqual(status, 416)
            self.assertEqual(hdrs.get("content-range"), f"bytes */{len(self.video_bytes)}")

        # HEAD with Range -> 206 with empty body
        status, hdrs, body = self._request("HEAD", f"/stream?path={enc}", {"Range": "bytes=0-4"})
        self.assertEqual(status, 206)
        self.assertEqual(hdrs.get("content-range"), f"bytes 0-4/{len(self.video_bytes)}")
        self.assertEqual(hdrs.get("content-length"), "5")
        self.assertEqual(body, b"")

        # Empty file
        enc_empty = quote(self.empty_mp4, safe="")
        status, hdrs, body = self._request("GET", f"/stream?path={enc_empty}")
        self.assertEqual(status, 200)
        self.assertEqual(body, b"")
        status, hdrs, _ = self._request("GET", f"/stream?path={enc_empty}", {"Range": "bytes=0-0"})
        self.assertEqual(status, 416)
        self.assertEqual(hdrs.get("content-range"), "bytes */0")

    def test_explicit_mime_map_and_transcode(self) -> None:
        from urllib.parse import quote

        expected_mimes = {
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
        for ext, mime in expected_mimes.items():
            p = os.path.join(self.root, f"mime_check{ext}")
            with open(p, "wb") as fh:
                fh.write(b"abc")
            status, hdrs, _ = self._request("HEAD", f"/stream?path={quote(p, safe='')}")
            self.assertEqual(status, 200, msg=ext)
            self.assertEqual(hdrs.get("content-type"), mime, msg=ext)

        enc = quote(self.video_path, safe="")
        with mock.patch.object(hs.shutil, "which", return_value=None):
            status, _, _ = self._request("GET", f"/stream?path={enc}&transcode=1")
            self.assertEqual(status, 501)

        fake_proc = mock.MagicMock()
        fake_proc.stdout = io.BytesIO(b"FAKEFMP4")
        fake_proc.poll.return_value = 0
        with (
            mock.patch.object(hs.shutil, "which", return_value="/usr/bin/ffmpeg"),
            mock.patch.object(hs.subprocess, "Popen", return_value=fake_proc) as popen_mock,
        ):
            status, hdrs, body = self._request("GET", f"/stream?path={enc}&transcode=1")
            self.assertEqual(status, 200)
            self.assertEqual(hdrs.get("content-type"), "video/mp4")
            self.assertEqual(body, b"FAKEFMP4")
            cmd_args = popen_mock.call_args[0][0]
            self.assertIn("frag_keyframe+empty_moov+default_base_moof", cmd_args)

    def test_stream_security_and_transcode_501(self) -> None:
        from urllib.parse import quote

        for bad_path in (
            self.sibling_mp4,
            self.note_path,
            self.thai_srt_path,
            os.path.join(self.root, "..", "library_secret", "secret.mp4"),
            os.path.join(self.root, "missing.mp4"),
        ):
            status, _, _ = self._request("GET", f"/stream?path={quote(bad_path, safe='')}")
            self.assertEqual(status, 404, msg=f"Expected 404 for {bad_path}")

        enc = quote(self.video_path, safe="")
        with mock.patch.object(hs.shutil, "which", return_value=None):
            status, _, _ = self._request("GET", f"/stream?path={enc}&transcode=1")
            self.assertEqual(status, 501)

    def test_subtitle_endpoint(self) -> None:
        from urllib.parse import quote

        # Thai cp874 converted to WebVTT
        status, hdrs, body = self._request("GET", f"/subtitle?path={quote(self.thai_srt_path, safe='')}")
        self.assertEqual(status, 200)
        self.assertIn("text/vtt", hdrs.get("content-type", ""))
        self.assertEqual(hdrs.get("access-control-allow-origin"), "*")
        text = body.decode("utf-8")
        self.assertTrue(text.startswith("WEBVTT\n\n"))
        self.assertIn("00:00:01.000 --> 00:00:02.500", text)
        self.assertIn("สวัสดีครับ", text)

        # Single-digit hour SRT converted cleanly
        status, _, body = self._request("GET", f"/subtitle?path={quote(self.utf8_bom_srt, safe='')}")
        self.assertEqual(status, 200)
        self.assertIn("0:00:01.100 --> 0:00:02.200", body.decode("utf-8"))

        # Raw format preserves comma timestamp
        status, _, body = self._request("GET", f"/subtitle?path={quote(self.utf8_bom_srt, safe='')}&format=raw")
        self.assertEqual(status, 200)
        self.assertIn("0:00:01,100 --> 0:00:02,200", body.decode("utf-8"))

        # Video file rejected via /subtitle
        status, _, _ = self._request("GET", f"/subtitle?path={quote(self.video_path, safe='')}")
        self.assertEqual(status, 404)


class TestDiscoveryNetworkingAndUpdates(unittest.TestCase):
    def test_udp_discovery_round_trip(self) -> None:
        responder = hs.DiscoveryResponder(http_port=8765, discovery_port=0, host="127.0.0.1", server_name="LanBox")
        self.assertTrue(responder.start())
        try:
            client = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            client.settimeout(2.0)
            try:
                client.sendto(b"HOMESTREAM_DISCOVER", ("127.0.0.1", responder.port))
                data, _ = client.recvfrom(4096)
            finally:
                client.close()
            payload = json.loads(data.decode("utf-8"))
            self.assertEqual(
                payload,
                {
                    "service": "homestream",
                    "name": "LanBox",
                    "port": 8765,
                    "version": hs.APP_VERSION,
                },
            )
        finally:
            responder.stop()

    def test_udp_discovery_port_busy_graceful(self) -> None:
        occupier = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        occupier.bind(("127.0.0.1", 0))
        busy_port = occupier.getsockname()[1]
        try:
            responder = hs.DiscoveryResponder(http_port=8765, discovery_port=busy_port, host="127.0.0.1")
            started = responder.start()
            # On Linux without SO_REUSEPORT, binding the exact same address:port fails gracefully
            if not started:
                self.assertFalse(responder.active)
            responder.stop()
        finally:
            occupier.close()

    def test_get_local_ips(self) -> None:
        ips = hs.get_local_ips()
        self.assertTrue(len(ips) >= 1)
        for ip in ips:
            socket.inet_aton(ip)
            self.assertNotEqual(ip, "0.0.0.0")

    def test_parse_version_semver(self) -> None:
        self.assertEqual(hs.parse_version("0.1.0"), (0, 1, 0))
        self.assertEqual(hs.parse_version("v1.2.3"), (1, 2, 3))
        self.assertEqual(hs.parse_version("V2.4"), (2, 4, 0))
        self.assertEqual(hs.parse_version("v1.2.3-beta.1"), (1, 2, 3))
        self.assertLess(hs.parse_version("0.1.0"), hs.parse_version("0.2.0"))
        self.assertLess(hs.parse_version("v0.2.0"), hs.parse_version("v0.10.0"))
        self.assertEqual(hs.parse_version("1.0.0"), hs.parse_version("v1.0.0"))

    def test_check_github_update(self) -> None:
        class _FakeResp(io.BytesIO):
            status = 200

            def __enter__(self) -> "_FakeResp":
                return self

            def __exit__(self, *args: object) -> None:
                self.close()

        newer_payload = json.dumps(
            {
                "tag_name": "v0.2.0",
                "name": "HomeStream v0.2.0",
                "html_url": "https://github.com/thanadet2536-code/movie-home-mobile/releases/tag/v0.2.0",
                "draft": False,
                "prerelease": False,
                "body": "Release notes",
                "assets": [],
            }
        ).encode("utf-8")
        with mock.patch("urllib.request.urlopen", return_value=_FakeResp(newer_payload)):
            upd = hs.check_github_update("0.1.0")
            self.assertIsNotNone(upd)
            assert upd is not None
            self.assertEqual(upd["tag"], "v0.2.0")
            self.assertEqual(upd["version"], "0.2.0")

        same_payload = json.dumps(
            {"tag_name": "v0.1.0", "draft": False, "prerelease": False}
        ).encode("utf-8")
        with mock.patch("urllib.request.urlopen", return_value=_FakeResp(same_payload)):
            self.assertIsNone(hs.check_github_update("0.1.0"))

        pre_payload = json.dumps(
            {"tag_name": "v0.3.0-rc1", "draft": False, "prerelease": True}
        ).encode("utf-8")
        with mock.patch("urllib.request.urlopen", return_value=_FakeResp(pre_payload)):
            self.assertIsNone(hs.check_github_update("0.1.0"))

        with mock.patch("urllib.request.urlopen", side_effect=urllib.error.URLError("offline")):
            self.assertIsNone(hs.check_github_update("0.1.0"))

    def test_atomic_folders_config_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            cfg = os.path.join(tmpdir, "folders.json")
            folders = [os.path.join(tmpdir, "หนัง"), os.path.join(tmpdir, "เพลง")]
            hs.save_folders_config(cfg, folders)
            loaded = hs.load_folders_config(cfg)
            self.assertEqual(loaded, [os.path.abspath(f) for f in folders])
            leftovers = [f for f in os.listdir(tmpdir) if f.startswith(".folders_")]
            self.assertEqual(leftovers, [])


class TestPcBrowseAndLibraryManagement(unittest.TestCase):
    def _post_json(self, port: int, path: str, body: dict[str, object]) -> tuple[int, dict[str, object]]:
        raw = json.dumps(body).encode("utf-8")
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        try:
            conn.request(
                "POST",
                path,
                body=raw,
                headers={"Content-Type": "application/json", "Content-Length": str(len(raw))},
            )
            resp = conn.getresponse()
            data = json.loads(resp.read().decode("utf-8"))
            return resp.status, data
        finally:
            conn.close()

    def _get_json(self, port: int, path: str) -> tuple[int, object]:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        try:
            conn.request("GET", path)
            resp = conn.getresponse()
            data = json.loads(resp.read().decode("utf-8"))
            return resp.status, data
        finally:
            conn.close()

    def test_legacy_config_migration_and_scan_library_exclusions(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root_movies = os.path.join(tmpdir, "Movies")
            sub_keep = os.path.join(root_movies, "Action")
            sub_hide = os.path.join(root_movies, "Junk_subtitles")
            sub_hide_nested = os.path.join(sub_hide, "audio_chunks")
            root_videos = os.path.join(tmpdir, "Videos")
            for d in (sub_keep, sub_hide_nested, root_videos):
                os.makedirs(d)

            keep_mp4 = os.path.join(sub_keep, "hero.mp4")
            hide_mp3 = os.path.join(sub_hide_nested, "chunk1.mp3")
            vid_mp4 = os.path.join(root_videos, "screen.mp4")
            for p in (keep_mp4, hide_mp3, vid_mp4):
                with open(p, "wb") as fh:
                    fh.write(b"data")

            cfg_path = os.path.join(tmpdir, "folders.json")
            with open(cfg_path, "w", encoding="utf-8") as fh:
                json.dump([root_movies, root_videos], fh)

            cfg = hs.load_library_config(cfg_path)
            self.assertEqual(cfg["version"], 2)
            self.assertTrue(cfg["allow_pc_browse"])
            self.assertEqual(len(cfg["folders"]), 2)
            self.assertEqual(hs.load_folders_config(cfg_path), [os.path.abspath(root_movies), os.path.abspath(root_videos)])

            cfg["folders"][0]["excluded"] = [sub_hide]
            cfg["folders"][1]["enabled"] = False
            hs.save_library_config(cfg_path, cfg)

            reloaded = hs.load_library_config(cfg_path)
            self.assertEqual(hs.load_folders_config(cfg_path), [os.path.abspath(root_movies)])
            scanned = hs.scan_library(reloaded["folders"])
            self.assertEqual([it["name"] for it in scanned], ["hero.mp4"])

    def test_browse_confined_when_allow_pc_browse_false(self) -> None:
        from urllib.parse import quote

        with tempfile.TemporaryDirectory() as tmpdir:
            shared = os.path.join(tmpdir, "Shared")
            sub = os.path.join(shared, "Series")
            outside = os.path.join(tmpdir, "Outside")
            os.makedirs(sub)
            os.makedirs(outside)
            with open(os.path.join(sub, "ep1.mp4"), "wb") as fh:
                fh.write(b"v1")
            outside_mp4 = os.path.join(outside, "private.mp4")
            with open(outside_mp4, "wb") as fh:
                fh.write(b"secret")

            srv = hs.MediaServer(
                roots=[shared],
                host="127.0.0.1",
                port=0,
                allow_pc_browse=False,
                browse_roots=[tmpdir],
            )
            srv.start_background()
            try:
                status, home = self._get_json(srv.server_port, "/api/browse")
                self.assertEqual(status, 200)
                assert isinstance(home, dict)
                self.assertEqual(home["mode"], "home")
                self.assertFalse(home["allow_pc_browse"])
                self.assertEqual(home["drives"], [])
                self.assertEqual(len(home["folders"]), 1)

                status, sub_dir = self._get_json(srv.server_port, f"/api/browse?path={quote(sub, safe='')}")
                self.assertEqual(status, 200)
                assert isinstance(sub_dir, dict)
                self.assertEqual([it["name"] for it in sub_dir["items"]], ["ep1.mp4"])

                status, _ = self._get_json(srv.server_port, f"/api/browse?path={quote(outside, safe='')}")
                self.assertEqual(status, 403)

                traversal = os.path.join(shared, "..", "Outside")
                status, _ = self._get_json(srv.server_port, f"/api/browse?path={quote(traversal, safe='')}")
                self.assertEqual(status, 404)

                status, _ = self._post_json(srv.server_port, "/api/folders/add", {"path": outside})
                self.assertEqual(status, 403)
            finally:
                srv.stop()

    def test_browse_and_folder_mutations_when_allow_pc_browse_true(self) -> None:
        from urllib.parse import quote

        with tempfile.TemporaryDirectory() as tmpdir:
            shared = os.path.join(tmpdir, "Shared")
            unshared = os.path.join(tmpdir, "UnsharedDriveFolder")
            nested = os.path.join(unshared, "Sub")
            os.makedirs(shared)
            os.makedirs(nested)

            shared_mp4 = os.path.join(shared, "s.mp4")
            unshared_mkv = os.path.join(nested, "Movie.mkv")
            unshared_srt = os.path.join(nested, "Movie.th.srt")
            secret_txt = os.path.join(nested, "notes.txt")
            for p, data in (
                (shared_mp4, b"shared"),
                (unshared_mkv, b"MKVDATA"),
                (unshared_srt, b"1\n00:00:01,000 --> 00:00:02,000\nHi\n"),
                (secret_txt, b"secret"),
            ):
                with open(p, "wb") as fh:
                    fh.write(data)

            cfg_path = os.path.join(tmpdir, "folders.json")
            hs.save_library_config(cfg_path, {"version": 2, "allow_pc_browse": True, "folders": [{"path": shared, "enabled": True, "excluded": []}]})
            callback_calls: list[int] = []

            srv = hs.MediaServer(
                folder_entries=[{"path": shared, "enabled": True, "excluded": []}],
                host="127.0.0.1",
                port=0,
                allow_pc_browse=True,
                config_path=cfg_path,
                browse_roots=[tmpdir],
                on_config_changed=lambda: callback_calls.append(1),
            )
            srv.start_background()
            try:
                status, home = self._get_json(srv.server_port, "/api/browse")
                self.assertEqual(status, 200)
                assert isinstance(home, dict)
                self.assertTrue(home["allow_pc_browse"])
                self.assertEqual(len(home["drives"]), 1)

                status, dir_data = self._get_json(srv.server_port, f"/api/browse?path={quote(nested, safe='')}")
                self.assertEqual(status, 200)
                assert isinstance(dir_data, dict)
                self.assertFalse(dir_data["isShared"])
                self.assertEqual(len(dir_data["items"]), 1)
                self.assertEqual(dir_data["items"][0]["name"], "Movie.mkv")
                self.assertEqual(len(dir_data["items"][0]["subs"]), 1)

                # Can stream and fetch subtitle for browsed media, but NOT .txt or traversal
                conn = http.client.HTTPConnection("127.0.0.1", srv.server_port, timeout=5)
                try:
                    conn.request("GET", f"/stream?path={quote(unshared_mkv, safe='')}")
                    resp = conn.getresponse()
                    self.assertEqual(resp.status, 200)
                    self.assertEqual(resp.read(), b"MKVDATA")

                    conn.request("GET", f"/stream?path={quote(secret_txt, safe='')}")
                    resp2 = conn.getresponse()
                    resp2.read()
                    self.assertEqual(resp2.status, 404)

                    bad_trav = os.path.join(nested, "..", "Sub", "Movie.mkv")
                    conn.request("GET", f"/stream?path={quote(bad_trav, safe='')}")
                    resp3 = conn.getresponse()
                    resp3.read()
                    self.assertEqual(resp3.status, 404)
                finally:
                    conn.close()

                # Add unshared root, exclude nested, toggle shared off, then remove
                status, res_add = self._post_json(srv.server_port, "/api/folders/add", {"path": unshared, "enabled": True})
                self.assertEqual(status, 200)
                self.assertEqual(len(res_add["folders"]), 2)

                status, _ = self._post_json(
                    srv.server_port,
                    "/api/folders/exclude",
                    {"root": unshared, "path": nested, "excluded": True},
                )
                self.assertEqual(status, 200)

                status, _ = self._post_json(
                    srv.server_port,
                    "/api/folders/toggle",
                    {"path": shared, "enabled": False},
                )
                self.assertEqual(status, 200)

                status, list_items = self._get_json(srv.server_port, "/api/list")
                self.assertEqual(status, 200)
                self.assertEqual(list_items, [])

                status, _ = self._post_json(
                    srv.server_port,
                    "/api/folders/exclude",
                    {"root": unshared, "path": nested, "excluded": False},
                )
                self.assertEqual(status, 200)
                status, list_items = self._get_json(srv.server_port, "/api/list")
                self.assertEqual(status, 200)
                assert isinstance(list_items, list)
                self.assertEqual([it["name"] for it in list_items], ["Movie.mkv"])

                status, res_rm = self._post_json(srv.server_port, "/api/folders/remove", {"path": unshared})
                self.assertEqual(status, 200)
                self.assertEqual(len(res_rm["folders"]), 1)
                self.assertGreaterEqual(len(callback_calls), 4)

                # Config persisted to disk
                persisted = hs.load_library_config(cfg_path)
                self.assertEqual(len(persisted["folders"]), 1)
                self.assertFalse(persisted["folders"][0]["enabled"])
            finally:
                srv.stop()

    def test_autostart_cli_flag_accepted(self) -> None:
        with mock.patch.object(hs, "launch_gui", return_value=0) as gui_mock:
            rc = hs.main(["--autostart", "--port", "9999"])
            self.assertEqual(rc, 0)
            gui_mock.assert_called_once()
            self.assertTrue(gui_mock.call_args.kwargs.get("autostart"))
            self.assertEqual(gui_mock.call_args.kwargs.get("port"), 9999)


if __name__ == "__main__":
    unittest.main()
