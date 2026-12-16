import sqlite3,contextlib,json,unittest,tempfile,subprocess
from pathlib import Path
from unittest.mock import patch,call
import model_profiles as profiles
import features,chat,server

class ModeSettings(unittest.TestCase):
    def setUp(self):
        self.c=sqlite3.connect(':memory:')
        self.addCleanup(self.c.close)
        self.c.execute('CREATE TABLE preferences(id TEXT PRIMARY KEY, value TEXT NOT NULL)')
        self.c.execute("INSERT INTO preferences VALUES('web','\"on\"')")
        self.options=[{'id':i} for i in ('qwen4','gemma')]
        self.id='qwen4'
        stack=contextlib.ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.object(profiles,'selected',side_effect=lambda:self.id))
        self.start=stack.enter_context(patch.object(profiles,'load',side_effect=self.load))
        stack.enter_context(patch.object(features,'online',return_value=True))
    def load(self,name):self.id=name
    def test_remembers_both_choices_and_preserves_non_model_settings(self):
        d=profiles.apply(self.c,{'active':'unrestricted'},self.options)
        self.assertEqual(self.id,'gemma')
        self.assertEqual(d,profiles.read(self.c))
        self.assertEqual(chat.preferences(self.c)['web'],'on')
        profiles.apply(self.c,{'normal':'gemma','unrestricted':'qwen4'},self.options)
        self.assertEqual(self.id,'qwen4')
        profiles.apply(self.c,{'active':'normal'},self.options)
        self.assertEqual(self.id,'gemma')
        self.assertEqual(profiles.read(self.c),dict(active='normal',normal='gemma',unrestricted='qwen4'))
    def test_same_choice_does_not_reload(self):
        profiles.apply(self.c,{'active':'unrestricted','unrestricted':'qwen4'},self.options)
        self.assertEqual(profiles.read(self.c)['active'],'unrestricted')
        self.start.assert_not_called()
    def test_rejects_unknown_or_missing_profile(self):
        for d in [{'active':'full'},{'normal':'/tmp/model'},{'id':'custom'},{'active':'unrestricted'},{'active':[]},{'normal':{}}]:
            with self.assertRaises(ValueError):profiles.apply(self.c,d,self.options[:1])
        self.start.assert_not_called()
        self.assertEqual(profiles.read(self.c)['active'],'normal')
    def test_rolls_back_after_failed_load(self):
        def fail(name):
            self.id=name
            if name=='gemma':raise ValueError()
        self.start.side_effect=fail
        with self.assertRaises(ValueError):profiles.apply(self.c,{'active':'unrestricted'},self.options)
        self.assertEqual(self.start.call_args_list,[call('gemma'),call('qwen4')])
        self.assertEqual(profiles.read(self.c)['active'],'normal')
        self.assertEqual(self.id,'qwen4')
    def test_no_switch_while_busy(self):
        with chat.lock,self.assertRaises(ValueError):
            server.api(self.c,'profiles',dict(active='unrestricted'))
        self.start.assert_not_called()
    def test_mismatch_rejects_send_before_saving_or_starting_job(self):
        for d in [dict(expectedProfile='unrestricted'),dict(expectedModel='gemma')]:
            with self.assertRaisesRegex(ValueError,'another client'):chat.begin(self.c,d)
            self.assertFalse(chat.lock.locked())
    def test_profile_preference_cannot_be_set_by_plain_settings(self):
        server.choice(self.c,{'modelProfiles':{'active':'unrestricted'}})
        self.assertEqual(profiles.read(self.c)['active'],'normal')

class ExternalProfile(unittest.TestCase):
    def test_absent_weight_cannot_be_selected(self):
        import shutil
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)
            for file in ('select.sh','gemma-start.sh','gemma.json'):
                shutil.copy2(Path(__file__).parent/'engine'/file,p/file)
            self.assertNotIn('gemma',subprocess.check_output([p/'select.sh','--list'],text=True))
            runtime=p/'llama-vulkan'
            runtime.mkdir()
            binary=runtime/'llama-server'
            binary.write_text('#!/bin/sh\nexit 99\n')
            binary.chmod(0o700)
            files=p/'models/gemma4-12b'
            files.mkdir(parents=True)
            (files/'gemma-4-12B-it-uncensored-BF16.gguf').write_text('fixture')
            def installed():
                return subprocess.check_output([p/'select.sh','--list'],text=True).splitlines()
            self.assertNotIn('gemma',installed())
            (files/'mmproj-BF16.gguf').write_text('fixture')
            self.assertIn('gemma',installed())

    def test_noncausal_image_fits_in_a_single_physical_batch(self):
        # The Gemma unified encoder must process the entire image in one microbatch.
        import shlex
        launcher=(Path(__file__).parent/'engine/gemma-start.sh').read_text()
        args=shlex.split(launcher[launcher.index('exec "$runtime/llama-server"'):])
        size=lambda option: int(args[args.index(option)+1])
        self.assertGreaterEqual(size('--batch-size'),size('--ubatch-size'))
        self.assertGreaterEqual(size('--ubatch-size'),size('--image-max-tokens'))
        self.assertGreaterEqual(size('--image-max-tokens'),1120)
