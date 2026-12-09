"""学术PPT子应用测试：规格校验、API 端点（隔离数据目录 + LLM mock）、备份分类。

运行（PM_DATA_DIR 隔离真实数据）：
    set PM_DATA_DIR=<临时目录>
    backend\\.venv\\Scripts\\python.exe -m unittest backend.tests.test_ppt_api -v
"""
import os
import tempfile
import unittest
import asyncio
import json
from urllib.parse import unquote
from unittest.mock import patch, AsyncMock
from pathlib import Path

if not os.environ.get("PM_DATA_DIR"):
    os.environ["PM_DATA_DIR"] = tempfile.mkdtemp(prefix="pm-ppt-test-")

from fastapi import HTTPException
from fastapi.testclient import TestClient

from backend.main import app
app.state.allow_legacy_test_access = True
from backend.api import ppt as ppt_api
from backend.pptgen import pipeline
from backend.pptgen.spec import (
    DeckSpec, Outline, OutlineSlide, validate_deck_spec, scan_forbidden_text,
    outline_from_llm, SCENARIOS,
)


def _client() -> TestClient:
    return TestClient(app, raise_server_exceptions=False)


class SpecTests(unittest.TestCase):
    """规格模型与校验。"""

    def test_unknown_layout_falls_back_to_bullets(self):
        s = OutlineSlide(layout="no-such-layout")
        self.assertEqual(s.layout, "bullets")

    def test_figure_layout_without_figure_downgrades(self):
        spec = DeckSpec(scenario="literature", qa_profile="group-meeting",
                        slides=[{"layout": "figureLeft", "title": "图页", "bullets": ["a"]}])
        warns = validate_deck_spec(spec)
        self.assertTrue(any("降级" in w for w in warns))
        self.assertEqual(spec.slides[0].layout, "bullets")

    def test_bullets_truncated(self):
        slides = [{"layout": "bullets", "title": f"p{i}", "bullets": [f"条{j}" for j in range(9)]}
                  for i in range(3)]
        spec = DeckSpec(scenario="literature", qa_profile="group-meeting", slides=slides)
        warns = validate_deck_spec(spec)
        self.assertTrue(any("截断" in w for w in warns))
        self.assertEqual(len(spec.slides[0].bullets), 6)

    def test_forbidden_text_scan(self):
        spec = DeckSpec(scenario="literature", qa_profile="group-meeting",
                        slides=[{"layout": "bullets", "title": "干净的标题",
                                 "bullets": ["正常内容"]},
                                {"layout": "bullets", "title": "本页重点",
                                 "bullets": ["作为AI生成"]}])
        warns = scan_forbidden_text(spec)
        self.assertEqual(len(warns), 2)

    def test_outline_from_llm_tolerant(self):
        raw = {"title": "T", "sections": ["背景"], "slides": [
            {"title": "s1", "layout": "cards3", "section": "背景", "core": "c"},
            {"title": "s2", "layout": "bogus", "section": "不存在", "core": ""},
            "垃圾数据",
        ]}
        o = outline_from_llm(raw, "literature", "short")
        self.assertEqual(o.scenario, "literature")
        self.assertEqual(len(o.slides), 2)
        self.assertEqual(o.slides[1].layout, "bullets")
        self.assertEqual(o.slides[1].section, "")  # 未登记章节被清理


class BuildSpecTests(unittest.TestCase):
    """大纲 → 渲染规格的框架页插入。"""

    def _outline(self) -> Outline:
        return Outline(
            scenario="progress", page_target="short",
            title="研究进展汇报", sections=["进展总览", "关键结果", "下一步计划"],
            slides=[
                OutlineSlide(title="本月完成", layout="bullets", section="进展总览", core="完成了X"),
                OutlineSlide(title="对比实验", layout="twoCol", section="关键结果", core="A优于B"),
                OutlineSlide(title="结论", layout="conclusion", section="关键结果", core="结论"),
            ],
        ).normalized()

    def test_framework_pages_inserted(self):
        spec = pipeline._build_spec(self._outline(), "group-meeting")
        layouts = [s.layout for s in spec.slides]
        self.assertEqual(layouts[0], "cover")
        self.assertIn("agenda", layouts)
        self.assertEqual(layouts[-1], "closing")
        # 只有承载 ≥2 页内容的章节插入 section 过渡页（进展总览=1页不插，关键结果=2页插）
        self.assertEqual(layouts.count("section"), 0)  # short reports avoid excessive divider slides
        # 内容页 kicker 带中文序号
        body = [s for s in spec.slides if s.layout not in
                {"cover", "agenda", "section", "closing"}]
        self.assertTrue(all(s.kicker.startswith(("一、", "二、", "三、")) for s in body))

    def test_scenario_profiles(self):
        self.assertEqual(SCENARIOS["defense"].qa_profile, "defense")
        self.assertEqual(SCENARIOS["general"].qa_profile, "classroom")


class ApiTests(unittest.TestCase):
    """API 端点（TestClient + 隔离数据目录）。"""

    def setUp(self):
        self.client = _client()

    def test_health_and_presets(self):
        self.assertEqual(self.client.get("/health").json()["status"], "ok")
        presets = self.client.get("/api/ppt/presets").json()
        self.assertEqual(len(presets["scenarios"]), 5)
        self.assertEqual(len(presets["layouts"]), len(
            {"bullets", "twoCol", "cards3", "flow", "table", "figureLeft",
             "figureRight", "figureTop", "quote", "conclusion", "chart", "diagram", "illustration"}))

    def test_upload_and_bad_type(self):
        r = self.client.post("/api/ppt/upload",
                             files={"files": ("a.txt", "Hello World 内容".encode("utf-8"), "text/plain")})
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertEqual(data["files"][0]["chars"], len("Hello World 内容"))
        bad = self.client.post("/api/ppt/upload",
                               files={"files": ("v.exe", b"MZ", "application/x-msdownload")})
        self.assertEqual(bad.status_code, 400)
        self.assertTrue((Path(os.environ["PM_DATA_DIR"]) / "presentations" / "_uploads").exists())

    def test_outline_requires_llm(self):
        r = self.client.post("/api/ppt/outline", json={
            "scenario": "literature", "page_target": "short", "title_hint": "测试"})
        self.assertEqual(r.status_code, 400)  # 未配置 LLM

    def test_outline_with_mock_llm(self):
        fake_outline = {"title": "模型另取的标题", "subtitle": "出处",
                        "sections": ["背景"], "slides": [
                            {"title": "页1", "layout": "bullets", "section": "背景", "core": "核心"}]}
        from backend.config import config as _config
        from backend.llm.client import llm_client as _llm
        upload = self.client.post('/api/ppt/upload', files={
            'files': ('paper.md', ('测试论文内容，仅用于验证大纲请求。' * 30).encode('utf-8'), 'text/markdown')}).json()
        with patch.object(_config, "get_llm_cfg",
                          return_value={"base_url": "http://x", "api_key": "k", "model": "m"}), \
             patch.object(_llm, "chat", new=AsyncMock(return_value=json.dumps(fake_outline))):
            r = self.client.post("/api/ppt/outline", json={
                "scenario": "literature", "page_target": "short",
                "title_hint": "测试汇报", "user_note": "重点讲结果", "upload_id": upload['upload_id']})
        self.assertEqual(r.status_code, 200, r.text)
        data = r.json()
        self.assertTrue(data["outline_id"])
        self.assertEqual(data["outline"]["title"], "测试汇报")
        # 草稿落盘
        draft = json.loads((Path(os.environ["PM_DATA_DIR"]) / "presentations" / "_drafts" /
                            f"{data['outline_id']}.json").read_text(encoding="utf-8"))
        self.assertEqual(draft["memories_text"], "（无）")

    def test_generate_with_bad_draft_404(self):
        r = self.client.post("/api/ppt/generate", json={
            "outline_id": "0" * 12, "outline": {"scenario": "literature", "slides": []}})
        self.assertEqual(r.status_code, 404)

    def test_file_whitelist(self):
        r = self.client.get("/api/ppt/file/whatever123/deck.pptx")
        self.assertEqual(r.status_code, 404)  # 作品不存在（先于白名单，但路径合法）
        r = self.client.get("/api/ppt/file/whatever123/..%2F..%2Fsettings.json")
        self.assertIn(r.status_code, (400, 404))

    def test_ppt_download_uses_report_title_and_keeps_internal_path(self):
        pdir = Path(os.environ["PM_DATA_DIR"]) / "presentations" / "ppt-filename-test"
        pdir.mkdir(parents=True, exist_ok=True)
        self.addCleanup(pdir.rmdir)
        for name in ('deck.pptx', 'meta.json'):
            self.addCleanup((pdir / name).unlink, missing_ok=True)
        (pdir / "deck.pptx").write_bytes(b"PK-test")
        for title, expected in [("SAR研究进展", "SAR研究进展.pptx"),
                                ('  研究:方法/结果?  ', '研究_方法_结果_.pptx'),
                                ('CON', '汇报-CON.pptx'), ('实验.pptx', '实验.pptx'),
                                ('... ', '学术汇报.pptx')]:
            with self.subTest(title=title):
                (pdir / "meta.json").write_text(json.dumps({"title": title}), encoding="utf-8")
                response = self.client.get('/api/ppt/file/ppt-filename-test/deck.pptx')
                self.assertEqual(response.status_code, 200)
                header = unquote(response.headers['content-disposition'])
                self.assertIn(expected, header)
                self.assertEqual(response.content, b"PK-test")

    def test_download_title_fallback_and_other_artifacts(self):
        pdir = Path(os.environ["PM_DATA_DIR"]) / "presentations" / "ppt-filename-fallback"
        pdir.mkdir(parents=True, exist_ok=True)
        self.addCleanup(pdir.rmdir)
        for name in ('deck.pptx', 'montage.png', 'outline.json'):
            self.addCleanup((pdir / name).unlink, missing_ok=True)
        (pdir / "deck.pptx").write_bytes(b"PK-test")
        (pdir / "montage.png").write_bytes(b"PNG-test")
        for outline, expected in [({}, '学术汇报.pptx'), ({'title': '自动生成标题'}, '自动生成标题.pptx')]:
            (pdir / "outline.json").write_text(json.dumps(outline), encoding='utf-8')
            response = self.client.get('/api/ppt/file/ppt-filename-fallback/deck.pptx')
            self.assertIn(expected, unquote(response.headers['content-disposition']))
        self.assertIn('montage.png', self.client.get('/api/ppt/file/ppt-filename-fallback/montage.png').headers['content-disposition'])

    def test_download_filename_limits_and_header_safety(self):
        name = ppt_api._ppt_download_name('报告\r\n"/\\:<>|?*' + '研究' * 100)
        self.assertLessEqual(len(name), 85)
        self.assertNotRegex(name, r'[<>:"/\\|?*\x00-\x1f\x7f]')
        self.assertTrue(name.endswith('.pptx'))

    def test_status_unknown_pid_404(self):
        r = self.client.get("/api/ppt/status/nonexistent")
        self.assertEqual(r.status_code, 404)


class BackupCategoryTests(unittest.TestCase):
    """presentations 备份分类的导出/导入。"""

    def setUp(self):
        self.client = _client()
        self.pdir = Path(os.environ["PM_DATA_DIR"]) / "presentations" / "ppt-test0001"
        (self.pdir / "previews").mkdir(parents=True, exist_ok=True)
        (self.pdir / "meta.json").write_text(json.dumps(
            {"id": "ppt-test0001", "title": "备份测试", "status": "done"}, ensure_ascii=False),
            encoding="utf-8")
        (self.pdir / "deck.pptx").write_bytes(b"PK\x03\x04-fake")
        (self.pdir / "previews" / "page-01.png").write_bytes(b"PNG")

    def test_source_info_counts(self):
        r = self.client.get("/api/backup/source-info").json()
        self.assertGreaterEqual(r.get("presentation_count", 0), 1)

    def test_export_and_preview_and_import(self):
        r = self.client.post("/api/backup/export", json={
            "categories": ["presentations"], "password": "", "archive_format": "compatible"})
        self.assertEqual(r.status_code, 200, r.text)
        data = r.content
        # 预览
        import io
        prev = self.client.post("/api/backup/preview",
                                files={"file": ("b.zip", data, "application/zip")}).json()
        cats = {c["key"]: c for c in prev["categories"]}
        self.assertIn("presentations", cats)
        self.assertEqual(cats["presentations"]["items"], 1)
        # 导入（merge，删除目标后重导入）
        target = Path(os.environ["PM_DATA_DIR"]) / "presentations" / "ppt-test0002"
        import shutil
        shutil.rmtree(target, ignore_errors=True)
        import re as _re
        zdata = data.replace(b"ppt-test0001", b"ppt-test0002")
        r2 = self.client.post("/api/backup/import",
                              files={"file": ("b.zip", zdata, "application/zip")},
                              data={"mode": "merge", "categories": '["presentations"]',
                                    "password": ""})
        self.assertEqual(r2.status_code, 200, r2.text)
        self.assertGreaterEqual(r2.json()["imported"]["presentations"], 1)
        self.assertTrue((target / "meta.json").exists())


if __name__ == "__main__":
    unittest.main()
