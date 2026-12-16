"""Portable setup tests. No system or network changes."""
import contextlib
import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import install

class InstallerTests(unittest.TestCase):
    def setUp(self):
        stack=self.stack=contextlib.ExitStack()
        self.addCleanup(stack.close)
        self.home=Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.place=self.home/"trial"
        stack.enter_context(patch.object(Path,"home",return_value=self.home))
        self.run=stack.enter_context(patch.object(install,"run"))
    def test_scoped_install(self):
        install.stage(self.place)
        key=self.place/"data/web.key"
        first=key.read_bytes()
        self.assertNotEqual(first,(self.place/"data/engine.key").read_bytes())
        self.assertEqual(key.stat().st_mode & 0o077,0)
        self.assertEqual(self.place.stat().st_mode & 0o077,0)
        self.assertIn(str(self.place),(self.place/"local-ai.service").read_text())
        self.assertNotIn("@APP_DIR@",(self.place/"org.localai.Workspace.desktop").read_text())
        install.stage(self.place)
        self.assertEqual(first,key.read_bytes())
        self.assertTrue((self.place/"engine/select.sh").stat().st_mode&0o100)
    def test_update_preserves_search_configuration(self):
        install.stage(self.place)
        conf=self.place/"search_providers.json"
        self.assertIn("endpoint",conf.read_text())
        conf.write_text("[]")
        install.stage(self.place)
        self.assertEqual(conf.read_text(),"[]")

    def test_remove_unmodified_obsolete_sources_only(self):
        self.place.mkdir()
        old=self.place/"retired.py"
        old.write_bytes(b"old")
        custom=self.place/"extension.py"
        custom.write_bytes(b"edited")
        current=self.place/"active.py"
        current.write_bytes(b"old")
        link=self.place/"link.py"
        link.symlink_to(current)
        with patch.object(install,"_RETIRED",{install.digest(old)}):
            install.remove_obsolete(self.place,["active.py"])
        self.assertFalse(old.exists())
        self.assertEqual(custom.read_bytes(),b"edited")
        self.assertTrue(current.exists() and link.is_symlink())

    def test_unrelated_prefix(self):
        self.place.mkdir(mode=0o700)
        keep=self.place/"original"
        keep.write_bytes(b"untouched")
        with self.assertRaises(SystemExit):install.stage(self.place)
        self.assertEqual(keep.read_bytes(),b"untouched")
        self.run.assert_not_called()
    def test_unit_conflicts(self):
        install.stage(self.place)
        dest=self.home/".config/systemd/user/local-ai.service"
        dest.parent.mkdir(parents=True)
        dest.write_text("a different service")
        with self.assertRaises(SystemExit):install.check_integration(self.place,False)
        self.assertEqual(dest.read_text(),"a different service")
        dest.write_bytes((self.place/"local-ai.service").read_bytes())
        install.check_integration(self.place,False)
        with self.assertRaises(SystemExit):install.check_integration(self.place,True)
    def test_digest_required(self):
        dest=self.home/"download"
        body=b"checked"
        digest=hashlib.sha256(body).hexdigest()
        dest.write_bytes(body)
        install.fetch(dest,digest,"https://example.invalid/artifact")
        self.run.assert_not_called()
        def invalid(*args,**kwargs):dest.with_name(dest.name+".part").write_bytes(b"bad")
        self.run.side_effect=invalid
        with self.assertRaises(SystemExit):install.fetch(dest,"0"*64,"https://example.invalid/artifact")
        self.assertEqual(dest.read_bytes(),body)
    def test_manifest(self):
        entries=(install.PKG/"manifest.txt").read_text().splitlines()
        self.assertEqual(len(entries),len(set(entries)))
        for name in entries:
            path=(install.SRC/name).resolve()
            self.assertTrue(path.is_relative_to(install.SRC) and path.is_file())
            self.assertFalse(set(Path(name).parts)&{"data","logs","cache","__pycache__","tools-venv","private","work"})
            self.assertNotIn(path.suffix,{".key",".pem",".apk",".sqlite",".db",".bin",".gguf",".p12"})

if __name__=="__main__":unittest.main()
