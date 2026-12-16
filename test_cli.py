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

    def test_new_index_is_private_and_existing_output_kept(self):
        import os
        dest=self.root/'index.html'
        self.assertEqual(self.cli('-o',str(dest)).returncode,0)
        if os.name=='posix':
            self.assertEqual(dest.stat().st_mode & 0o077,0)
        dest.write_text('original',encoding='utf-8')
        self.assertNotEqual(self.cli('-o',str(dest)).returncode,0)
        self.assertEqual(dest.read_text(encoding='utf8'),'original')
        self.assertEqual(list(self.root.glob('.catalog-*')),[])

    def test_interrupted_write_leaves_no_index(self):
        from unittest.mock import patch
        from catalog import write_index
        dest=self.root/'interrupted.html'
        with patch('catalog.os.link',side_effect=OSError('full')):
            with self.assertRaises(OSError):
                write_index(dest,'test')
        self.assertFalse(dest.exists())
        self.assertEqual(list(self.root.glob('.catalog-*')),[])

    def test_empty_directory_produces_useful_local_page(self):
        empty = self.root/'empty'
        empty.mkdir()
        out = empty/'empty.html'
        from catalog import page,inventory
        text=page(*inventory([empty]))
        self.assertIn('未收录可用名称', text)
        self.assertNotIn(str(empty), text)
        self.assertNotIn('<li ',text)

    def test_strict_mode_returns_failure_without_printing_names(self):
        report=self.cli('--counts-only','--strict')
        self.assertEqual(report.returncode,3)
        self.assertEqual(json.loads(report.stdout)['definitions'],2)
        self.assertNotIn('secret-plant',report.stdout+report.stderr)
        (self.root/'b'/'SKILL.md').write_text('---\nname: sky\n---',encoding='utf8')
        self.assertEqual(self.cli('--counts-only','--strict').returncode,0)

    def test_strict_reports_ambiguous_groups_without_identifying_files(self):
        other = self.root / 'second'
        other.mkdir()
        for i, name in enumerate(('Garden', 'garden', 'ＧＡＲＤＥＮ', 'Shape', 'shape')):
            folder = other / str(i)
            folder.mkdir()
            (folder / 'SKILL.md').write_text('---\nname: ' + name + '\n---\nbody', encoding='utf-8')
        for folder in ('a', 'b'):
            (self.root / folder / 'SKILL.md').unlink()
        result = self.cli(str(other), str(other), '--within-roots', '--counts-only', '--strict')
        self.assertEqual(result.returncode, 3)
        self.assertEqual(json.loads(result.stdout), {
            'unique_names': 5, 'definitions': 5, 'repeated_names': 0,
            'similar_name_groups': 2, 'skipped': 0,
        })
        self.assertEqual(result.stderr, '')
        self.assertEqual(len(result.stdout.splitlines()), 1)

    def test_exact_duplicates_and_spelling_variants_are_counted_separately(self):
        def report():
            result = self.cli('--counts-only', '--strict')
            self.assertEqual(result.returncode, 3)
            return json.loads(result.stdout)

        self.assertEqual(report()['similar_name_groups'], 0)
        folder = self.root / 'extra'
        folder.mkdir()
        (folder / 'SKILL.md').write_text('---\nname: SECRET-PLANT\n---', encoding='utf-8')
        result = report()
        self.assertEqual(result['definitions'], 3)
        self.assertEqual(result['repeated_names'], 1)
        self.assertEqual(result['similar_name_groups'], 1)
