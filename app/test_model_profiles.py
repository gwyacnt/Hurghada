"""Optional profiles should be selectable only when their user-owned runtime is present."""
from pathlib import Path
from unittest.mock import patch
import json,shutil,subprocess,tempfile,unittest
import online_research as web
import server,features

class Profiles(unittest.TestCase):
    def setUp(self):
        loc=tempfile.TemporaryDirectory()
        self.addCleanup(loc.cleanup)
        self.root=Path(loc.name)
        self.engine=self.root/'engine'
        self.engine.mkdir()
        (self.engine/'runtime').mkdir()
        (self.engine/'config').mkdir()
        for f in ('select.sh','start.sh','strata-start.sh','inkling.json','iq4.json'):
            shutil.copy2(Path(__file__).parent/'engine'/f,self.engine/f)

    def provision(self,name):
        folder=self.root/name
        folder.mkdir(mode=0o700)
        (folder/'config').mkdir()
        (folder/'bin').mkdir()
        runner=folder/'bin/strata'
        runner.write_text('#!/bin/bash\nset -eu\nprintf "%s\\n" "$@"\n')
        runner.chmod(0o700)
        (folder/'config'/(name+'-run.json')).write_text('{}')
        (self.engine/'config'/(name+'-runtime')).symlink_to(folder)
        return folder

    def listed(self):
        with patch.object(features,'ROOT',self.root):
            return {m['id'] for m in server.options()}

    def test_external_drives_disappear_cleanly(self):
        self.assertEqual(self.listed(),set())
        first=self.provision('inkling')
        self.assertEqual(self.listed(),{'inkling'})
        self.provision('iq4')
        self.assertEqual(self.listed(),{'inkling','iq4'})
        first.rename(first.with_name('offline'))
        self.assertEqual(self.listed(),{'iq4'})

    def test_no_switch_to_an_absent_runtime(self):
        for name in ('inkling','iq4','../fake'):
            p=subprocess.run([self.engine/'select.sh','--no-restart',name],capture_output=True)
            self.assertNotEqual(p.returncode,0)
        self.assertFalse((self.engine/'config.json').exists())

    def test_local_only_authenticated_start(self):
        (self.root/'data').mkdir()
        (self.root/'data/engine.key').write_text('a'*48)
        for name in ('iq4','inkling'):
            folder=self.provision(name)
            subprocess.run([self.engine/'select.sh','--no-restart',name],check=True)
            cmd=subprocess.check_output([self.engine/'start.sh'],text=True).splitlines()
            self.assertEqual(cmd[cmd.index('--host')+1],'127.0.0.1')
            self.assertEqual(cmd[cmd.index('--config')+1],str(folder/'config'/(name+'-run.json')))
            self.assertIn('--offline',cmd)
            self.assertNotIn('a'*48,cmd)
            folder.chmod(0o755)
            res=subprocess.run([self.engine/'start.sh'],capture_output=True)
            self.assertNotEqual(res.returncode,0)

    def test_inkling_separates_planning_and_answer_tokens(self):
        cfg=json.loads((self.engine/'inkling.json').read_text())
        with patch.object(features,'config',return_value=cfg),patch.object(features,'stream',return_value=('{}',[])) as stream:
            self.assertEqual(web._local('system','question',{},320,deliberate=768),'{}')
            body=stream.call_args.args[0]
            self.assertEqual(body['max_tokens'],1088)
            self.assertEqual(body['reasoning_budget_tokens'],768)
            self.assertEqual(body['reasoning_effort'],'medium')
            self.assertNotIn('tools',body)
