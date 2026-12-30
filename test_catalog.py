from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from catalog import inventory, page


class CatalogTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def create(self, folder, title):
        directory = self.root / folder
        directory.mkdir()
        (directory / 'SKILL.md').write_text(
            '---\nname: '+title+'\ndescription: never-copy-this\n---\nbody-is-private', encoding='utf8')
        return directory

    def test_alias_and_same_name(self):
        first = self.create('a', 'draw-shapes')
        self.create('b', 'draw-shapes')
        (self.root / 'alias').symlink_to(first, target_is_directory=True)
        names, missing = inventory([self.root, self.root])
        self.assertEqual((dict(names), missing), ({'draw-shapes': 2}, 0))

    def test_incomplete_metadata_is_not_a_name(self):
        folder = self.create('c', 'test')
        (folder / 'SKILL.md').write_text('---\nname: unfinished',encoding='utf8')
        self.create('d','<script>')
        self.assertEqual(inventory([self.root]), ({}, 2))

    def test_no_private_text_or_paths(self):
        self.create('private-folder', '"花园记录"')
        result = page(*inventory([self.root]))
        self.assertIn('花园记录',result)
        for word in ('private-folder', str(self.root), 'never-copy-this', 'body-is-private'):
            self.assertNotIn(word, result)

    def test_escape_untrusted_text(self):
        self.assertIn('&lt;strong&gt;',page({'<strong>':1},0))

    def test_stops_reading_at_the_end_of_the_header(self):
        from io import BytesIO
        from catalog import read_name
        stream = BytesIO(b'\xef\xbb\xbf---\r\nname: "Blue"\r\n---\r\nbody')
        self.assertEqual(read_name(stream),'Blue')
        self.assertEqual(stream.read(),b'body')

    def test_document_markers_stop_the_read_even_when_the_header_has_no_name(self):
        from io import BytesIO
        from catalog import read_name
        body = b'name: only-in-body\n---\n\xff'
        for end in (b'...', b'... # end', b'---\t# end', b'---  ', '---\u00a0'.encode()):
            for header, expected in [(b'description: example', None), (b'name: Elm', 'Elm')]:
                with self.subTest(end=end, expected=expected):
                    stream = BytesIO(b'---\r\n' + header + b'\r\n' + end + b'\r\n' + body)
                    self.assertEqual(read_name(stream), expected)
                    self.assertEqual(stream.read(), body)

    def test_quoted_and_spaced_keys_share_the_duplicate_check(self):
        from io import BytesIO
        from catalog import read_name
        for key in ['name ', 'name\t', '"name"', "'name' "]:
            line = key + ': "Blue Sky" # local note\n'
            for prefix, expected in [('', 'Blue Sky'), ('name: First\n', None)]:
                with self.subTest(key=key, prefix=prefix):
                    source = '---\n' + prefix + line + '---\n'
                    self.assertEqual(read_name(BytesIO(source.encode())), expected)
        for invalid in ['name: "Blue # Sky"', 'name: # missing', 'name: Garden#note', '  name: Nested']:
            self.assertIsNone(read_name(BytesIO(('---\n' + invalid + '\n---\n').encode())))

    def test_invalid_and_ambiguous_headers(self):
        from io import BytesIO
        from catalog import read_name
        for data in [b'name: blue\nname: red',b'name: "broken',b'name: \xff',b'name: '+b'a'*17000]:
            self.assertIsNone(read_name(BytesIO(b'---\n'+data+b'\n---\n')))

    def test_link_limits_and_broken_targets(self):
        outside=self.create('other','Garden')
        root=self.root/'selected'
        root.mkdir()
        (root/'linked').symlink_to(outside,target_is_directory=True)
        (root/'broken').symlink_to(self.root/'missing',target_is_directory=True)
        (root/'loop').symlink_to(root/'loop',target_is_directory=True)
        self.assertEqual(inventory([root,root],within_roots=True),({},3))
        self.assertEqual(inventory([root,self.root],within_roots=True)[0],{'Garden':1})
        self.assertEqual(inventory([root]),({'Garden':1},2))

    def test_unicode_lookalikes_are_flagged_without_being_merged(self):
        rendered=page({'Book':1,'ＢＯＯＫ':1,'笔记':2,'Paper':1},0)
        self.assertEqual(rendered.count('data-repeat="yes"'),3)
        self.assertEqual(rendered.count('data-repeat="no"'),1)
        self.assertIn('ＢＯＯＫ',rendered)
        self.assertIn('2 份同名定义',rendered)

    def test_spacing_variants_are_grouped_but_keep_each_spelling(self):
        from catalog import collision_key, counts
        for folder, title in [('one', 'Blue Sky'), ('two', 'Blue  Sky'),
                              ('three', 'Blue  Sky'), ('four', 'ＢＬＵＥ   SKY')]:
            self.create(folder, title)
        names, skipped = inventory([self.root])
        self.assertEqual(skipped, 0)
        self.assertEqual({collision_key(n) for n in names}, {'blue sky'})
        self.assertEqual(counts(names, skipped, strict=True), dict(
            definitions=4, unique_names=3, repeated_names=1, skipped=0, similar_name_groups=1))
        rendered = page(names, skipped)
        self.assertEqual(rendered.count('data-repeat="yes"'), 3)
        for title in names:
            self.assertIn('<span>' + title + '</span>', rendered)

    def test_empty_looking_titles_are_skipped_without_excluding_korean_names(self):
        from catalog import scan
        for n, title in enumerate(['\u115f', '\u1160', '\u3164', '\uffa0', '\u3164 \u115f', '나무']):
            self.create(str(n), title)
        names, reasons = scan([self.root])
        self.assertEqual(dict(names), {'나무':1})
        self.assertEqual(reasons['invalid_header'], 5)

    def test_canonical_equivalents_are_indexed_without_merging_original_names(self):
        from catalog import counts
        self.create('a', 'Café')
        self.create('b', 'Cafe\u0301')
        self.create('c', 'invalid/segment')
        names, missing = inventory([self.root])
        self.assertEqual(dict(names), {'Café': 1, 'Cafe\u0301': 1})
        self.assertEqual(missing, 1)
        self.assertEqual(counts(names, missing, strict=True)['similar_name_groups'], 1)
        rendered = page(names, missing)
        self.assertEqual(rendered.count('data-repeat="yes"'), 2)
        for name in names:
            self.assertIn(name, rendered)

    def test_offline_search_table_matches_the_anonymous_grouping_key(self):
        import json
        import unicodedata
        from catalog import collision_key, fold_exceptions
        table = json.loads(fold_exceptions())
        for name in ('Straße', 'STRASSE', 'STRAẞE', 'ΚΟΣ', 'κος', 'κοσ', 'Ｂｏｏｋ', 'Cafe\u0301'):
            normalized = unicodedata.normalize('NFKC', name)
            self.assertEqual(''.join(table.get(c, c.lower()) for c in normalized), collision_key(name))
        rendered = page({'Straße': 1, 'STRASSE': 1}, 0)
        self.assertIn('const folds=' + fold_exceptions() + ';', rendered)
        self.assertNotIn('</script', fold_exceptions())

    def test_check_folder_link_before_consulting_metadata(self):
        from catalog import scan
        from unittest.mock import patch
        selected = self.root / 'selected'
        outside = self.root / 'unlisted'
        selected.mkdir()
        outside.mkdir()
        (selected / 'offsite').symlink_to(outside, target_is_directory=True)
        (selected / 'ordinary').mkdir()
        (selected / 'notes').touch()
        names, reasons = scan([selected], within_roots=True)
        self.assertEqual(names, {})
        self.assertEqual(reasons['outside_roots'], 1)
        self.assertEqual(sum(reasons.values()), 1)
        (outside / 'SKILL.md').write_text('---\nname: Plant\n---', encoding='utf-8')
        with patch('catalog.inspect_skill') as read:
            self.assertEqual(scan([selected], within_roots=True)[1], reasons)
            read.assert_not_called()
        self.assertEqual(inventory([selected, outside], within_roots=True), ({'Plant':1}, 0))

    def test_linked_files_are_classified_once_without_reading_the_body(self):
        from catalog import scan
        root = self.root / 'chosen'
        outside = self.create('out', 'Excluded')
        root.mkdir()
        for label in ('external', 'cycle', 'broken', 'wrong-type'):
            (root / label).mkdir()
        (root / 'external' / 'SKILL.md').symlink_to(outside / 'SKILL.md')
        (root / 'broken' / 'SKILL.md').symlink_to(root / 'not-here')
        loop = root / 'cycle' / 'SKILL.md'
        loop.symlink_to(loop)
        (root / 'wrong-type' / 'SKILL.md').mkdir()
        names, reasons = scan([root, root], within_roots=True)
        self.assertEqual(names, {})
        self.assertEqual(reasons, dict(outside_roots=1, unresolved_link=2, invalid_header=0, unreadable=1))
