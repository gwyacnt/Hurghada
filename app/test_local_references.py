"""Desktop-image tests use only generated fixtures and a disposable chat database."""
from contextlib import closing
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image, PngImagePlugin

import chat
import control
import features as f
import importer
import local_references as refs


class Scan(unittest.TestCase):
    def test_paths_with_spaces_quotes_and_multiline_prompts(self):
        raw = ('Use the subject of\n"/media/Example drive/photos/blue flower.JPG"\n'
               'on the background in:\n~/Pictures/studio light.WeBp. Then animate it.')
        with patch.dict(os.environ, HOME='/test/home'), patch.object(Path, 'stat', side_effect=AssertionError):
            text, paths = refs.scan(raw)
        self.assertEqual(paths, [Path('/media/Example drive/photos/blue flower.JPG'),
                                 Path('/test/home/Pictures/studio light.WeBp')])
        self.assertEqual(text, 'Use the subject of\n"Image 1"\non the background in:\nImage 2. Then animate it.')

    def test_file_urls_offset_and_repeated_path(self):
        raw = "Use file:///media/Desk%20lamp.jpeg with ‘file://localhost/tmp/Rain.gif’ and /media/Desk lamp.jpeg"
        text, paths = refs.scan(raw, offset=1)
        self.assertEqual(paths, [Path('/media/Desk lamp.jpeg'), Path('/tmp/Rain.gif')])
        self.assertEqual(text, 'Use Image 2 with ‘Image 3’ and Image 2')
        self.assertEqual(refs.scan('Combine /a.png, /b.jfif and /c.jpg?')[0],
                         'Combine Image 1, Image 2 and Image 3?')

    def test_unrelated_paths_cannot_swallow_a_quoted_image_or_web_link(self):
        raw = 'Use /help and "/tmp/abc file.jpeg"'
        self.assertEqual(refs.scan(raw), ('Use /help and "Image 1"', [Path('/tmp/abc file.jpeg')]))
        raw = 'Use /tmp/doc.txt and https://example.test/a.jpg'
        self.assertEqual(refs.scan(raw), (raw, []))

    def test_adjacent_label_and_markdown_break(self):
        image = 'Image:/media/Photo 1.JpG' + chr(92) + '\n'
        text, paths = refs.scan(image + 'Use it in a painting.')
        self.assertEqual(paths, [Path('/media/Photo 1.JpG')])
        self.assertNotIn('/media', text)

    def test_no_remote_or_implicit_locations(self):
        for text in ('https://example.test/a.png', 'file://example.test/a.png', '//volume/share/photo.jpg',
                     'workspace/a.jpeg', '../photo.jpg', '$HOME/Pictures/sky.jpg', '~user/blue.gif',
                     '/folder/image.jpg.sh', '/var/log/example.txt', 'smb://nas/share/sky.png',
                     'https://example.test/a,/path.png', 'file://nas/dir;/another/path.jpg'):
            self.assertEqual(refs.scan(text), (text, []))
        for bad in ('file:///tmp/a%00file.jpg', 'file:///%2Fserver/photo.jpg', 'file:///tmp/%ff.jpeg'):
            with self.assertRaises(ValueError):
                refs.scan(bad)


class Import(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.data = self.home/'app'
        self.uploads = self.data/'uploads'
        self.uploads.mkdir(parents=True)
        self.enterContext(patch.multiple(f, DATA=self.data, GENERATED=self.data/'generated'))
        self.enterContext(patch.multiple(chat, DB=self.data/'test.sqlite', jobs={}))
        self.enterContext(patch.object(control, 'REVISION', 5))
        self.confirm = self.enterContext(patch.object(refs.approvals, 'ask', return_value=True))
        self.request = {'_desktop': True, '_accessRevision': control.revision()}
        self.job = {'chat': 'example'}
        chat.init()
        self.c = self.enterContext(closing(chat.connect()))
        with self.c:
            self.c.execute("INSERT INTO chats VALUES ('example','Example',NULL,1,1,'local',NULL)")
            self.c.execute("INSERT INTO desktop_default VALUES(1,'off')")
            self.c.execute("INSERT INTO desktop_override VALUES('example','full')")
        self.first = self.home/'a photo.jpeg'
        self.second = self.home/'b.png'
        exif = Image.Exif()
        exif[274] = 6
        exif[270] = 'Private JPEG note'
        Image.new('RGB', (32, 16), 'red').save(self.first, exif=exif)
        meta = PngImagePlugin.PngInfo()
        meta.add_text('Comment', 'Private PNG note')
        Image.new('RGBA', (8, 8), (0, 0, 200, 125)).save(self.second, pnginfo=meta)
        self.turn(self.first, self.second)

    def turn(self, *paths):
        text = 'Combine these references\n' + '\n'.join(map(str, paths))
        with self.c:
            self.mid = importer.append(self.c, 'example', 'user', text)
        self.job['user'] = self.mid
        self.request['text'] = text
        self.paths = refs.scan(text)[1]

    def read(self, **kw):
        return refs.import_images(self.c, 'example', self.mid, {**self.request, **kw}, self.paths, self.job)

    def empty(self):
        self.assertFalse(list(self.uploads.iterdir()))
        self.assertFalse(self.c.execute('SELECT 1 FROM attachments').fetchone())

    def test_metadata_stripped_order_preserved_and_originals_survive_delete(self):
        before = [p.read_bytes() for p in self.paths]
        copied = self.read()
        self.confirm.assert_not_called()
        rows = list(self.c.execute('SELECT * FROM attachments ORDER BY rowid'))
        self.assertEqual(tuple(Path(row['path']) for row in rows), copied)
        self.assertEqual([row['name'] for row in rows], ['Image 1.png', 'Image 2.png'])
        self.assertTrue(all(row['message_id']==self.mid and row['mime']=='image/png' for row in rows))
        for index, file in enumerate(copied):
            self.assertEqual(file.parent, self.uploads)
            self.assertEqual(file.stat().st_mode & 0o777, 0o600)
            self.assertEqual(chat._source_image(rows[index])[0], file)
            with Image.open(file) as im:
                self.assertEqual(im.size, ((16, 32), (8, 8))[index])
                self.assertNotIn('Comment', im.info)
                self.assertFalse(im.getexif())
                if index:
                    self.assertEqual(im.getpixel((0, 0)), (0, 0, 200, 125))
        self.assertEqual(chat.delete_chat(self.c, {'id': 'example', 'confirm': True}), {'ok': True})
        self.empty()
        self.assertEqual([p.read_bytes() for p in self.paths], before)

    def test_local_tools_off_blocks_desktop_paths_even_in_full_access(self):
        with patch.object(refs, '_copy', side_effect=AssertionError):
            with self.assertRaisesRegex(ValueError, 'local tools'):
                self.read(tools=False)
            with self.c:
                self.c.execute("INSERT INTO preferences VALUES('tools','false')")
            with self.assertRaisesRegex(ValueError, 'local tools'):
                self.read()
        self.empty()

    def test_ask_once_for_all_files_before_reading(self):
        with self.c:
            self.c.execute("UPDATE desktop_override SET mode='ask'")
        self.confirm.return_value = False
        with patch.object(refs, '_copy', side_effect=AssertionError), self.assertRaisesRegex(ValueError, 'declined'):
            self.read()
        self.empty()
        self.confirm.assert_called_once()
        for path in self.paths:
            self.assertIn(str(path), self.confirm.call_args.args[3])
        self.confirm.return_value = True
        self.assertEqual(len(self.read()), 2)
        self.assertEqual(self.confirm.call_count, 2)

    def test_no_model_or_history_substitution(self):
        with patch.object(refs, '_copy', side_effect=AssertionError):
            for bad in ([self.second, self.first], [self.home/'not-in-message.png']):
                self.paths = bad
                with self.assertRaisesRegex(ValueError, 'current message'):
                    self.read(text='\n'.join(map(str, bad)))
            self.paths = [self.first, self.second]
            with self.c:
                self.c.execute("UPDATE messages SET role='assistant' WHERE id=?", (self.mid,))
            with self.assertRaisesRegex(ValueError, 'current message'):
                self.read()
        self.empty()

    def test_mobile_scheduled_stale_isolated_and_retry_turns_cannot_import(self):
        with patch.object(refs, '_copy', side_effect=AssertionError):
            for options in ({'_desktop': False}, {'_desktop': 1}, {'_workflow': True}, {'_resume': True},
                            {'retry': self.mid},
                            {'continue': self.mid}, {'_accessRevision': 1}, {'_accessRevision': None}):
                with self.subTest(options=options), self.assertRaises(ValueError):
                    self.read(**options)
            with self.c:
                self.c.execute('DELETE FROM desktop_override')
            with self.assertRaisesRegex(ValueError, 'desktop access'):
                self.read()
        self.confirm.assert_not_called()
        self.empty()

    def test_revocation_and_cancel_remove_uncommitted_copies(self):
        original = refs._copy
        def expire(*args):
            original(*args)
            control.invalidate()
        with patch.object(refs, '_copy', side_effect=expire), self.assertRaisesRegex(ValueError, 'access changed'):
            self.read()
        self.empty()
        self.request['_accessRevision'] = control.revision()
        original_add = chat.add_file
        def cancel(*args):
            original_add(*args)
            self.job['cancel'] = True
        with patch.object(chat, 'add_file', side_effect=cancel), self.assertRaises(InterruptedError):
            self.read()
        self.empty()

    def test_bad_second_file_never_leaves_a_partial_import(self):
        link = self.home/'link.png'
        link.symlink_to(self.first)
        folder = self.home/'folder.png'
        folder.mkdir()
        pipe = self.home/'pipe.png'
        os.mkfifo(pipe)
        malformed = self.home/'invalid.gif'
        malformed.write_bytes(b'Not an image')
        alias = self.home/'alias.jpeg'
        os.link(self.first, alias)
        for bad in (link, folder, pipe, malformed, alias, self.home/'missing.png'):
            self.turn(self.first, bad)
            with self.subTest(name=bad.name), self.assertRaises(ValueError) as err:
                self.read()
            self.assertNotIn(str(bad), str(err.exception))
            self.empty()

    def test_byte_and_reference_limits(self):
        with patch.object(refs, '_MAX_BYTES', 16), self.assertRaisesRegex(ValueError, '128 MiB'):
            self.read()
        self.empty()
        self.turn(*(self.home/f'{i}.jpg' for i in range(5)))
        with self.assertRaisesRegex(ValueError, 'four images'):
            self.read()
        self.empty()


if __name__ == '__main__':
    unittest.main()
