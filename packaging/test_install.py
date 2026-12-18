"""Portable setup tests. No system or network changes."""
import contextlib
import hashlib
import io
from itertools import product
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
import zipfile
import gemma
import install

class InstallerTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(os.umask,os.umask(0o077))
        stack=self.stack=contextlib.ExitStack()
        self.addCleanup(stack.close)
        self.home=Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.place=self.home/"trial"
        stack.enter_context(patch.object(Path,"home",return_value=self.home))
        self.run=stack.enter_context(patch.object(install,"run"))
    def test_source_zip_with_no_executable_bits(self):
        src=self.home/'extracted source'
        for name in (install.PKG/'manifest.txt').read_text().splitlines():
            target=src/name
            target.parent.mkdir(parents=True,exist_ok=True)
            target.write_bytes((install.SRC/name).read_bytes())
            target.chmod(0o600)
        with patch.object(install,'SRC',src):
            install.stage(self.place)
        for name in install.LAUNCHERS:
            self.assertTrue(os.access(self.place/name,os.X_OK),name)
        self.assertFalse(os.access(self.place/'ui.js',os.X_OK))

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

    def test_update_refreshes_only_bundled_provider_defaults(self):
        install.stage(self.place)
        conf=self.place/"search_providers.json"
        expected=conf.read_bytes()
        conf.write_bytes(b'[{"endpoint":"https://example.org"}]')
        with patch.object(install,"_PREVIOUS_SEARCH_CONFIGS",{install.digest(conf)}):
            install.stage(self.place)
        self.assertEqual(conf.read_bytes(),expected)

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
            self.assertFalse(set(Path(name).parts)&{"data","logs","cache","__pycache__","tools-venv","portrait-venv","studio-models","private","work"})
            self.assertNotIn(path.suffix,{".key",".pem",".apk",".sqlite",".db",".bin",".gguf",".onnx",".whl",".p12"})

    def invoke(self, *args, free=400_000_000_000):
        self.run.reset_mock()
        with contextlib.ExitStack() as stack:
            stack.enter_context(patch.object(sys,"argv",["setup",*args]))
            calls={name:stack.enter_context(patch.object(install,name)) for name in
                   ("check_system","stage","tools","voice","images","image_runtime","setup_video","setup_phone","companion")}
            calls["gemma"]=stack.enter_context(patch.object(gemma,"install"))
            self.messages=stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
            stack.enter_context(patch.object(install.shutil,"disk_usage",return_value=Mock(free=free)))
            install.main()
            return calls

    def test_fresh_low_space_prevents_download(self):
        with self.assertRaisesRegex(SystemExit,"larger disk"):
            self.invoke(free=180_000_000_000)
        self.run.assert_not_called()

    def test_bare_setup_installs_every_desktop_feature(self):
        calls=self.invoke()
        self.assertIn("247 GB",self.messages.getvalue())
        root=self.home/".local/share/qwen-desk-kit"
        calls["check_system"].assert_called_once_with(True,video=True)
        calls["gemma"].assert_called_once_with(root,install.run,install.fetch)
        for name in ("tools","voice","images","stage"):calls[name].assert_called_once_with(root)
        calls["setup_video"].assert_called_once_with(root,images=True,video=True,source_models=True,omni_turbo=True)
        calls["setup_phone"].assert_not_called()
        calls["companion"].assert_called_once_with(root)
        self.run.assert_any_call(root/"portrait-venv/bin/python","-B","-m","unittest","-q","test_person_matte","test_video_edit_worker",cwd=root)
        self.run.assert_any_call(root/"engine/staging/bootstrap.sh","qwen4")
        self.run.assert_any_call(root/"engine/select.sh","qwen4")
        prepare=[c for c in self.run.call_args_list if c.args[0]==root/"engine/staging/prepare.sh"]
        self.assertEqual([c.args[1] for c in prepare],["qwen4"])
        self.assertEqual(prepare[0].kwargs["env"]["STRATA_PLAN_ONLY"],"0")
        self.assertEqual(json.loads((install.SRC/"engine/gemma.json").read_text())["context"],16384)
        self.assertIn("--ctx-size 16384",(install.SRC/"engine/gemma-start.sh").read_text())
        self.assertIn("--context 16384",(install.SRC/"engine/staging/prepare.sh").read_text())

    def test_optional_models_respect_opt_outs_and_disk_estimates(self):
        for images,video,wan,omni in product((False,True),repeat=4):
            with self.subTest(images=images,video=video,wan=wan,omni=omni):
                args=["--prefix",str(self.place)]
                args.append("--with-source-models" if wan else "--skip-source-models")
                args.append("--with-omni-turbo" if omni else "--skip-omni-turbo")
                if not images:args.append("--skip-images")
                if not video:args.append("--skip-video")
                calls=self.invoke(*args)
                estimate=125+(23+13*omni)*images+(66+20*wan)*video
                self.assertIn(f"about {estimate} GB",self.messages.getvalue())
                self.assertEqual('Wan 2.2 A14B' in self.messages.getvalue(),wan and video)
                self.assertEqual('Omni Turbo' in self.messages.getvalue(),omni and images)
                if images or video:
                    calls["setup_video"].assert_called_once_with(self.place,images=images,video=video,
                                                                  source_models=wan and video,omni_turbo=omni and images)
                else:calls["setup_video"].assert_not_called()

    def test_media_combinations_and_opt_outs(self):
        for images,video in ((True,True),(True,False),(False,True),(False,False)):
            with self.subTest(images=images,video=video):
                args=["--prefix",str(self.place),"--skip-gemma","--skip-voice"]
                if not images:args.append("--skip-images")
                if not video:args.append("--skip-video")
                calls=self.invoke(*args)
                estimate=70+36*images+86*video
                self.assertIn(f"about {estimate} GB",self.messages.getvalue())
                self.assertEqual('Klein 4B and 9B' in self.messages.getvalue(),images)
                self.assertEqual('portrait models for noncommercial research' in self.messages.getvalue(),images)
                self.assertEqual('both LTX 2.3' in self.messages.getvalue(),video)
                self.assertEqual(calls["images"].called,images)
                self.assertEqual(calls["image_runtime"].called,video and not images)
                calls["check_system"].assert_called_once_with(True,video=video)
                if images or video:
                    calls["setup_video"].assert_called_once_with(self.place,images=images,video=video,source_models=video,omni_turbo=images)
                else:calls["setup_video"].assert_not_called()
                calls["gemma"].assert_not_called()
                calls["voice"].assert_not_called()

    def test_planning_checks_and_staging_do_not_fetch_chat_weights(self):
        for flag in ("--check","--plan","--stage-only"):
            with self.subTest(flag=flag):
                calls=self.invoke("--with-gemma","--with-omni-turbo","--with-source-models",flag)
                calls["gemma"].assert_not_called()
                calls["setup_phone"].assert_not_called()
                calls["companion"].assert_not_called()
                if flag!="--stage-only":
                    for name in ("tools","images","voice","setup_video"):calls[name].assert_not_called()
                if flag=="--plan":
                    self.assertIn("about 247 GB",self.messages.getvalue())
                if flag=="--check":
                    calls["check_system"].assert_called_once_with(False,video=True)
                    calls["stage"].assert_not_called()
                    self.run.assert_not_called()
                prepare=[c for c in self.run.call_args_list if str(c.args[0]).endswith("prepare.sh")]
                self.assertEqual([c.kwargs["env"]["STRATA_PLAN_ONLY"] for c in prepare],["1"] if flag=="--plan" else [])
                self.assertFalse(any("systemctl" in str(c.args) for c in self.run.call_args_list))

    def test_old_flags_and_mutual_exclusion(self):
        for model in ("both","llama","gyro"):
            with self.subTest(model=model):
                calls=self.invoke("--with-gemma","--phone","--model",model,"--prefix",str(self.place))
                calls["gemma"].assert_called_once_with(self.place,install.run,install.fetch)
                calls["setup_phone"].assert_called_once_with(self.place)
                self.run.assert_any_call(self.place/"engine/select.sh","qwen4" if model=="both" else model)
                prepare=[c.args[1] for c in self.run.call_args_list if str(c.args[0]).endswith("prepare.sh")]
                self.assertEqual(prepare,{"both":["qwen4","gyro"],"gyro":["gyro"],"llama":[]}[model])
        with contextlib.redirect_stderr(io.StringIO()),self.assertRaises(SystemExit):
            self.invoke("--with-gemma","--skip-gemma")
        self.run.assert_not_called()

    def test_bootstrap_and_alias(self):
        setup=install.PKG.parent/"setup"
        alias=install.PKG.parent/".setup"
        self.assertTrue(os.access(alias,os.X_OK) and os.access(setup,os.X_OK))
        self.assertFalse(alias.is_symlink())
        self.assertEqual(subprocess.check_output([alias,"--help"],cwd=self.home),
                         subprocess.check_output([setup,"--help"],cwd=self.home))
        subprocess.run(["/bin/bash","-n",setup],check=True)
        # Replace absolute system programs with fixture commands. No package manager runs.
        sandbox=self.home/"setup"
        script=setup.read_text().replace("/usr/bin/python3",str(self.home/"python3"))
        script=script.replace("/usr/bin/sudo",str(self.home/"sudo")).replace("/usr/bin/su ",str(self.home/"su")+" ")
        script=script.replace("/usr/bin/apt-get",str(self.home/"apt-get"))
        script=script.replace("source /etc/os-release","ID=debian; VERSION_ID=13").replace("(( EUID == 0 ))","false")
        sandbox.write_text(script)
        stub=self.home/"stub"
        stub.write_text('#!/bin/bash\necho "${0##*/} $*" >> calls\nif [[ "$*" == *"install "* ]]; then ln -s stub python3; fi\n')
        stub.chmod(0o700)
        for name in ("sudo","su"):(self.home/name).symlink_to(stub)
        def run(*args):
            return subprocess.run(["/bin/bash",sandbox,*args],capture_output=True,text=True)
        self.assertNotEqual(run("--check").returncode,0)
        self.assertEqual(run("--help").returncode,0)
        log=self.home/"calls"
        self.assertFalse(log.exists())
        for command in ("sudo","su"):
            result=run("--skip-images")
            self.assertEqual(result.returncode,0,result.stderr)
            lines=log.read_text().splitlines()
            self.assertTrue(lines[0].startswith(command+" "))
            self.assertIn("apt-get update",lines[0])
            self.assertIn("install --no-install-recommends --no-remove python3"," ".join(lines))
            self.assertEqual(lines[-1],"python3 -B -I packaging/install.py --skip-images")
            log.unlink()
            (self.home/"python3").unlink()
            (self.home/command).unlink()

    def test_packages_and_media_probes(self):
        with patch.object(install.subprocess,"check_output",return_value="one i386 installed\ntwo amd64 installed\nthree all installed\nfour amd64 config-files\n"):
            self.assertEqual(install.installed_packages(),{"two","three"})
        packages=set(install.missing_packages(set(),True))
        self.assertTrue({"ffmpeg","gstreamer1.0-libav","gstreamer1.0-plugins-good","gstreamer1.0-plugins-bad",
                         "gstreamer1.0-plugins-base","python3","python3-venv","pipewire-audio","pulseaudio-utils",
                         "gir1.2-webkit2-4.1","dbus-user-session","libpam-systemd","xdg-desktop-portal-gnome",
                         "fonts-liberation","fonts-noto-core","fonts-dejavu-core","tzdata"}<=packages)
        with patch.dict(os.environ,{"XDG_CURRENT_DESKTOP":"KDE"}):
            self.assertNotIn("xdg-desktop-portal-gnome",install.missing_packages({"xdg-desktop-portal-kde"},True))
        for backend in ("pulseaudio","pipewire-pulse"):
            missing=install.missing_packages({backend},False)
            self.assertNotIn("pipewire-audio",missing)
            self.assertIn("ffmpeg",missing)
            self.assertNotIn("gstreamer1.0-libav",missing)
        av=b'{"streams":[{"codec_name":"h264"},{"codec_name":"aac","sample_rate":"48000"}]}'
        with patch.object(subprocess,"check_output",side_effect=[b"clip",av]) as probe:
            install.check_video(playback=False)
            self.assertEqual(probe.call_count,2)
            self.run.assert_not_called()
        with patch.object(subprocess,"check_output",side_effect=[b"clip",av]) as probe:
            install.check_video()
            cmd=probe.call_args_list[0].args[0]
            for value in ("libx264","aac","48000"):self.assertIn(value,cmd)
            self.assertIn("anullsrc=r=48000:cl=stereo:d=0.2",cmd)
            self.assertEqual(probe.call_args_list[1].kwargs["input"],b"clip")
            for element in ("avdec_h264","avdec_aac","aacparse","audioconvert","audioresample"):
                self.assertIn(element,self.run.call_args.args[-1])
        for invalid in (av.replace(b'h264',b'unknown'),av.replace(b'aac',b'mp3'),
                        av.replace(b'48000',b'44100'),b'{"streams":[{"codec_name":"h264"}]}'):
            with patch.object(subprocess,"check_output",side_effect=[b"clip",invalid]),self.assertRaises(SystemExit):
                install.check_video()

    def test_dependency_install_and_check_paths(self):
        with patch.object(install,"installed_packages",return_value=set()),patch.object(install,"install_packages") as apt, \
                patch.object(os,"getuid",return_value=1000),patch.object(install.platform,"freedesktop_os_release",return_value={"ID":"debian","VERSION_ID":"13"}), \
                patch.object(install.platform,"machine",return_value="x86_64"),patch.object(sys,"version_info",(3,13,1)):
            with self.assertRaisesRegex(SystemExit,"Missing Debian packages"):install.check_system(False)
            apt.assert_not_called()
            with self.assertRaisesRegex(SystemExit,"Missing after apt"):install.check_system(True)
            apt.assert_called_once()
        for sudo in (True,False):
            self.run.reset_mock()
            with patch.object(Path,"exists",return_value=sudo):install.install_packages(["ffmpeg"])
            calls=self.run.call_args_list
            self.assertEqual(len(calls),2 if sudo else 1)
            self.assertEqual(calls[0].args[0],"/usr/bin/sudo" if sudo else "/usr/bin/su")
            self.assertIn("update",str(calls[0]))
            self.assertIn("--no-remove",str(calls[-1]))

    def test_checked_links_are_never_written_or_replaced(self):
        target=self.home/"drive"
        target.write_bytes(b"verified")
        target.chmod(0o600)
        link=self.home/"weight"
        link.symlink_to(target)
        sha=install.digest(target)
        install.fetch(link,sha,"https://example.invalid")
        for invalid in ("changed","unmounted"):
            if invalid=="changed":target.write_bytes(b"other")
            else:target.unlink()
            with self.assertRaisesRegex(SystemExit,"linked"):install.fetch(link,sha,"https://example.invalid")
            self.assertTrue(link.is_symlink())
        target.write_bytes(b"keep")
        (self.home/"part.part").symlink_to(target)
        with self.assertRaisesRegex(SystemExit,"partial"):install.fetch(self.home/"part",sha,"https://example.invalid")
        self.assertEqual(target.read_bytes(),b"keep")
        self.run.assert_not_called()

    def test_linked_qwen_preparation(self):
        engine=self.place/"engine"
        (engine/"config").mkdir(parents=True)
        (engine/"qwen4.json").write_text(json.dumps({"context":16384,"model":install._QWEN_PROFILE}))
        plan={"model_name":install._QWEN_PROFILE,"host":"127.0.0.1","port":18766,"backend":"hip",
              "offline":True,"args":["--max-context","16384"]}
        (engine/"config/qwen4-run.json").write_text(json.dumps(plan))
        target=self.home/"verified"
        target.write_bytes(b"verified")
        target.chmod(0o600)
        links={name:install.digest(target) for name in install._QWEN_FILES}
        for name in links:
            path=engine/"models"/name
            path.parent.mkdir(parents=True,exist_ok=True)
            path.symlink_to(target)
        with patch.object(install,"_QWEN_FILES",links),contextlib.redirect_stdout(io.StringIO()):
            self.assertTrue(install.linked_qwen(self.place))
            target.unlink()
            with self.assertRaisesRegex(SystemExit,"linked"):install.linked_qwen(self.place)
        self.run.assert_not_called()

    def test_adopt_only_exact_private_legacy_integration_and_keep_selection(self):
        base=self.home/".local/share/qwen-desk-kit"
        root=base/"LocalAI"
        for name in ("engine","data"):
            (root/name).mkdir(mode=0o700,parents=True)
        root.chmod(0o700)
        for name in ("web.key","engine.key","local.sqlite"):
            path=root/"data"/name
            path.write_bytes(b"x"*64)
            path.chmod(0o600)
        for name in install.INTEGRATION:
            text=(install.SRC/name).read_text().replace("@APP_DIR@",str(root))
            (root/name).write_text(text)
            (root/name).chmod(0o600)
            dest=install.integration_path(name)
            dest.parent.mkdir(parents=True,exist_ok=True)
            dest.write_text(text)
            dest.chmod(0o600)
        (root/"engine/gemma.json").write_text("{}")
        (root/"engine/config.json").symlink_to("gemma.json")
        self.assertEqual(install.prefix_for(None),root)
        self.invoke()
        self.assertFalse(any(str(c.args[0]).endswith("select.sh") for c in self.run.call_args_list))
        self.invoke("--model","qwen4")
        self.run.assert_any_call(root/"engine/select.sh","qwen4")
        self.assertEqual((root/"data/local.sqlite").read_bytes(),b"x"*64)
        dest.write_text("changed")
        self.assertEqual(install.prefix_for(None),base)
        with self.assertRaises(SystemExit):install.check_prefix(root)

    def test_portrait_runtime_wheels_and_model_pins(self):
        lock=install.PKG/"portrait-requirements.lock"
        lines=[s for s in lock.read_text().splitlines() if s and not s.startswith("#")]
        for line in lines:self.assertRegex(line,r"^[a-z0-9-]+==[0-9.]+ --hash=sha256:[a-f0-9]{64}$")
        self.assertCountEqual([s.split("==")[0] for s in lines],
                              ["flatbuffers","numpy","onnxruntime","opencv-python-headless","packaging","pillow","protobuf"])
        self.place.mkdir()
        env=self.place/"portrait-venv"
        studio=self.place/"studio-models"
        python=env/"bin/python"
        pip=(python,"-I","-m","pip","--disable-pip-version-check")
        with patch.object(install,"fetch") as fetch, contextlib.redirect_stdout(io.StringIO()):
            install.portraits(self.place)
            for path in (env,studio):
                self.assertTrue(path.is_dir())
                self.assertEqual(path.stat().st_mode & 0o077,0)
            self.run.assert_any_call("/usr/bin/python3","-m","venv",env)
            self.run.assert_any_call(*pip,"install","--no-cache-dir","--only-binary=:all:","--require-hashes","-r",lock)
            self.run.assert_any_call(*pip,"check")
            self.run.assert_any_call(python,"-BI","-c","import cv2, numpy, onnxruntime, PIL")
            self.assertEqual(fetch.call_count,8)
            for record in fetch.call_args_list:
                dest,sha,url=record.args
                self.assertEqual(dest.parent,studio)
                self.assertEqual(dest.suffix,".onnx")
                self.assertRegex(sha,r"^[a-f0-9]{64}$")
                if dest.name=="modnet.onnx":
                    self.assertRegex(url,r"^https://huggingface\.co/Xenova/modnet/resolve/[a-f0-9]{40}/onnx/model\.onnx$")
                else:
                    self.assertTrue(url.startswith("https://") and url.endswith("/"+dest.name))
            python.parent.mkdir()
            python.symlink_to("/usr/bin/python3")
            self.run.reset_mock()
            install.portraits(self.place)
            self.assertEqual(self.run.call_args_list[0].args[0],python)

    def test_portrait_directories_checked_before_setup_or_download(self):
        install.stage(self.place)
        external=self.home/"external"
        external.mkdir()
        with patch.object(install,"fetch") as fetch:
            for name in ("studio-models","portrait-venv","portrait-venv/bin","portrait-venv/lib","portrait-venv/pyvenv.cfg"):
                with self.subTest(name=name):
                    dest=self.place/name
                    dest.parent.mkdir(exist_ok=True)
                    dest.symlink_to(external)
                    self.run.reset_mock()
                    with self.assertRaises(SystemExit):install.check_prefix(self.place)
                    with self.assertRaises(SystemExit):install.portraits(self.place)
                    self.run.assert_not_called()
                    dest.unlink()
            with patch.object(install.runpy,"run_path",return_value={
                    "ASSETS":{"../escaped.onnx":("0"*64,"https://example.invalid/escaped.onnx")}}):
                with self.assertRaisesRegex(SystemExit,"Invalid portrait"):install.portraits(self.place)
            fetch.assert_not_called()
            self.assertFalse(any(external.iterdir()))

    def test_shared_runtime_and_media_installer(self):
        (self.place/"pictures").mkdir(parents=True)
        (self.place/"cache").mkdir()
        with zipfile.ZipFile(self.place/"cache/sd-cli.zip","w") as archive:
            for name in ("sd-cli","libtest.so.1","LICENSE","ignored"):archive.writestr("folder/"+name,b"fixture")
        with patch.object(install,"fetch") as fetch, patch.object(install,"portraits") as portraits:
            install.images(self.place)
            portraits.assert_called_once_with(self.place)
            self.assertEqual(fetch.call_count,2)
            fetch.assert_any_call(self.place/"pictures/sd_turbo.safetensors",*install.SD_MODEL)
            self.assertTrue(os.access(self.place/"pictures/sd-cli",os.X_OK))
            self.assertFalse((self.place/"pictures/ignored").exists())
        media=Mock()
        with patch.dict(sys.modules,{"video":media}):
            install.setup_video(self.place,images=False,video=True)
            media.install.assert_called_once_with(self.place,images=False,video=True,source_models=False,omni_turbo=False)
            install.setup_video(self.place,images=True,video=False,omni_turbo=True)
            media.install.assert_called_with(self.place,images=True,video=False,source_models=False,omni_turbo=True)


class MediaInstallerTests(unittest.TestCase):
    def setUp(self):
        import video
        self.media=video
        self.folder=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path=self.folder/'model.gguf'
        self.payload=b'complete verified model'
        self.pin=(len(self.payload),hashlib.sha256(self.payload).hexdigest(),'https://example.invalid/fixture')
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))

    def test_artifacts_are_pinned_to_public_https_revisions(self):
        studio=self.media.STUDIO_ASSETS
        self.assertEqual({key:len(rows) for key,rows in studio.items()},{'klein9':2,'ltx':5,'ltx-open':5,'omni8':5})
        self.assertEqual(set(self.media.SOURCE_ASSETS),{'wan14'})
        wan=self.media.SOURCE_ASSETS['wan14']
        self.assertEqual([r[0] for r in wan],['Wan2.2-I2V-A14B-LowNoise-Q4_K_M.gguf',
            'Wan2.2-I2V-A14B-HighNoise-Q4_K_M.gguf','wan_2.1_vae.safetensors'])
        self.assertEqual(sum(r[1] for r in wan),19_557_273_110)
        omni=studio['omni8']
        self.assertCountEqual([r[0] for r in omni],['qwen-image-2.1-step90000-Q5_K_M.gguf',
            'qwen_image_2.1_vae_bf16.safetensors','Qwen3VL-8B-Instruct-Q4_K_M.gguf',
            'mmproj-Qwen3VL-8B-Instruct-F16.gguf','chatrlabs-omni-turbo-8step-fp32.safetensors'])
        self.assertEqual(sum(r[1] for r in omni),12_746_016_408)
        files=(*self.media.ASSETS,*self.media.EDIT_ASSETS,*studio['klein9'],*studio['ltx'],*studio['ltx-open'],*wan,*omni)
        self.assertEqual(len(files),26)
        self.assertEqual(sum(r[1] for r in studio['klein9']),11_467_316_992)
        self.assertEqual(sum(r[1] for r in (*studio['ltx'],*studio['ltx-open'])),47_672_921_428)
        self.assertEqual(len({name for name,*_ in files}),len(files))
        for name,size,digest,url in files:
            self.assertEqual(name,Path(name).name)
            self.assertGreater(size,1_000_000)
            self.assertRegex(digest,r'^[0-9a-f]{64}$')
            self.assertRegex(url,r'^https://huggingface\.co/[A-Za-z0-9._-]+/[A-Za-z0-9._-]+/resolve/[a-f0-9]{40}/')

    def test_resume_and_recheck(self):
        partial=self.path.with_name(self.path.name+'.part')
        partial.write_bytes(self.payload[:6])
        def transfer(cmd):
            self.assertEqual(cmd[-2],partial)
            self.assertIn('--continue-at',cmd)
            self.assertIn('--proto-redir',cmd)
            with partial.open('ab') as stream:stream.write(self.payload[6:])
            return subprocess.CompletedProcess(cmd,0)
        with patch.object(self.media.subprocess,'run',side_effect=transfer) as curl:
            self.media.fetch(self.path,*self.pin)
            self.media.fetch(self.path,*self.pin)
            curl.assert_called_once()
        self.assertEqual(self.payload,self.path.read_bytes())
        self.assertFalse(partial.exists())

    def test_completed_partial_and_external_links(self):
        self.path.with_name(self.path.name+'.part').write_bytes(self.payload)
        with patch.object(self.media.subprocess,'run') as curl:
            self.media.fetch(self.path,*self.pin)
            link=self.folder/'external.gguf'
            link.symlink_to(self.path)
            self.media.fetch(link,*self.pin)
            self.path.write_bytes(b'changed')
            with self.assertRaises(SystemExit):self.media.fetch(link,*self.pin)
            self.assertEqual(self.path.read_bytes(),b'changed')
            self.path.unlink()
            with self.assertRaises(SystemExit):self.media.fetch(link,*self.pin)
            self.assertTrue(link.is_symlink())
            curl.assert_not_called()

    def test_corrupt_content_never_activated(self):
        def corrupt(cmd):
            cmd[-2].write_bytes(b'?'*len(self.payload))
            return subprocess.CompletedProcess(cmd,0)
        with patch.object(self.media.subprocess,'run',side_effect=corrupt) as curl:
            with self.assertRaises(SystemExit):self.media.fetch(self.path,*self.pin)
            self.assertEqual(curl.call_count,2)
            self.assertFalse(self.path.exists())

    def test_no_following_partial_symlinks(self):
        victim=self.folder/'unrelated'
        victim.write_bytes(b'unrelated file')
        self.path.with_suffix('.gguf.part').symlink_to(victim)
        with self.assertRaises(SystemExit):self.media.fetch(self.path,*self.pin)
        self.assertEqual(victim.read_bytes(),b'unrelated file')

    def test_each_media_option(self):
        for images,video in [(False,False),(False,True),(True,False),(True,True)]:
            with self.subTest(images=images,video=video),patch.object(self.media, '_install_group') as install_group, \
                 patch.object(self.media.subprocess,'check_output',return_value=b'vid_gen --sigmas --video-frames libx264 aac ') as probe, \
                 patch.object(self.media.shutil,'which',return_value='ffprobe'):
                self.media.install(self.folder,images=images,video=video)
                if not (images or video):
                    probe.assert_not_called()
                    install_group.assert_not_called()
                    continue
                self.assertEqual(install_group.call_count,int(images)+int(video)+1)
                if images:install_group.assert_any_call(self.folder/'image-models',self.media.EDIT_ASSETS)
                if video:install_group.assert_any_call(self.folder/'video-models',self.media.ASSETS)
                expected=set()
                if images:expected.update(self.media.STUDIO_ASSETS['klein9'])
                if video:
                    for profile in ('ltx','ltx-open'):expected.update(self.media.STUDIO_ASSETS[profile])
                directory,records=install_group.call_args.args
                self.assertEqual(directory,self.folder/'studio-models')
                self.assertCountEqual(records,expected)

    def test_omni_downloads_only_with_explicit_opt_in_and_images_enabled(self):
        studio=self.media.STUDIO_ASSETS
        image_flags=b'--llm_vision --lora-model-dir --ref-image --sigmas'
        video_flags=b'vid_gen --sigmas --video-frames libx264 aac --init-img --high-noise-diffusion-model --high-noise-steps'
        for images,video,omni in product((False,True),repeat=3):
            help_text=(video_flags if video else b'')+b' '+(image_flags if images and omni else b'')
            with self.subTest(images=images,video=video,omni=omni),patch.object(self.media,'fetch') as fetch, \
                    patch.object(self.media.subprocess,'check_output',return_value=help_text), \
                    patch.object(self.media.shutil,'which',return_value='ffprobe'):
                self.media.install(self.folder,images=images,video=video,source_models=True,omni_turbo=omni)
                expected=[]
                if images:
                    expected.extend(studio['klein9'])
                    if omni:expected.extend(studio['omni8'])
                if video:
                    expected.extend(studio['ltx']+studio['ltx-open']+self.media.SOURCE_ASSETS['wan14'])
                directory=self.folder/'studio-models'
                self.assertCountEqual([c.args for c in fetch.call_args_list if c.args[0].parent==directory],
                                      [(directory/name,size,sha,url) for name,size,sha,url in expected])

    def test_omni_missing_renderer_flag_fails_before_download(self):
        flags={b'--llm_vision',b'--sigmas',b'--lora-model-dir',b'--ref-image'}
        for missing in flags:
            with self.subTest(missing=missing),patch.object(self.media,'_install_group') as groups, \
                    patch.object(self.media.subprocess,'check_output',return_value=b' '.join(flags-{missing})):
                with self.assertRaisesRegex(SystemExit,'Omni Turbo'):
                    self.media.install(self.folder,video=False,omni_turbo=True)
                groups.assert_not_called()

    def test_optional_wan_only_when_video_enabled(self):
        help_text=b'vid_gen --sigmas --video-frames libx264 aac --init-img --high-noise-diffusion-model --high-noise-steps'
        studio=self.media.STUDIO_ASSETS
        for images,video in [(False,True),(True,False),(True,True)]:
            with self.subTest(images=images,video=video),patch.object(self.media,'_install_group') as install_group, \
                    patch.object(self.media.subprocess,'check_output',return_value=help_text if video else b''), \
                    patch.object(self.media.shutil,'which',return_value='ffprobe'):
                self.media.install(self.folder,images=images,video=video,source_models=True)
                directory,records=install_group.call_args.args
                self.assertEqual(directory,self.folder/'studio-models')
                expected=studio['klein9'] if images else ()
                if video:expected+=studio['ltx']+studio['ltx-open']+self.media.SOURCE_ASSETS['wan14']
                self.assertCountEqual(records,expected)

    def test_optional_wan_missing_renderer_flag_fails_before_download(self):
        help_text=b'vid_gen --sigmas --video-frames --init-img --high-noise-diffusion-model'
        with patch.object(self.media,'_install_group') as groups, \
                patch.object(self.media.subprocess,'check_output',return_value=help_text):
            with self.assertRaisesRegex(SystemExit,'Wan 2.2 A14B'):
                self.media.install(self.folder,source_models=True)
            groups.assert_not_called()

    def test_studio_links_reused_with_no_download_or_engine_change(self):
        studio=self.folder/'studio-models'
        studio.mkdir(mode=0o700)
        external=self.folder/'mounted'
        external.write_bytes(self.payload)
        engine=self.folder/'engine'
        engine.mkdir()
        source=engine/'gemma.json'
        source.write_text('{}')
        (engine/'config.json').symlink_to(source.name)
        records={key:((key+'.gguf',*self.pin),) for key in ('klein9','ltx','ltx-open','omni8')}
        for key in records:(studio/(key+'.gguf')).symlink_to(external)
        with patch.object(self.media,'STUDIO_ASSETS',records),patch.object(self.media,'ASSETS',()), \
                patch.object(self.media,'EDIT_ASSETS',()),patch.object(self.media.subprocess,'run') as transfer, \
                patch.object(self.media.subprocess,'check_output',return_value=b'vid_gen --sigmas --video-frames libx264 aac --llm_vision --lora-model-dir --ref-image'), \
                patch.object(self.media.shutil,'which',return_value='ffprobe'):
            self.media.install(self.folder,omni_turbo=True)
            self.media.install(self.folder,images=False)
            external.write_bytes(b'changed')
            with self.assertRaisesRegex(SystemExit,'Unexpected media model'):
                self.media.install(self.folder)
            self.assertEqual(external.read_bytes(),b'changed')
            self.assertTrue(all((studio/(key+'.gguf')).is_symlink() for key in records))
            self.assertEqual((engine/'config.json').readlink(),Path(source.name))
            self.assertEqual(source.read_text(),'{}')
            transfer.assert_not_called()

    def test_reject_linked_directory_and_lock(self):
        external=self.folder/'mounted'
        external.mkdir(mode=0o700)
        studio=self.folder/'studio-models'
        studio.symlink_to(external,target_is_directory=True)
        with patch.object(self.media,'fetch') as fetch:
            with self.assertRaisesRegex(SystemExit,'private directory'):
                self.media._install_group(studio,self.media.STUDIO_ASSETS['ltx'])
            self.assertFalse(any(external.iterdir()))
            studio.unlink()
            studio.mkdir(mode=0o700)
            lock=studio/'.setup.lock'
            lock.symlink_to(external/'unexpected')
            with self.assertRaisesRegex(SystemExit,'lock'):
                self.media._install_group(studio,self.media.STUDIO_ASSETS['klein9'])
            self.assertFalse(any(external.iterdir()))
            fetch.assert_not_called()

    def test_missing_aac_blocks_video_before_downloading(self):
        with patch.object(self.media.subprocess,'check_output',return_value=b'vid_gen --sigmas --video-frames libx264 '), \
                patch.object(self.media.shutil,'which',return_value='ffprobe'),patch.object(self.media,'fetch') as fetch:
            with self.assertRaisesRegex(SystemExit,'AAC'):self.media.install(self.folder)
            fetch.assert_not_called()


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

    def test_external_weights_checked_before_adoption_or_reuse(self):
        self.addCleanup(os.umask,os.umask(0o077))
        dest=gemma.folder(self.root/"gemma")
        runtime=gemma.folder(self.root/"runtime")
        expected={}
        for name in (gemma.MODEL,gemma.PROJECTOR):
            weight=self.root/name
            weight.write_text("fixture-"+name)
            expected[name]=gemma.digest(weight)
            (dest/name).symlink_to(weight)
        server=runtime/"llama-server"
        server.write_bytes(b"fixture")
        server.chmod(0o700)
        (runtime/"alias").hardlink_to(server)
        files={p.name:gemma.digest(p) for p in runtime.iterdir()}
        key=hashlib.sha256(json.dumps(files,sort_keys=True).encode()).hexdigest()
        with patch.object(gemma,"_ORIGINAL",expected),patch.object(gemma,"_ORIGINAL_RUNTIME",key):
            self.assertTrue(gemma.original_install(dest,runtime))
            self.assertFalse((dest/gemma.MARKER).exists())
            (runtime/"untrusted").write_bytes(b"fixture")
            with self.assertRaisesRegex(SystemExit,"runtime"):gemma.original_install(dest,runtime)
            (dest/gemma.MARKER).write_text(json.dumps({"pin":gemma.REV,"files":expected}))
            self.assertFalse(gemma.original_install(dest,runtime))
            self.assertTrue(gemma.prepared(dest,gemma.REV,set(expected)))
            (self.root/gemma.MODEL).unlink()
            with self.assertRaisesRegex(SystemExit,"drive"):gemma.prepared(dest,gemma.REV,set(expected))
        self.assertTrue((dest/gemma.MODEL).is_symlink())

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
