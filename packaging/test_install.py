"""Portable setup tests. No system or network changes."""
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import Mock, patch
import gemma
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

    def test_gemma_flag_is_opt_in(self):
        for flags,expected in (([],False),(["--with-gemma","--check"],False),
                               (["--with-gemma","--stage-only"],False),(["--with-gemma","--plan"],False),
                               (["--with-gemma"],True)):
            with self.subTest(flags=flags), contextlib.ExitStack() as stack:
                args=["setup","--model","llama","--skip-images","--skip-voice","--prefix",str(self.place),*flags]
                stack.enter_context(patch.object(sys,"argv",args))
                stack.enter_context(patch.object(install,"check_system"))
                stack.enter_context(patch.object(install,"tools"))
                stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
                add=stack.enter_context(patch.object(gemma,"install"))
                install.main()
                self.assertEqual(add.called,expected)
                if expected:
                    add.assert_called_once_with(self.place,install.run,install.fetch)
                    self.run.assert_any_call(self.place/"engine/select.sh","llama")


class GemmaTests(unittest.TestCase):
    def setUp(self):
        ctx=tempfile.TemporaryDirectory()
        self.addCleanup(ctx.cleanup)
        self.root=Path(ctx.name)
        self.proc={"processor_class":"Gemma4UnifiedProcessor","image_processor":{
            "max_soft_tokens":10,"patch_size":2,"pooling_kernel_size":3},"feature_extractor":{"feature_size":8}}
        self.cfg={"architectures":["Gemma4UnifiedForConditionalGeneration"],
                  "vision_config":{"num_soft_tokens":10,"patch_size":2,"pooling_kernel_size":3},
                  "audio_config":{"audio_embed_dim":8}}

    def test_pins_are_public_and_complete(self):
        lock=install.PKG/"gemma-requirements.lock"
        self.assertEqual(install.digest(lock),gemma.WHEELS)
        lines=lock.read_text().splitlines()
        self.assertEqual(len(lines),43)
        for line in lines:
            self.assertRegex(line,r"^[\w.-]+ @ https://(files\.pythonhosted\.org|download-r2\.pytorch\.org)/[\w/%.+-]+\.whl --hash=sha256:[a-f0-9]{64}$")
        for sha,url in (gemma.VULKAN,gemma.PROCESSOR,gemma.LICENSE):
            self.assertRegex(sha,"^[a-f0-9]{64}$")
            self.assertTrue(url.startswith("https://"))
            self.assertNotIn("main/",url)
        self.assertEqual(len(gemma.SOURCES),7)
        self.assertTrue(all(re.fullmatch("[a-f0-9]{64}",v) for v in gemma.SOURCES.values()))
        launcher=(install.SRC/"engine/gemma-start.sh").read_text()
        self.assertIn("models/gemma4-12b/"+gemma.MODEL,launcher)
        self.assertIn("models/gemma4-12b/"+gemma.PROJECTOR,launcher)
        self.assertIn("llama-vulkan",launcher)
        with patch.dict(os.environ,{"HF_TOKEN":"fixture","PYTHONPATH":"fixture"}):
            env=gemma.environment(self.root)
        self.assertNotIn("HF_TOKEN",env)
        self.assertNotIn("PYTHONPATH",env)
        self.assertEqual(env["HF_HUB_OFFLINE"],"1")

    def test_completed_download_after_interruption(self):
        src=self.root/gemma.WEIGHTS
        partial=src.with_name(src.name+".part")
        partial.write_bytes(b"fixture")
        partial.chmod(0o600)
        fetch=Mock()
        with patch.object(gemma,"SOURCE_BYTES",7):
            gemma.download(src,hashlib.sha256(b"fixture").hexdigest(),"https://example.invalid",fetch)
        fetch.assert_not_called()
        self.assertFalse(partial.exists())
        self.assertEqual(src.read_bytes(),b"fixture")

    def test_disk_preflight_does_not_download(self):
        self.addCleanup(os.umask,os.umask(0o077))
        run,fetch=Mock(),Mock()
        with patch.object(gemma.shutil,"disk_usage",return_value=Mock(free=10_000_000_000)):
            with self.assertRaisesRegex(SystemExit,"55 GB"):
                gemma.install(self.root,run,fetch)
        run.assert_not_called()
        fetch.assert_not_called()

    @staticmethod
    def archive(path, unsafe=None):
        with tarfile.open(path,"w:gz") as tar:
            for name in sorted(gemma.REQUIRED | {"libextra.so.1","unused"}):
                entry=tarfile.TarInfo("package/"+name)
                entry.size=3
                tar.addfile(entry,io.BytesIO(b"abc"))
            alias=tarfile.TarInfo("package/libextra.so")
            alias.type=tarfile.SYMTYPE
            alias.linkname=unsafe or "libextra.so.1"
            tar.addfile(alias)

    def test_unpack_only_runtime_files(self):
        archive=self.root/"fixture.gz"
        self.archive(archive)
        dest=gemma.folder(self.root/"runtime")
        gemma.unpack(archive,dest)
        self.assertEqual((dest/"libextra.so").read_bytes(),b"abc")
        self.assertFalse((dest/"libextra.so").is_symlink())
        self.assertTrue(os.access(dest/"llama-server",os.X_OK))
        self.assertFalse((dest/"unused").exists())
        self.archive(archive,"../outside")
        with self.assertRaises(SystemExit):
            gemma.unpack(archive,gemma.folder(self.root/"other"))

    def test_preexisting_paths_are_preserved(self):
        unrelated=gemma.folder(self.root/"unrelated")
        keep=unrelated/"file"
        keep.write_bytes(b"untouched")
        (self.root/"engine").symlink_to(unrelated)
        run,fetch=Mock(),Mock()
        with self.assertRaises(SystemExit):
            gemma.install(self.root,run,fetch)
        (self.root/"other.part").symlink_to(keep)
        with self.assertRaises(SystemExit):
            gemma.download(self.root/"other","0"*64,"https://invalid.example",fetch)
        with self.assertRaises(SystemExit):
            gemma.prepared(unrelated,"pin",{"file"})
        self.assertEqual(keep.read_bytes(),b"untouched")
        run.assert_not_called()
        fetch.assert_not_called()

    def test_unsupported_precision_or_processor(self):
        gemma.processor_compatible(self.cfg,self.proc)
        self.proc["image_processor"]["patch_size"]=4
        with self.assertRaises(SystemExit):
            gemma.processor_compatible(self.cfg,self.proc)
        path=self.root/gemma.WEIGHTS
        data=json.dumps({"weight":{"dtype":"F16"}}).encode()
        path.write_bytes(len(data).to_bytes(8,"little")+data)
        with self.assertRaises(SystemExit):
            gemma.header(path)

    def test_install_and_recheck_without_network_or_real_weights(self):
        self.addCleanup(os.umask,os.umask(0o077))
        def fake_fetch(path,sha,url):
            if path.name.endswith(".tar.gz"):
                return self.archive(path)
            if path.name==gemma.WEIGHTS:
                data=json.dumps({"weight":{"dtype":"BF16","shape":[1]}}).encode()
                return path.write_bytes(len(data).to_bytes(8,"little")+data+b"00")
            meta={"config.json":self.cfg,"processor_config.json":self.proc}
            path.write_text(json.dumps(meta.get(path.name,{})))
        def fake_run(*args,**kw):
            if "--outfile" in args:
                self.assertEqual(args[args.index("--outtype")+1],"bf16")
                out=args[-1]
                self.assertEqual("--mmproj" in args,out.name==gemma.PROJECTOR)
                src=args[5]
                self.assertEqual((src/gemma.WEIGHTS).read_bytes()[-2:],b"00")
                self.assertEqual((src/"processor_config.json").exists(),out.name==gemma.PROJECTOR)
                out.write_bytes(b"GGUF")
            elif "--verify" in args and fail:
                raise subprocess.CalledProcessError(1, ["verify"])
        def fake_converter(build,run):
            return build/"python",build/"repo"
        run,fetch=Mock(side_effect=fake_run),Mock(side_effect=fake_fetch)
        dest=self.root/"engine/models/gemma4-12b"
        with patch.object(gemma,"PARAMETERS",1),patch.object(gemma,"converter",fake_converter), \
                patch.object(gemma.shutil,"disk_usage",return_value=Mock(free=60_000_000_000)), \
                contextlib.redirect_stdout(io.StringIO()):
            fail=True
            with self.assertRaises(subprocess.CalledProcessError):
                gemma.install(self.root,run,fetch)
            self.assertFalse(dest.exists())
            fail=False
            gemma.install(self.root,run,fetch)
            self.assertEqual((dest/gemma.MODEL).read_bytes(),b"GGUF")
            self.assertEqual((dest/gemma.PROJECTOR).read_bytes(),b"GGUF")
            self.assertFalse((self.root/"cache/gemma-bf16-v1/source"/gemma.WEIGHTS).exists())
            run.reset_mock()
            fetch.reset_mock()
            gemma.install(self.root,run,fetch)
            (dest/gemma.MODEL).write_bytes(b"changed")
            with self.assertRaises(SystemExit):
                gemma.install(self.root,run,fetch)
            self.assertEqual((dest/gemma.MODEL).read_bytes(),b"changed")
            run.assert_not_called()
            fetch.assert_not_called()

if __name__=="__main__":unittest.main()
