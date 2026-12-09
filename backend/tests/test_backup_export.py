"""使用临时附件验证分块进度、AES 快速打包和取消后的清理。"""
from __future__ import annotations

import asyncio
import io
import os
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from backend import memory  # 与应用启动一样，先初始化记忆层。
from backend.api import backup


class BackupExportTests(unittest.TestCase):
    def test_legacy_download_has_length_and_large_binary_chunks(self):
        payload = (b"z" * 255 + b"\n") * 9000
        def write(req, output):
            output.write(payload)
        async def download():
            response = await backup.backup_export(backup.ExportRequest(categories=["memory"]))
            chunks = [chunk async for chunk in response.body_iterator]
            return response, chunks
        with patch.object(backup, "_write_export", side_effect=write):
            response, chunks = asyncio.run(download())
        self.assertEqual(int(response.headers["content-length"]), len(payload))
        self.assertEqual(b"".join(chunks), payload)
        self.assertEqual(len(chunks), 3)

    def test_media_is_stored_but_still_aes_encrypted_with_chunk_progress(self):
        with tempfile.TemporaryDirectory() as folder:
            media = Path(folder) / "sample.mp4"
            payload = os.urandom(3 * 1024**2 + 17)
            media.write_bytes(payload)
            entries = [("memory/attachments/sample.mp4", media), ("manifest.json", b'{"categories": ["memory"]}')]
            updates = []
            output = io.BytesIO()
            with patch.object(backup, "_export_entries", return_value=entries):
                backup._write_export(backup.ExportRequest(categories=["memory"], password="test-password"),
                                     output, lambda **update: updates.append(update))
            with backup._open_for_read(output.getvalue(), "test-password") as archive:
                info = archive.getinfo(entries[0][0])
                self.assertEqual(info.compress_type, zipfile.ZIP_STORED)
                self.assertTrue(info.flag_bits & 1)
                self.assertEqual(archive.read(info), payload)
            done = [u["done"] for u in updates if "done" in u]
            self.assertTrue(any(0 < n < len(payload) for n in done))
            self.assertEqual(done[-1], len(payload) + len(entries[1][1]))
            self.assertEqual(updates[-1]["phase"], "finalizing")
            self.assertTrue(any(u.get("files_done") == 2 for u in updates))

    def test_zip64_header_handles_large_attachment_even_with_encryption(self):
        with tempfile.TemporaryDirectory() as folder:
            media = Path(folder) / "large.mp4"
            media.write_bytes(b"small fixture standing in for a large file")
            stat = media.stat()
            large_stat = os.stat_result((stat.st_mode, stat.st_ino, stat.st_dev, stat.st_nlink,
                                        stat.st_uid, stat.st_gid, 3 * 1024**3,
                                        stat.st_atime, stat.st_mtime, stat.st_ctime))
            output = io.BytesIO()
            with patch.object(backup, "_export_entries", return_value=[("large.mp4", media)]), \
                    patch.object(Path, "stat", return_value=large_stat):
                backup._write_export(backup.ExportRequest(categories=["memory"], password="test-password"), output)
            with backup._open_for_read(output.getvalue(), "test-password") as archive:
                self.assertEqual(archive.read("large.mp4"), media.read_bytes())
                extra_offset = 30 + len("large.mp4")
                self.assertEqual(output.getvalue()[extra_offset:extra_offset + 4], b"\x01\x00\x10\x00")

    def test_cancel_during_scan_cleans_partial_zip(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "partial.zip"
            job = backup.ExportJob(path=target, filename="backup.zip")
            def scanning(*args):
                progress = args[-1]
                progress(phase="scanning", stage="scanning", scanned_files=2)
                job.cancel_requested.set()
                progress(phase="scanning", stage="scanning", scanned_files=3)
            with patch.object(backup, "_export_entries", side_effect=scanning):
                backup._run_export_job(job, backup.ExportRequest(categories=["memory"]))
            self.assertEqual(job.state, "cancelled")
            self.assertEqual(job.scanned_files, 2)
            self.assertFalse(target.exists())

    def test_cancel_during_file_write_cleans_partial_zip(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "partial.zip"
            job = backup.ExportJob(path=target, filename="backup.zip")
            requested = threading.Event()
            class SlowOutput:
                def __init__(self):
                    self.buffer = io.BytesIO()
                def __enter__(self): return self
                def __exit__(self, *args): return False
                def write(self, chunk):
                    if len(chunk) >= 1024**2:
                        job.cancel_requested.set()
                        requested.set()
                    return self.buffer.write(chunk)
                def __getattr__(self, name): return getattr(self.buffer, name)
            entries = [("video.mp4", b"x" * 4 * 1024**2)]
            with patch.object(backup, "_export_entries", return_value=entries), \
                    patch.object(Path, "open", return_value=SlowOutput()):
                backup._run_export_job(job, backup.ExportRequest(categories=["memory"]))
            self.assertTrue(requested.is_set())
            self.assertEqual(job.state, "cancelled")
            self.assertLess(job.done, job.total)
            self.assertFalse(target.exists())

    def test_status_reports_scan_counts_bytes_speed_and_cancellation(self):
        with tempfile.TemporaryDirectory() as folder:
            now = backup.time.monotonic()
            job = backup.ExportJob(path=Path(folder) / "partial.zip", filename="backup.zip",
                                   state="running", phase="packing", done=2 * 1024**2,
                                   total=4 * 1024**2, file_index=2, total_files=3)
            job.samples.append((now - 2, 0))
            with patch.dict(backup._export_jobs, {"fixture": job}, clear=True):
                status = asyncio.run(backup.backup_export_status("fixture"))
                self.assertEqual(status["percent"], 50)
                self.assertGreater(status["speed_bytes_per_second"], 0)
                self.assertGreater(status["eta_seconds"], 0)
                self.assertEqual(status["total_files"], 3)
                result = asyncio.run(backup.backup_export_cancel("fixture"))
                self.assertTrue(result["cancel_requested"])
                self.assertTrue(job.cancel_requested.is_set())
