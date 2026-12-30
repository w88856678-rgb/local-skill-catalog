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

    def test_body_and_comments_are_absent_from_both_output_modes(self):
        for folder, head in [('a', 'description: local\n...'), ('b', 'name: Oak # hidden-note\n--- # end')]:
            file = self.root / folder / 'SKILL.md'
            file.write_text('---\n' + head + '\nname: body-only\n---\n', encoding='utf8')
        result = self.cli('--counts-only', '--strict', '--explain-skips')
        self.assertEqual(result.returncode, 3)
        report = json.loads(result.stdout)
        self.assertEqual(report['definitions'], 1)
        self.assertEqual(report['skipped_by_reason']['invalid_header'], 1)
        self.assertNotIn('Oak', result.stdout)
        output = self.cli('-o', 'page.html', '--explain-skips')
        self.assertEqual(output.returncode, 0)
        page = (self.root / 'page.html').read_text(encoding='utf8')
        self.assertIn('Oak', page)
        for token in ['body-only', 'hidden-note', str(self.root)]:
            self.assertNotIn(token, result.stdout + result.stderr + output.stdout + output.stderr + page)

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

    def test_strict_detects_spacing_only_without_disclosing_the_titles(self):
        for folder, name in [('a', 'Stone Path'), ('b', 'Stone  Path')]:
            file = self.root / folder / 'SKILL.md'
            file.write_text('---\nname: ' + name + '\n---\n', encoding='utf8')
        strict = self.cli('--counts-only', '--strict')
        self.assertEqual(strict.returncode, 3)
        self.assertEqual(json.loads(strict.stdout), dict(
            definitions=2, unique_names=2, repeated_names=0, skipped=0, similar_name_groups=1))
        ordinary = self.cli('--counts-only')
        self.assertEqual(ordinary.returncode, 0)
        self.assertNotIn('similar_name_groups', json.loads(ordinary.stdout))
        for report in [ordinary, strict]:
            self.assertNotIn('Stone', report.stdout + report.stderr)
            self.assertEqual(report.stderr, '')

    def test_options_may_appear_between_roots_without_disclosing_them(self):
        other = self.root / 'extra-root'
        skill = other / 'alias'
        skill.mkdir(parents=True)
        (skill / 'SKILL.md').write_text('---\nname: Leaf\n---\nprivate-note', encoding='utf-8')
        counts = self.cli('--within-roots', str(other), '--counts-only')
        self.assertEqual(counts.returncode, 0)
        self.assertEqual(json.loads(counts.stdout)['definitions'], 3)
        self.assertEqual(counts.stderr, '')
        self.assertNotIn('Leaf', counts.stdout)
        dest = self.root / 'result.html'
        page = self.cli('-o', str(dest), str(other), '--within-roots')
        self.assertEqual(page.returncode, 0)
        text = dest.read_text(encoding='utf-8')
        self.assertIn('Leaf', text)
        for token in (str(self.root), 'extra-root', 'private-note'):
            self.assertNotIn(token, text + page.stdout + page.stderr)

    def test_invalid_arguments_do_not_echo_paths_or_unknown_options(self):
        secret = str(self.root / 'fictional-path')
        for options in [
            ('--counts-only', '--unknown-option', secret),
            ('--counts-only', '--strict=' + secret),
            ('-o', secret),
            ('-o', secret, '--counts-only'),
        ]:
            with self.subTest(mode=options[0]):
                response = self.cli(*options)
                self.assertEqual(response.returncode, 2)
                self.assertEqual(response.stdout, '')
                self.assertNotIn('fictional-path', response.stderr)
                self.assertNotIn(str(self.root), response.stderr)
                self.assertNotIn('unknown-option', response.stderr)
                self.assertNotIn('Traceback', response.stderr)
                self.assertFalse(Path(secret).exists())

    def test_separator_preserves_a_directory_that_looks_like_an_option(self):
        leaf = self.root / '--strict' / 'sample'
        leaf.mkdir(parents=True)
        (leaf / 'SKILL.md').write_text('---\nname: Twig\n---', encoding='utf-8')
        response = self.cli('--counts-only', '--', '--strict')
        self.assertEqual(response.returncode, 0)
        self.assertEqual(json.loads(response.stdout)['definitions'], 3)
        self.assertEqual(response.stderr, '')

    def test_empty_root_never_implicitly_scans_the_current_directory(self):
        script = str(Path(__file__).with_name('catalog.py').resolve())
        for roots in [('',), ('a', ''), ('--', '')]:
            with self.subTest(roots=roots):
                result = subprocess.run([sys.executable, script, '-o', 'index.html', *roots],
                                        cwd=self.root, capture_output=True, encoding='utf8')
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, '')
                self.assertNotIn(str(self.root), result.stderr)
                self.assertFalse((self.root / 'index.html').exists())
        self.assertEqual(self.cli('', '--counts-only').returncode, 2)
        self.assertEqual(self.cli('.', '--counts-only').returncode, 0)

    def test_reject_conflicting_destinations_before_creating_any_output(self):
        for flags in [('-o', 'first.html', '--output=second.html'),
                      ('--output', 'first.html', '-ofirst.html'),
                      ('--out', 'first.html')]:
            with self.subTest(flags=flags):
                result = self.cli(*flags)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, '')
                self.assertNotIn('first.html', result.stderr)
                self.assertNotIn('second.html', result.stderr)
                self.assertNotIn(str(self.root), result.stderr)
                self.assertEqual(list(self.root.glob('*.html')), [])
                self.assertEqual(list(self.root.glob('.catalog-*')), [])

    def test_optional_skip_breakdown_is_anonymous_and_matches_the_total(self):
        (self.root / 'a' / 'SKILL.md').write_text('---\ninvalid\n---\nprivate-lines', encoding='utf-8')
        with TemporaryDirectory() as outside:
            (self.root / 'outside-name').symlink_to(outside, target_is_directory=True)
            result = self.cli('--within-roots', '--strict', '--counts-only', '--explain-skips')
            self.assertEqual(result.returncode, 3)
            report = json.loads(result.stdout)
            self.assertEqual(report['skipped'], 2)
            self.assertEqual(report['skipped_by_reason'], dict(
                outside_roots=1, unresolved_link=0, invalid_header=1, unreadable=0))
            self.assertEqual(sum(report['skipped_by_reason'].values()), report['skipped'])
            self.assertNotIn('secret-plant', result.stdout)
            dest = self.root / 'report.html'
            output = self.cli('-o', str(dest), '--within-roots', '--explain-skips')
            self.assertEqual(output.returncode, 0)
            text = dest.read_text(encoding='utf-8')
            self.assertIn('超出指定目录 1 项', text)
            self.assertIn('名称或文件头无效 1 项', text)
            for token in [outside, str(self.root), 'private-lines', 'outside-name']:
                self.assertNotIn(token, text + result.stdout + result.stderr + output.stdout + output.stderr)
