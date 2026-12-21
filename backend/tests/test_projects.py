"""Lab and exam-project chats: which folder is a project, their own new Codex thread, and no automatic notes."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from offline import chat, config, new_chat

from app import codexchat, codexlink, llm, main, notesagent, projects  # noqa: F401


class Base(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.lab, self.classes = self.root / "labs", self.root / "classes"
        (self.lab / ".git").mkdir(parents=True)
        (self.lab / "lab1" / "src").mkdir(parents=True)
        (self.lab / "lab1" / "pom.xml").write_text("x")
        self.code = self.lab / "lab1" / "src" / "Main.java"
        self.code.write_text("class Main {}")
        exam = self.classes / "Pottery" / "exam one"
        exam.mkdir(parents=True)
        (exam / "pom.xml").write_text("x")
        (exam / "README.md").write_text("R1")
        (exam / "slides.pdf").write_bytes(b"%PDF")
        (self.classes / "Pottery" / "sheet.md").write_text("Q1")
        self.exam = exam
        saved = config.load_settings()
        self.addCleanup(config.save_settings, saved)
        config.save_settings({**saved, "materials_path": str(self.classes)})

    def link(self, p):
        return p.as_uri()


class Root(Base):
    def test_repository_then_build_file(self):
        self.assertEqual(projects.project_root(self.link(self.code)), self.lab)
        self.assertEqual(projects.project_root(self.link(self.exam / "README.md")), self.exam)
        self.assertEqual(projects.project_root(str(self.lab)), self.lab)

    def test_study_material_is_not_a_project(self):
        (self.classes / ".git").mkdir()  # the whole materials folder under version control is still not one project
        for p in (self.exam / "slides.pdf", self.classes / "Pottery" / "sheet.md", self.root / "missing.java"):
            self.assertIsNone(projects.project_root(self.link(p)), p)
        notes = config.notes_dir()
        (notes / ".git").mkdir(exist_ok=True)
        (notes / "a.md").write_text("x")
        self.assertIsNone(projects.project_root(str(notes / "a.md")))
        self.assertIsNone(projects.project_root("#/practice/quiz/3"))


class NewThread(Base):
    def make(self, link, **body):
        with mock.patch.object(codexlink, "available", return_value=True):
            return chat.create_chat({"task": "Lab 1", "pinned_files": [link], **body})

    async def test_first_message_starts_a_thread_that_later_ones_continue(self):
        meta = self.make(self.link(self.code))
        self.assertEqual(meta["project"]["cwd"], str(self.lab))
        calls = []

        async def run_turn(info, prompt, images, model, effort):
            calls.append((info["id"], prompt))
            if not info["id"]:
                info["id"] = "new-thread"
                yield ("thread", "new-thread")
            yield ("final", "Fine.")
        approve = mock.AsyncMock(return_value='{"verdict": "approve", "issues": []}')
        info = {"id": "new-thread", "cwd": str(self.lab), "model": "m"}
        with mock.patch.multiple("app.codexlink", thread_info=mock.Mock(return_value=info), busy=mock.Mock(return_value=False),
                                 history=mock.Mock(return_value=[]), run_turn_any=run_turn), \
                mock.patch.object(chat, "background", mock.AsyncMock()), mock.patch.object(llm, "complete", approve):
            for text in ("start", "next question"):
                async for _ in chat._turn_for(meta["id"], {"text": text}, False)():
                    pass
        self.assertEqual([c[0] for c in calls], [None, "new-thread"])
        self.assertIn(str(self.code), calls[0][1])
        self.assertNotIn(str(self.code), calls[1][1])
        saved = chat.load_meta(meta["id"])
        self.assertNotIn("project", saved)
        self.assertEqual((saved["codex"]["thread"], saved["codex"]["cwd"]), ("new-thread", str(self.lab)))
        self.assertEqual([m["content"] for m in codexchat.display_messages(meta["id"], saved)], ["start", "Fine.", "next question", "Fine."])

    async def test_the_command_line(self):
        class Proc:
            returncode = 0

            def __init__(self, lines):
                self.stdin = mock.Mock(drain=mock.AsyncMock())
                self.stdout = mock.Mock(readline=mock.AsyncMock(side_effect=[*lines, b""]))
                self.stderr = mock.Mock(read=mock.AsyncMock(return_value=b""))
                self.wait = mock.AsyncMock(return_value=0)
        lines = [json.dumps(x).encode() for x in ({"type": "thread.started", "thread_id": "t9"},
                                                  {"type": "item.completed", "item": {"type": "agent_message", "text": "Hi"}})]
        for tid, expected in ((None, [("thread", "t9"), ("final", "Hi")]), ("old", [("final", "Hi")])):
            start = mock.AsyncMock(return_value=Proc(lines))
            with mock.patch("shutil.which", return_value="/bin/codex"), mock.patch("asyncio.create_subprocess_exec", start):
                got = [e async for e in codexlink.run_turn({"id": tid, "cwd": str(self.lab)}, "p", [], "m", None)]
            self.assertEqual(got, expected)
            self.assertEqual("resume" in start.await_args.args, tid is not None)
            self.assertEqual(start.await_args.args[-1], "-")
            self.assertNotIn(None, start.await_args.args)

    def test_a_paper_stays_an_ordinary_chat(self):
        self.assertNotIn("project", self.make(self.link(self.classes / "Pottery" / "sheet.md")))

    def test_course_folder_is_found(self):
        fid = chat.create_folder({"name": "Pottery"})["id"]
        self.assertEqual(self.make(self.link(self.exam / "README.md"))["folder"], fid)
        new_chat(folder=fid, codex={"thread": "x", "cwd": str(self.lab)})
        self.assertEqual(self.make(self.link(self.code))["folder"], fid)


class Notes(Base):
    async def run_background(self, cid, **settings):
        write = mock.AsyncMock()
        with mock.patch.object(notesagent, "after_answer", write), mock.patch.object(chat, "summary_job", mock.AsyncMock()), \
                mock.patch.object(chat, "load_settings", return_value={**config.load_settings(), **settings}):
            await chat.background(cid, {"content": "ok"}, {"content": "word " * 200})
        return write.await_count

    async def test_no_automatic_notes_for_projects(self):
        lab = new_chat(codex={"thread": "t", "cwd": str(self.lab)})
        self.assertEqual(await self.run_background(lab), 0)
        self.assertEqual(await self.run_background(lab, notes_for_projects=True), 1)
        self.assertEqual(await self.run_background(new_chat()), 1)


if __name__ == "__main__":
    unittest.main()
