"""Portable worker lifecycle checks, without weights or user input."""
import sys
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

import features as f
import portrait


class PortraitWorkerTests(unittest.TestCase):
    def setUp(self):
        root=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.multiple(f,ROOT=root,DATA=root/'data',GENERATED=root/'data/generated'))
        f.GENERATED.mkdir(parents=True)
        uploads=f.DATA/'uploads'
        uploads.mkdir()
        self.inputs=tuple(uploads/name for name in ('scene','reference'))
        for path in self.inputs:path.write_bytes(b'placeholder')
        runner=root/'portrait-venv/bin/python'
        runner.parent.mkdir(parents=True)
        runner.symlink_to(sys.executable)
        (root/'studio-models').mkdir()
        for name in portrait.ASSETS:
            (root/'studio-models'/name).touch()
        self.worker=root/'portrait_worker.py'

    def test_scoped_verified_result(self):
        self.worker.write_text("""import sys,pathlib
a,b,out,mode=sys.argv[1:]
assert pathlib.Path(a).name=='scene' and pathlib.Path(b).name=='reference' and mode=='source'
print('expression')
print('transfer')
print('verify')
pathlib.Path(out).write_bytes(b'image')
""")
        job={}
        checks=[]
        result=portrait.render(self.inputs,'source',job,lambda:checks.append(job['stage']))
        self.assertEqual(result.parent,f.GENERATED)
        self.assertEqual(result.read_bytes(),b'image')
        self.assertEqual(checks,['Transferring the face'])

    def test_failure_removes_partial_output(self):
        self.worker.write_text("""import sys,pathlib
pathlib.Path(sys.argv[3]).touch()
print('error No clear face.')
sys.exit(2)
""")
        with self.assertRaisesRegex(ValueError,'No clear face'):
            portrait.render(self.inputs,'destination',{},self.fail)
        self.assertFalse(any(f.GENERATED.iterdir()))

    def test_cancellation_reaps_process_and_removes_output(self):
        self.worker.write_text("""import sys,time,pathlib
pathlib.Path(sys.argv[3]).touch()
print('verify',flush=True)
time.sleep(20)
""")
        job={}
        with self.assertRaises(InterruptedError):
            portrait.render(self.inputs,'destination',job,lambda:job.update(cancel=True))
        self.assertFalse(any(f.GENERATED.iterdir()))

    def test_closed_inputs(self):
        outside=f.ROOT/'private'
        outside.touch()
        with patch.object(portrait,'_run') as worker:
            for refs,mode in ((self.inputs,'code'),((outside,*self.inputs[1:]),'source'),
                              (self.inputs[:1],'source'),(self.inputs[:1]*2,'destination')):
                with self.assertRaises(ValueError):
                    portrait.render(refs,mode,{},self.fail)
            worker.assert_not_called()
