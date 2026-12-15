import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

class CliTests(unittest.TestCase):
    def setUp(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        for name in ('a','b'):
            folder=self.root/name
            folder.mkdir()
            (folder/'SKILL.md').write_text('---\nname: secret-plant\n---\nnot-public',encoding='utf8')

    def cli(self,*options):
        return subprocess.run([sys.executable,str(Path(__file__).with_name('catalog.py').resolve()),
            str(self.root),*options],cwd=self.root,capture_output=True,encoding='utf-8')

    def test_anonymous_counts_never_contain_names(self):
        response=self.cli('--counts-only')
        self.assertEqual(response.returncode,0)
        self.assertEqual(json.loads(response.stdout),
                         dict(unique_names=1,definitions=2,repeated_names=1,skipped=0))
        self.assertNotIn('secret-plant',response.stdout+response.stderr)
        self.assertEqual(len(list(self.root.iterdir())),2)
