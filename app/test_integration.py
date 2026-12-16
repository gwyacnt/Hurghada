"""Desktop registration and rollback with synthetic unit files and no running services."""
import contextlib, io, sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch, call
import integration
import workflows

class Registration(unittest.TestCase):
    def setUp(self):
        stack=self.stack=contextlib.ExitStack()
        self.addCleanup(stack.close)
        root=Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.app=root/'application'
        self.app.mkdir()
        self.data=self.app/'data/local.sqlite'
        self.data.parent.mkdir()
        self.data.write_bytes(b'preserve this placeholder')
        self.units={k:root/'user'/k for k in integration.ITEMS}
        for name in self.units:(self.app/name).write_text('test: '+name)
        stack.enter_context(patch.object(integration,'ROOT',self.app))
        stack.enter_context(patch.object(integration,'ITEMS',self.units))
        self.invoke=stack.enter_context(patch.object(integration,'call'))
        stack.enter_context(patch.object(integration.subprocess,'run')).return_value.stdout=b'(false,)'
        stack.enter_context(patch.object(workflows,'list_workflows',return_value=[]))
        stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
    def execute(self,action):
        with patch.object(sys,'argv',['integration.py', action]):integration.main()
    def test_roundtrip(self):
        self.execute('restore');self.execute('restore')
        self.assertTrue(all(path.read_text()=='test: '+name for name,path in self.units.items()))
        self.execute('remove')
        self.assertFalse(any(path.exists() for path in self.units.values()))
        self.assertEqual(self.data.read_bytes(),b'preserve this placeholder')
        self.execute('restore')
        self.assertTrue(all(p.exists() for p in self.units.values()))
    def test_conflicting_files(self):
        self.execute('restore')
        self.units['local-ai.service'].write_text('edited by owner')
        self.invoke.reset_mock()
        with self.assertRaises(SystemExit):self.execute('remove')
        self.assertTrue(all(p.exists() for p in self.units.values()))
        self.invoke.assert_not_called()
    def test_dangling_link(self):
        unit=self.units['local-ai-engine.service']
        unit.parent.mkdir(parents=True,exist_ok=True)
        unit.symlink_to(self.app/'absent')
        with self.assertRaises(SystemExit):self.execute('restore')
        self.assertTrue(unit.is_symlink())
        self.invoke.assert_not_called()

if __name__=='__main__':unittest.main()
