"""Integration tests. No network, private documents or active services required."""
import concurrent.futures
import os
from pathlib import Path
import stat
import tempfile
import time
import unittest
from unittest import mock
import wave
import zipfile

import localtools as tools

SCRATCH = Path(__file__).resolve().parent / "data/test-scratch"


class ToolTests(unittest.TestCase):
    def setUp(self):
        SCRATCH.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=SCRATCH)
        self.root = Path(self.temp.name)
        self.addCleanup(self.temp.cleanup)

    def test_inventory(self):
        caps = tools.capabilities()
        self.assertEqual(caps["documents"], ["pdf", "docx", "xlsx", "pptx"])
        for name in ("python", "voice", "ocr"):
            self.assertTrue(caps[name])
        self.assertEqual(caps["ocr_languages"], ["eng", "nld", "ara"])
        self.assertIn("pandas", caps["analysis_packages"])

    def test_analysis(self):
        source = self.root / "some-private-host-name.csv"
        source.write_text("a,b\n7,2\n10,5\n")
        code = """
import pandas as pd, numpy as np
x = pd.read_csv('/input/data.csv')
print(int(np.sum(x.to_numpy())))
"""
        self.assertEqual(tools.run_python(code, {"data.csv": source}), "24")

    def test_isolation(self):
        source = self.root / "selected.txt"
        unrelated = self.root / "unrelated.txt"
        source.write_text("example")
        unrelated.write_text("private")
        code = """
import os, socket, resource, sys
assert not any(os.path.exists(p) for p in ['/proc', '/home', '/etc', '/root', '/dev/dri', '/run', '/sys'])
assert 'PRIVATE_MARKER' not in os.environ
assert set(os.listdir('/input')) == {'chosen.txt'}
assert open('/input/chosen.txt').read() == 'example'
assert resource.getrlimit(resource.RLIMIT_AS)[1] == 1073741824
for task in [lambda: open('/input/chosen.txt','w'), lambda: open('/input/other','w'),
             lambda: open('/usr/lib/python3.13/rogue','w'), lambda: open('/rogue','w'),
             lambda: socket.socket(socket.AF_INET, socket.SOCK_STREAM),
             lambda: socket.socket(socket.AF_UNIX), os.fork,
             lambda: resource.setrlimit(resource.RLIMIT_AS, (-1,-1))]:
    try: task()
    except (OSError,ValueError): continue
    raise AssertionError('unsafe operation permitted')
for fd in range(3,192):
    try: os.fstat(fd)
    except OSError: continue
    raise AssertionError('unintended FD')
open('/tmp/latest','w').write('ok')
print('isolated')
"""
        with mock.patch.dict(os.environ, {"PRIVATE_MARKER": "must not pass"}):
            self.assertEqual(tools.run_python(code, {"chosen.txt": source}), "isolated")
        self.assertEqual(tools.run_python("import os; print(os.path.exists('/tmp/latest'))"), "False")
        self.assertEqual(source.read_text(), "example")
        self.assertEqual(unrelated.read_text(), "private")

    def test_limits(self):
        before = time.monotonic()
        with self.assertRaises(TimeoutError):
            tools.run_python("import time; time.sleep(120)", timeout=0.25)
        self.assertLess(time.monotonic() - before, 5)
        with self.assertRaises((ValueError,RuntimeError)):
            tools.run_python("print('1'*1000000)")
        with self.assertRaises(RuntimeError):
            tools.run_python("a=bytearray(2**31)")
        with self.assertRaises(ValueError):
            tools.run_python("print(3)", timeout=25)

    def test_no_fallback(self):
        with mock.patch.object(tools, "_filter", side_effect=RuntimeError("policy unavailable")):
            with self.assertRaisesRegex(RuntimeError, "policy unavailable"):
                tools.run_python("print('unsafe')")

    def test_symlinks_paths_and_types(self):
        source = self.root / "a.txt"
        source.write_text("hello")
        link = self.root / "link.txt"
        link.symlink_to(source)
        with self.assertRaises(OSError):
            tools.run_python("print(2)", {"link.txt": link})
        with self.assertRaises(ValueError):
            tools.run_python("print(2)", {"../bad": source})
        with self.assertRaises(ValueError):
            tools.run_python("print(2)", {"data": self.root})
        with self.assertRaises(ValueError):
            tools.create_document("../file", "Hi", "test", self.root)
        with self.assertRaises(ValueError):
            tools.speak("Hello", self.root, voice="../etc/passwd")

    def test_ocr(self):
        from PIL import Image, ImageDraw, ImageFont
        image = Image.new("RGB", (850, 165), "white")
        ImageDraw.Draw(image).text((40, 35), "LOCAL TEST 8237", fill="black",
                                   font=ImageFont.truetype(tools._FONTDIR + "/DejaVuSans-Bold.ttf", 62))
        target = self.root / "image"
        image.save(target, format="PNG")
        self.assertIn("LOCAL TEST 8237", tools.extract_text(target, filename="chosen.png"))
        image.save(target, format="PDF", resolution=120)
        self.assertIn("LOCAL TEST 8237", tools.extract_text(target, filename="scan.pdf"))

    def test_documents(self):
        content = "# Introduction\nLocal test 47 & details <secure>\n- Some text\n# Conclusion\nFinal paragraph"
        for fmt in ("pdf","docx","pptx","xlsx"):
            with self.subTest(fmt=fmt):
                data = "Region,Amount\nNorth,47\nSouth,86" if fmt == "xlsx" else content
                target = tools.create_document(fmt, "../../Round trip", data, self.root)
                self.assertEqual(target.parent, self.root)
                self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o600)
                if fmt != "pdf":
                    with zipfile.ZipFile(target) as archive:
                        self.assertIsNone(archive.testzip())
                text = tools.extract_text(target)
                self.assertIn("47", text)
                self.assertIn("South" if fmt == "xlsx" else "Final paragraph", text)
                self.assertLessEqual(len(tools.extract_text(target, 10)), 10)

    def test_formula_is_literal(self):
        path = tools.create_document("xlsx", "Safety", "Label,Value\nID,007\nInput,=40+2", self.root)
        with zipfile.ZipFile(path) as book:
            sheet = book.read("xl/worksheets/sheet1.xml")
            self.assertNotIn(b"<f>", sheet)
            self.assertIn(b"=40+2", sheet)
            self.assertIn(b"007", sheet)

    def test_untrusted_files(self):
        path = self.root / "payload.docx"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("word/document.xml", b'<!DOCTYPE test [<!ENTITY file SYSTEM "file:///etc/passwd">]><p>&file;</p>')
        with self.assertRaises(RuntimeError):
            tools.extract_text(path)
        doc = self.root / "fake"
        doc.write_bytes(b"\x00\x01\x02binary")
        with self.assertRaises(ValueError):
            tools.extract_text(doc)
        doc.write_text("Alpha\nBeta", encoding="utf-16")
        self.assertEqual(tools.extract_text(doc), "Alpha\nBeta")

    def test_speech(self):
        for language in ("en", "nl", "ar"):
            text = {"en": "Welcome home", "nl": "Welkom thuis", "ar": "مرحبا بكم"}[language]
            with wave.open(str(tools.speak(text, self.root, voice=language)), "rb") as wav:
                self.assertGreater(wav.getnframes(), 2000)
                data = wav.readframes(wav.getnframes())
                self.assertEqual(len(data), wav.getnframes()*wav.getnchannels()*wav.getsampwidth())
                self.assertTrue(any(data))

    def test_worker_concurrency(self):
        with concurrent.futures.ThreadPoolExecutor(4) as executor:
            results = list(executor.map(lambda n: tools.run_python(f"print({n}*2)"), range(6)))
        self.assertEqual(results, ["0", "2", "4", "6", "8", "10"])


if __name__ == "__main__":
    unittest.main()
