"""Behavior tests; uses disposable folders inside the current workspace only."""
from __future__ import annotations

import argparse
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import library


class LibraryBehaviorTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix=".library-test-", dir=Path.cwd())
        self.root = Path(self.temporary.name)
        self.source = self.root / "参考文献"
        self.knowledge = self.root / "知识库"
        self.source.mkdir()

    def tearDown(self):
        self.temporary.cleanup()

    def write(self, name, text):
        path = self.source / name
        path.write_text(text, encoding="utf-8")
        return path

    def sync(self):
        return library.sync_library(self.source, self.knowledge)

    def index(self):
        return library.require_fresh(self.source, self.knowledge)

    def test_incremental_rename_duplicate_and_card_preserved(self):
        path = self.write("one.md", "便携式微流控装置与全氟污染物")
        first = self.sync()
        docid = first["updated"][0]
        card = self.knowledge / "cards" / (docid + ".md")
        card.write_text("用户已核验的证据，不能被覆盖", encoding="utf-8")
        path.rename(self.source / "renamed.md")
        self.write("duplicate.txt", "便携式微流控装置与全氟污染物")
        with self.assertRaisesRegex(library.LibraryError, "stale"):
            self.index()
        second = self.sync()
        self.assertEqual(second["updated"], [])
        self.assertEqual(second["retained"], [docid])
        self.assertEqual(second["source_files"], 2)
        self.assertEqual(second["unique_documents"], 1)
        self.assertEqual(card.read_text(encoding="utf-8"), "用户已核验的证据，不能被覆盖")
        self.assertEqual(len(self.index()["documents"][docid]["paths"]), 2)

    def test_replacement_invalidates_old_evidence_and_deletion_clears_text(self):
        self.write("paper.txt", "oldunique PFAS evidence")
        first = self.sync()
        oldid = first["updated"][0]
        self.write("paper.txt", "newunique microfluidic evidence")
        with self.assertRaisesRegex(library.LibraryError, "stale"):
            self.index()
        second = self.sync()
        newid = second["updated"][0]
        index = self.index()
        self.assertNotEqual(oldid, newid)
        self.assertEqual(index["documents"][oldid]["segments"], [])
        self.assertEqual(library.search_library(index, "oldunique")["total_hits"], 0)
        with self.assertRaisesRegex(library.LibraryError, "inactive"):
            library.get_page(index, oldid, segment_number=1)
        (self.source / "paper.txt").unlink()
        with self.assertRaisesRegex(library.LibraryError, "stale"):
            self.index()
        self.sync()
        self.assertEqual(library.search_library(self.index(), "newunique")["total_hits"], 0)
        self.assertEqual(self.index()["documents"][newid]["segments"], [])

    def test_text_uses_actual_lines_and_chinese_search(self):
        self.write("中文.md", "标题\n\n微流控用于新污染物。\n现场便携检测。\n\n结束")
        docid = self.sync()["updated"][0]
        page = library.get_page(self.index(), docid, segment_number=2)
        self.assertIsNone(page["page"])
        self.assertEqual((page["line_start"], page["line_end"]), (3, 4))
        self.assertEqual(page["text"], "微流控用于新污染物。\n现场便携检测。")
        with self.assertRaisesRegex(library.LibraryError, "no PDF pages"):
            library.get_page(self.index(), docid, page=1)
        results = library.search_library(self.index(), "微流控 新污染物", require_all=True)
        self.assertEqual(results["total_hits"], 1)
        self.assertEqual(results["results"][0]["line_start"], 3)

    def test_cross_language_expansion(self):
        self.write("english.txt", "A portable microfluidic platform for emerging contaminants.")
        self.sync()
        self.assertEqual(library.search_library(self.index(), "微流控")["total_hits"], 1)
        self.assertEqual(library.search_library(self.index(), "微流控", expand=False)["total_hits"], 0)

    def test_empty_and_decode_failure_are_explicit(self):
        self.write("empty.txt", "\n\n")
        (self.source / "broken.txt").write_bytes(b"\x80\x81\x82")
        report = self.sync()
        states = {d["extraction_status"] for d in self.index()["documents"].values()}
        self.assertEqual(states, {"empty", "error"})
        self.assertEqual(len(report["failures"]), 1)

    def test_failed_pdf_records_error_and_retries(self):
        (self.source / "broken.pdf").write_bytes(b"not a PDF")
        with patch.object(library, "extract_pdf", side_effect=ValueError("test extraction failed")) as mocked:
            first = self.sync()
            second = self.sync()
            self.assertEqual(mocked.call_count, 2)
        doc = next(iter(self.index()["documents"].values()))
        self.assertEqual(doc["extraction_status"], "error")
        self.assertEqual(doc["segments"], [])
        self.assertIn("test extraction failed", first["failures"][0]["error"])
        self.assertEqual(second["retained"], [])

    def test_partial_page_extraction_keeps_actual_page_numbers(self):
        (self.source / "partial.pdf").write_bytes(b"test")
        segments = [library.make_pdf_segment(1, "A" * 100),
                    library.make_pdf_segment(2, "", "page extraction failed"),
                    library.make_pdf_segment(3, "end" * 40)]
        with patch.object(library, "extract_pdf", return_value=(segments, {}, "mock")):
            report = self.sync()
        docid = report["updated"][0]
        self.assertEqual(self.index()["documents"][docid]["extraction_status"], "partial_error")
        second = library.get_page(self.index(), docid, page=2)
        self.assertEqual(second["page"], 2)
        self.assertTrue(second["needs_visual_or_ocr"])
        self.assertEqual(second["error"], "page extraction failed")
        self.assertEqual(library.get_page(self.index(), docid, page=3)["page"], 3)

    @unittest.skipUnless(importlib.util.find_spec("pypdf"), "Real PDF test needs pypdf")
    def test_real_pdf_pages_low_text_and_broken_pdf(self):
        from pypdf import PdfWriter
        from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
        writer = PdfWriter()
        writer.add_blank_page(width=300, height=300)
        page = writer.add_blank_page(width=300, height=300)
        font = DictionaryObject({NameObject("/Type"): NameObject("/Font"),
                                 NameObject("/Subtype"): NameObject("/Type1"),
                                 NameObject("/BaseFont"): NameObject("/Helvetica")})
        page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"):
            DictionaryObject({NameObject("/F1"): writer._add_object(font)})})
        stream = DecodedStreamObject()
        stream.set_data(b"BT /F1 10 Tf 10 250 Td (microfluidic portable PFAS analysis in environmental water samples with calibration and recovery assessment) Tj ET")
        page[NameObject("/Contents")] = writer._add_object(stream)
        with (self.source / "real.pdf").open("wb") as output:
            writer.write(output)
        (self.source / "broken.pdf").write_bytes(b"%PDF-1.7\nmalformed")
        self.sync()
        index = self.index()
        doc = next(d for d in index["documents"].values() if d["paths"] == ["real.pdf"])
        self.assertEqual(len(doc["segments"]), 2)
        self.assertEqual(doc["low_text_pages"], [1])
        self.assertTrue(library.get_page(index, doc["id"], page=1)["needs_visual_or_ocr"])
        self.assertIn("microfluidic", library.get_page(index, doc["id"], page=2)["text"])
        hits = library.search_library(index, "PFAS")["results"]
        self.assertEqual(hits[0]["page"], 2)
        broken = next(d for d in index["documents"].values() if d["paths"] == ["broken.pdf"])
        self.assertEqual(broken["extraction_status"], "error")

    def test_relative_config_workspace_resolves_from_config(self):
        config_dir = self.root / "skill"
        config_dir.mkdir()
        config = config_dir / "config.json"
        config.write_text(json.dumps({"workspace": "..", "library_dir": "参考文献", "knowledge_dir": "知识库"}), encoding="utf-8")
        args = argparse.Namespace(config=str(config), workspace=None)
        self.assertEqual(library.locations(args), (self.root, self.source, self.knowledge))

    def test_unavailable_source_does_not_change_index(self):
        self.write("one.txt", "data")
        self.sync()
        old = (self.knowledge / "index.json").read_bytes()
        self.source.rename(self.root / "moved")
        with self.assertRaisesRegex(library.LibraryError, "unavailable"):
            self.sync()
        self.assertEqual((self.knowledge / "index.json").read_bytes(), old)

    def test_source_mutation_during_sync_does_not_commit_wrong_hash(self):
        self.write("one.txt", "initial data")
        self.sync()
        old = (self.knowledge / "index.json").read_bytes()
        self.write("two.txt", "new document")
        extractor = library.extract_text

        def mutate_after_read(path):
            result = extractor(path)
            path.write_text("changed during import", encoding="utf-8")
            return result

        with patch.object(library, "extract_text", side_effect=mutate_after_read):
            with self.assertRaisesRegex(library.LibraryError, "changed during sync"):
                self.sync()
        self.assertEqual((self.knowledge / "index.json").read_bytes(), old)

    def test_cli_emits_json_and_rejects_stale_search(self):
        self.write("中文.txt", "中文微流控证据")
        command = [sys.executable, str(Path(library.__file__)), "--workspace", str(self.root)]
        result = subprocess.run(command + ["sync"], capture_output=True, encoding="utf-8")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["reading_status"], "indexed")
        result = subprocess.run(command + ["search", "微流控"], capture_output=True, encoding="utf-8")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["results"][0]["paths"], ["中文.txt"])
        (self.source / "中文.txt").unlink()
        result = subprocess.run(command + ["search", "微流控"], capture_output=True, encoding="utf-8")
        self.assertEqual(result.returncode, 2)
        self.assertIn("stale", json.loads(result.stderr)["error"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
