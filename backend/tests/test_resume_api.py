"""AI 简历接口测试：数据持久化、记忆初稿映射、备份第五类、AI 代理 SSE 契约。

运行（必须先隔离数据目录，禁止触碰真实 backend/data）：
    set PM_DATA_DIR=<临时目录>
    backend\\.venv\\Scripts\\python.exe -m unittest backend.tests.test_resume_api -v
"""
from __future__ import annotations

import asyncio
import functools
import io
import json
import os
import shutil
import tempfile
import unittest
from unittest.mock import patch

if not os.environ.get("PM_DATA_DIR"):
    os.environ["PM_DATA_DIR"] = tempfile.mkdtemp(prefix="pm-resume-test-")

from backend import memory  # 与应用启动一样，先初始化记忆层（也固定 backend 包导入顺序）。  # noqa: E402,F401
from backend.api import backup, resume  # noqa: E402
from backend.api.resume import AIChatRequest, ResumeDataIn  # noqa: E402
from backend.config import DATA_DIR  # noqa: E402
from backend.memory.schema import MemoryItem  # noqa: E402


def _item(text: str, category: str, title: str | None = None,
          event_time: str = "", summary: str | None = None) -> MemoryItem:
    md = {"title": title} if title else {}
    return MemoryItem(memory_type="semantic", storage_tier="long", text=text,
                      summary=summary, metadata=md, category=category,
                      event_time=event_time)


def _wipe_resume_storage():
    """清空多简历目录与旧版单文件（测试用，PM_DATA_DIR 已隔离）。"""
    import shutil
    d = resume._resumes_dir()
    if d.exists():
        shutil.rmtree(d)
    for name in ("resume_data.json", "resume_data.json.migrated"):
        p = DATA_DIR / name
        if p.exists():
            p.unlink()


class ResumeDataTests(unittest.TestCase):
    def tearDown(self):
        _wipe_resume_storage()

    def test_data_roundtrip(self):
        payload = {"personalInfo": {"name": "张三"}, "projects": [], "sectionOrder": []}
        result = asyncio.run(resume.put_resume_data(ResumeDataIn(data=payload)))
        self.assertTrue(result["ok"])
        rid = result["id"]
        got = asyncio.run(resume.get_resume_data())
        self.assertEqual(got["data"], payload)
        self.assertEqual(got["id"], rid)
        self.assertEqual(got["name"], "未命名简历")
        self.assertIsNotNone(got["updated_at"])
        # 原子写不留临时文件
        self.assertFalse(resume._resume_file(rid).with_suffix(".json.tmp").exists())

    def test_get_auto_creates_default(self):
        got = asyncio.run(resume.get_resume_data())
        self.assertEqual(got["data"], {})
        self.assertEqual(len(got["resumes"]), 1)

    def test_rejects_oversized_payload(self):
        from fastapi import HTTPException
        big = {"x": "字" * (resume._MAX_RESUME_BYTES // 1)}
        with self.assertRaises(HTTPException) as ctx:
            asyncio.run(resume.put_resume_data(ResumeDataIn(data=big)))
        self.assertEqual(ctx.exception.status_code, 413)


class MultiResumeCrudTests(unittest.TestCase):
    def tearDown(self):
        _wipe_resume_storage()

    def test_create_rename_switch_delete(self):
        r1 = asyncio.run(resume.create_resume(resume.ResumeCreateIn(name="工程线")))
        r2 = asyncio.run(resume.create_resume(resume.ResumeCreateIn(name="算法线")))
        self.assertNotEqual(r1["id"], r2["id"])
        # 分别写入不同数据
        asyncio.run(resume.put_resume_data(ResumeDataIn(id=r1["id"], data={"summary": "工程"})))
        asyncio.run(resume.put_resume_data(ResumeDataIn(id=r2["id"], data={"summary": "算法"})))
        g1 = asyncio.run(resume.get_resume_data(r1["id"]))
        g2 = asyncio.run(resume.get_resume_data(r2["id"]))
        self.assertEqual(g1["data"]["summary"], "工程")
        self.assertEqual(g2["data"]["summary"], "算法")
        # 改名
        asyncio.run(resume.rename_resume(resume.ResumeRenameIn(id=r1["id"], name="Agent开发线")))
        items = asyncio.run(resume.list_resumes())["resumes"]
        by_id = {x["id"]: x["name"] for x in items}
        self.assertEqual(by_id[r1["id"]], "Agent开发线")
        self.assertEqual(by_id[r2["id"]], "算法线")
        # 删除 + 删最后一份拒绝
        asyncio.run(resume.delete_resume(r2["id"]))
        from fastapi import HTTPException
        with self.assertRaises(HTTPException) as ctx:
            asyncio.run(resume.delete_resume(r1["id"]))
        self.assertEqual(ctx.exception.status_code, 400)

    def test_put_unknown_id_404(self):
        from fastapi import HTTPException
        with self.assertRaises(HTTPException) as ctx:
            asyncio.run(resume.put_resume_data(ResumeDataIn(id="r-nothing", data={})))
        self.assertEqual(ctx.exception.status_code, 404)

    def test_legacy_migration(self):
        # 旧单文件存在 + resumes 目录为空 → 访问时自动迁移
        (DATA_DIR / "resume_data.json").write_text(
            json.dumps({"personalInfo": {"name": "旧数据"}}, ensure_ascii=False), encoding="utf-8")
        got = asyncio.run(resume.get_resume_data())
        self.assertEqual(got["data"]["personalInfo"]["name"], "旧数据")
        self.assertEqual(got["name"], "我的简历")
        self.assertFalse((DATA_DIR / "resume_data.json").exists())
        self.assertTrue((DATA_DIR / "resume_data.json.migrated").exists())
        # 已迁移后不再重复迁移
        asyncio.run(resume.create_resume(resume.ResumeCreateIn(name="第二份")))
        (DATA_DIR / "resume_data.json").write_text("{}", encoding="utf-8")
        asyncio.run(resume.get_resume_data())
        self.assertTrue((DATA_DIR / "resume_data.json").exists())  # 未被迁移


class MemoryDraftTests(unittest.TestCase):
    def setUp(self):
        from backend.memory import semantic_memory
        self._backup_items = list(semantic_memory._items)
        semantic_memory._items = [
            _item("姓名: 张三", "info"),
            _item("学校: 记忆大学", "info"),
            _item("学历: 本科", "info"),
            _item("邮箱: z@test.com", "info"),
            _item("做了一个 AI 记忆助手", "project", title="AI记忆助手",
                  event_time="2024-2025", summary="本地记忆系统"),
            _item("国家奖学金", "honor", title="国家奖学金", event_time="2024年6月"),
            _item("在某某公司实习，负责后端开发", "work", title="某某公司",
                  event_time="2023.7-2023.9"),
            _item("Python、SQL、PyTorch", "skill", title="编程技能"),
            _item("喜欢深夜写代码", "preference"),
        ]

    def tearDown(self):
        from backend.memory import semantic_memory
        semantic_memory._items = self._backup_items

    def test_draft_maps_categories(self):
        j = asyncio.run(resume.memory_draft())
        d = j["draft"]
        self.assertEqual(d["personalInfo"]["name"], "张三")
        self.assertEqual(d["personalInfo"]["email"], "z@test.com")
        self.assertEqual(len(d["education"]), 1)
        self.assertEqual(d["education"][0]["school"], "记忆大学")
        self.assertEqual(d["education"][0]["degree"], "本科")
        self.assertEqual(d["projects"], [])
        self.assertEqual(len(d['pendingProjects']), 1)
        self.assertEqual(d['pendingProjects'][0]["projectName"], "AI记忆助手")
        self.assertEqual(d['pendingProjects'][0]["startDate"], "2024")
        self.assertEqual(d['pendingProjects'][0]["endDate"], "2025")
        self.assertEqual(d['pendingProjects'][0]["briefIntroduction"], "本地记忆系统")
        self.assertTrue(d['pendingProjects'][0]['missing'])
        self.assertEqual(d["honors"][0]["honorName"], "国家奖学金")
        self.assertEqual(d["honors"][0]["date"], "2024年6月")
        self.assertEqual(d["workExperience"][0]["company"], "某某公司")
        self.assertEqual(d["workExperience"][0]["startDate"], "2023")
        self.assertEqual(len(d["skills"]), 3)
        self.assertEqual([s["skillName"] for s in d["skills"]],
                         ["Python", "SQL", "PyTorch"])
        self.assertEqual(j["counts"]["preference"] if "preference" in j["counts"] else 0, 0)
        self.assertEqual(j["counts"]["project"], 1)


class BackupResumesTests(unittest.TestCase):
    def tearDown(self):
        _wipe_resume_storage()

    def test_export_entries_include_resumes(self):
        asyncio.run(resume.put_resume_data(ResumeDataIn(data={"personalInfo": {"name": "李四"}})))
        entries = backup._export_entries(["resumes"], "")
        names = [name for name, _ in entries]
        resume_entries = [n for n in names if n.startswith("resumes/resumes/")]
        self.assertEqual(len(resume_entries), 1)
        self.assertTrue(resume_entries[0].endswith(".json"))
        manifest = json.loads(dict(entries)["manifest.json"])
        self.assertEqual(manifest["counts"]["resumes"], {"items": 1, "templates": 0})

    def test_export_empty_resumes_has_no_files(self):
        entries = backup._export_entries(["resumes"], "")
        self.assertNotIn("resumes/resume_data.json", [name for name, _ in entries])
        self.assertEqual([n for n, _ in entries if n.startswith("resumes/resumes/")], [])

    def test_import_new_format_and_legacy(self):
        # 新格式：一份简历，合并模式恢复到空目录
        r1 = asyncio.run(resume.create_resume(resume.ResumeCreateIn(name="工程线")))
        asyncio.run(resume.put_resume_data(ResumeDataIn(id=r1["id"], data={"summary": "工程"})))
        entries = dict(backup._export_entries(["resumes"], ""))
        # 先物化字节（导出条目可能是惰性 Path，清目录后无法再读）
        resume_payload = {k: (v.read_bytes() if hasattr(v, "read_bytes") else v)
                          for k, v in entries.items() if k.startswith("resumes/resumes/")}
        _wipe_resume_storage()
        buf = io.BytesIO()
        with _zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("manifest.json", json.dumps({"categories": ["resumes"], "counts": {}}))
            for k, v in resume_payload.items():
                zf.writestr(k, v)
        import fastapi
        upload = fastapi.UploadFile(file=io.BytesIO(buf.getvalue()))

        async def do_import(mode, up):
            return await backup.backup_import(file=up, password="", mode=mode,
                                              categories='["resumes"]')
        res1 = asyncio.run(do_import("merge", upload))
        self.assertEqual(res1["imported"]["resumes"]["added"], 1)
        self.assertEqual(len(asyncio.run(resume.list_resumes())["resumes"]), 1)
        g = asyncio.run(resume.get_resume_data(r1["id"]))
        self.assertEqual(g["data"]["summary"], "工程")
        # 旧版单文件条目 → 恢复成新简历「恢复的简历」
        buf2 = io.BytesIO()
        with _zipfile.ZipFile(buf2, "w") as zf:
            zf.writestr("manifest.json", json.dumps({"categories": ["resumes"]}))
            zf.writestr("resumes/resume_data.json",
                        json.dumps({"personalInfo": {"name": "旧版"}}, ensure_ascii=False))
        upload2 = fastapi.UploadFile(file=io.BytesIO(buf2.getvalue()))
        res2 = asyncio.run(do_import("merge", upload2))
        self.assertEqual(res2["imported"]["resumes_legacy"], 1)
        names = {x["name"] for x in asyncio.run(resume.list_resumes())["resumes"]}
        self.assertIn("恢复的简历", names)

    def test_validate_export_accepts_resumes(self):
        cats = backup._validate_export(backup.ExportRequest(categories=["resumes"]))
        self.assertEqual(cats, ["resumes"])


class _FakeResponse:
    status_code = 200

    def __init__(self, chunks):
        self._chunks = chunks

    async def aread(self):
        return b""

    def aiter_bytes(self):
        async def gen():
            for c in self._chunks:
                yield c
        return gen()

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False


class _FakeClient:
    def __init__(self, chunks, **kwargs):
        self._chunks = chunks

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    def stream(self, method, url, headers=None, json=None):
        return _FakeResponse(self._chunks)


class AIChatProxyTests(unittest.TestCase):
    def test_unconfigured_returns_friendly_sse(self):
        async def run():
            resp = await resume.ai_chat(AIChatRequest(messages=[{"role": "user", "content": "hi"}]))
            return "".join([c.decode("utf-8") if isinstance(c, bytes) else c
                            async for c in resp.body_iterator])

        with patch.object(resume.config, "get_llm_cfg", return_value={}):
            text = asyncio.run(run())
        self.assertIn("未配置", text)
        self.assertIn("data: [DONE]", text)

    def test_stream_passthrough(self):
        upstream = [b'data: {"choices":[{"delta":{"content":"\\u4f60"}}]}\n\n',
                    b"data: [DONE]\n\n"]

        async def run():
            resp = await resume.ai_chat(AIChatRequest(messages=[{"role": "user", "content": "hi"}]))
            return "".join([c.decode("utf-8") if isinstance(c, bytes) else c
                            async for c in resp.body_iterator])

        with patch.object(resume.config, "get_llm_cfg",
                          return_value={"base_url": "https://fake/v1", "api_key": "sk-x", "model": "m"}):
            with patch.object(resume.httpx, "AsyncClient", functools.partial(_FakeClient, upstream)):
                text = asyncio.run(run())
        self.assertEqual(text, "".join(c.decode("utf-8") for c in upstream))


if __name__ == "__main__":
    unittest.main()


# ---------------------------------------------------------------------------
# 第二轮：自定义模板库 / Word 导出 / 对话生成模板意图 / 文风改写
# ---------------------------------------------------------------------------
import zipfile as _zipfile  # noqa: E402


class TemplateConfigTests(unittest.TestCase):
    def test_sanitize_defaults_and_clamps(self):
        cfg = resume._sanitize_config({"layout": "DOUBLE", "primary_color": "red",
                                       "font_size": 99, "section_order": ["education", "bad", "projects"]},
                                      "测试模板")
        self.assertEqual(cfg["layout"], "double")          # 大写归一化
        self.assertEqual(cfg["primary_color"], "#2B4C7E")  # 非法颜色回默认
        self.assertEqual(cfg["font_size"], 14)             # 越界回默认
        self.assertEqual(cfg["section_order"], ["education", "projects"])
        self.assertEqual(cfg["name"], "测试模板")

    def test_sanitize_keeps_valid(self):
        cfg = resume._sanitize_config({"layout": "double", "primary_color": "#1A5FB4",
                                       "accent_color": "#E66100", "font_size": 15,
                                       "section_titles": {"projects": "实习项目"},
                                       "sidebar_sections": ["skills", "summary"]}, "x")
        self.assertEqual(cfg["primary_color"], "#1a5fb4")
        self.assertEqual(cfg["accent_color"], "#e66100")
        self.assertEqual(cfg["font_size"], 15)
        self.assertEqual(cfg["section_titles"]["projects"], "实习项目")
        self.assertEqual(cfg["sidebar_sections"], ["skills", "summary"])


class TemplateLibraryTests(unittest.TestCase):
    def tearDown(self):
        d = resume._templates_dir()
        if d.exists():
            shutil.rmtree(d)

    def test_package_import_roundtrip(self):
        buf = io.BytesIO()
        with _zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("config.json", json.dumps({
                "name": "蓝色双栏", "layout": "double", "primary_color": "#1A5FB4"}))
            zf.writestr("preview.png", b"\x89PNG fake")
        cfg, preview, ext = resume._config_from_package(buf.getvalue())
        self.assertEqual(cfg["layout"], "double")
        self.assertTrue(preview.startswith(b"\x89PNG"))
        self.assertEqual(ext, ".png")
        meta = asyncio.run(resume._create_template(cfg, preview, ext, "package"))
        self.assertTrue(meta["id"].startswith("custom-"))
        lst = asyncio.run(resume.list_templates())
        self.assertEqual(len(lst["templates"]), 1)
        self.assertTrue(lst["templates"][0]["has_preview"])
        got = asyncio.run(resume.get_template(meta["id"]))
        self.assertEqual(got["config"]["name"], "蓝色双栏")
        resp = asyncio.run(resume.template_preview(meta["id"]))
        self.assertEqual(resp.body, b"\x89PNG fake")
        asyncio.run(resume.delete_template(meta["id"]))
        self.assertEqual(asyncio.run(resume.list_templates())["templates"], [])

    def test_package_without_config_rejected(self):
        buf = io.BytesIO()
        with _zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("other.txt", "x")
        from fastapi import HTTPException
        with self.assertRaises(HTTPException):
            resume._config_from_package(buf.getvalue())

    def test_document_config_unconfigured_llm_defaults(self):
        with patch.object(resume.config, "get_llm_cfg", return_value={}):
            cfg = asyncio.run(resume._config_from_resume_text("张三 求职 前端工程师 " * 5, "他人简历"))
        self.assertEqual(cfg["name"], "他人简历")
        self.assertIn("personalInfo", cfg["section_order"])

    def test_generate_from_attachments_skips_unsupported(self):
        from backend.memory.schema import Attachment
        att = Attachment(file_id="x", filename="photo.jpg", path="attachments/2026-10/x.jpg")
        count, names = asyncio.run(resume.generate_templates_from_attachments([att]))
        self.assertEqual((count, names), (0, []))


class DocxExportTests(unittest.TestCase):
    def test_export_docx_bytes(self):
        data = {
            "personalInfo": {"name": "张三", "applicationPosition": "后端工程师",
                             "phone": "13800000000", "email": "z@t.com",
                             "university": "记忆大学", "major": "软件工程"},
            "resumeSetting": {"themeColor1": "#2B4C7E"},
            "sectionOrder": ["education", "projects", "workExperience", "skills", "honors", "summary"],
            "education": [{"id": 1, "school": "记忆大学", "degree": "本科", "major": "软件工程",
                           "startDate": "2020", "endDate": "2024"}],
            "projects": [{"id": 2, "projectName": "AI助手", "role": "负责人", "startDate": "2024",
                          "endDate": "2025", "briefIntroduction": "本地记忆系统",
                          "description": "本人设计了三层记忆架构\n本人实现了向量检索"}],
            "workExperience": [], "skills": [{"id": 3, "skillName": "Python"}, {"id": 4, "skillName": "SQL"}],
            "honors": [{"id": 5, "honorName": "国奖", "date": "2024-06", "description": ""}],
            "summary": "本人热爱编程",
        }
        resp = asyncio.run(resume.export_docx(resume.DocxExportRequest(data=data)))
        body = b"".join(resp.body_iterator) if hasattr(resp, "body_iterator") else resp.body
        self.assertIn("word/document.xml", _zipfile.ZipFile(io.BytesIO(body)).namelist())
        self.assertIn("%E5%BC%A0%E4%B8%89", resp.headers["content-disposition"])  # 张三 的 UTF-8 编码

    def test_export_docx_empty_sections(self):
        resp = asyncio.run(resume.export_docx(resume.DocxExportRequest(
            data={"personalInfo": {"name": "李四"}, "resumeSetting": {}, "sectionOrder": []})))
        body = b"".join(resp.body_iterator) if hasattr(resp, "body_iterator") else resp.body
        self.assertTrue(body.startswith(b"PK"))

    def test_export_docx_double_layout_table(self):
        data = {"personalInfo": {"name": "王五", "phone": "130"},
                "resumeSetting": {}, "sectionOrder": ["education", "skills"],
                "education": [{"school": "某大学", "degree": "本科", "major": "软件"}],
                "skills": [{"skillName": "Python"}]}
        style = {"layout": "double", "primary_color": "#1F5C4D",
                 "sidebar_sections": ["education", "skills"]}
        resp = asyncio.run(resume.export_docx(resume.DocxExportRequest(data=data, style=style)))
        body = b"".join(resp.body_iterator) if hasattr(resp, "body_iterator") else resp.body
        xml = _zipfile.ZipFile(io.BytesIO(body)).read("word/document.xml").decode("utf-8")
        self.assertIn("<w:tbl>", xml)                 # 双栏 → 表格近似
        self.assertIn("w:fill=", xml)                 # 侧栏底色
        self.assertIn("keepNext", xml)                # 条目不跨页规则

    def test_export_docx_footer_page_fields(self):
        resp = asyncio.run(resume.export_docx(resume.DocxExportRequest(
            data={"personalInfo": {"name": "赵六"}, "resumeSetting": {}, "sectionOrder": []})))
        body = b"".join(resp.body_iterator) if hasattr(resp, "body_iterator") else resp.body
        z = _zipfile.ZipFile(io.BytesIO(body))
        footer_xml = "".join(z.read(n).decode("utf-8") for n in z.namelist() if "footer" in n)
        self.assertIn("PAGE", footer_xml)             # 页码域
        self.assertIn("NUMPAGES", footer_xml)
        doc_xml = z.read("word/document.xml").decode("utf-8")
        self.assertIn("headerReference", doc_xml)     # 首页不同页眉已启用


class FirstPersonRewriteTests(unittest.TestCase):
    def test_unconfigured_llm_returns_draft_untouched(self):
        draft = {"projects": [{"id": 1, "projectName": "A", "description": "做了一个系统"}],
                 "workExperience": []}
        with patch.object(resume.config, "get_llm_cfg", return_value={}):
            out = asyncio.run(resume._rewrite_first_person(draft))
        self.assertEqual(out["projects"][0]["description"], "做了一个系统")

    def test_rewrite_applies_llm_result(self):
        draft = {"projects": [{"id": 1, "projectName": "A", "description": "做了一个系统"}],
                 "workExperience": [{"id": 2, "company": "B", "description": "实习了三个月"}]}

        async def fake_chat(messages, **kwargs):
            return '[{"idx": 0, "description": "本人设计并实现了该系统"},' \
                   '{"idx": 1, "description": "本人负责后端开发，独立完成 3 个模块"}]'

        with patch.object(resume.config, "get_llm_cfg",
                          return_value={"base_url": "https://fake/v1", "api_key": "sk-x", "model": "m"}):
            with patch.object(resume.llm_client, "chat", side_effect=fake_chat):
                out = asyncio.run(resume._rewrite_first_person(draft))
        self.assertEqual(out["projects"][0]["description"], "本人设计并实现了该系统")
        self.assertEqual(out["workExperience"][0]["description"], "本人负责后端开发，独立完成 3 个模块")


class ChatTemplateIntentTests(unittest.TestCase):
    def test_intent_create_resume_template(self):
        import backend.file_chat as fc

        async def fake_chat(messages, **kwargs):
            return '{"action": "create_resume_template"}'

        with patch.object(fc.llm_client, "chat", side_effect=fake_chat):
            intent = asyncio.run(fc.classify_file_chat(
                "帮我生成对应的简历模板", ["张三简历.pdf"], []))
        self.assertEqual(intent.action, "create_resume_template")
        self.assertFalse(intent.error)

    def test_prompt_mentions_new_action(self):
        from backend.llm.prompts import FILE_CHAT_INTENT_PROMPT
        self.assertIn("create_resume_template", FILE_CHAT_INTENT_PROMPT)
