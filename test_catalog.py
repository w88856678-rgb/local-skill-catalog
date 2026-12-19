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
