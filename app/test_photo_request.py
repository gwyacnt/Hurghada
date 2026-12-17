"""One attributed photograph. No renderer, network, or chat model in this suite."""
import contextlib
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

import chat
import creations
import features as f
import media_intent
import photo_lookup
import photo_request
with tempfile.TemporaryDirectory() as test_home, patch.object(f,'DATA',Path(test_home)):
    (f.DATA/'web.key').write_bytes(b'synthetic test key')
    import server


class PhotoRequest(unittest.TestCase):
    def setUp(self):
        self.home=Path(self.enterContext(tempfile.TemporaryDirectory()))
        (self.home/'uploads').mkdir()
        self.enterContext(patch.object(f,'DATA',self.home))
        self.photo=photo_lookup.Photo(b'photo fixture','image/jpeg','A public landmark',
            'https://commons.wikimedia.org/wiki/File:Example.jpg','Author · CC BY')
        self.lookup=self.enterContext(patch.object(photo_lookup,'lookup',return_value=self.photo))
        self.turn={'text':'Show me a photo of Example Place','_photoSubject':'Example Place','web':'on'}

    def test_name_is_verbatim_and_not_an_instruction(self):
        for candidate in ('Other Place','Example Place and more','../Example','Place@host','ample',''):
            self.assertFalse(media_intent.photo_subject(self.turn['text'],candidate))
        for candidate in ('Example Place','أحمد زويل','Marie Curie','José Martí'):
            self.assertEqual(media_intent.photo_subject('Photo of '+candidate+'?',candidate),candidate)
        with patch.object(media_intent,'classify',return_value='PHOTO Example Place'):
            for extra in (dict(files=[dict(kind='upload')]),dict(textOnly=True),dict(sources=[{}])):
                d=dict(self.turn,**extra)
                d.pop('_photoSubject')
                self.assertIsNone(media_intent.choose(d,bool(d.get('files'))))
                self.assertNotIn('_photoSubject',d)

    def test_privacy_cancel_and_ambiguous_names(self):
        for change in (dict(web='off'),dict(text='No web. Photo of Example Place'),dict(files=[1]),
                       dict(text='Photo of Example Place from /private'),dict(_photoSubject='some other person')):
            answer,p=photo_request.retrieve(dict(self.turn,**change),{'web':'on'},{'tools':[]})
            self.assertFalse(p)
            self.assertNotIn('https://',answer)
        answer,p=photo_request.retrieve(self.turn,{'web':'off'},{'tools':[]})
        self.assertIsNone(p)
        with self.assertRaises(InterruptedError):
            photo_request.retrieve(self.turn,{'web':'on'},{'cancel':True,'tools':[]})
        self.lookup.assert_not_called()
        self.lookup.return_value=None
        answer,p=photo_request.retrieve(self.turn,{'web':'auto'},{'tools':[]})
        self.assertIsNone(p)
        self.assertNotIn('https://',answer)
        self.assertFalse(list((self.home/'uploads').iterdir()))

    def test_capture_year_is_explicit_and_saved_with_credit(self):
        from dataclasses import replace
        self.lookup.return_value=replace(self.photo,year=2022)
        job={'tools':[]}
        d=dict(self.turn,text=self.turn['text']+' taken in 2022',_photoYear=2022)
        answer,path=photo_request.retrieve(d,{'web':'on'},job)
        self.lookup.assert_called_once_with('Example Place',job,year=2022)
        self.assertEqual(job['web']['year'],2022)
        self.assertIn('Taken in 2022',answer)
        self.assertIn(self.photo.source,answer)
        self.assertIn(self.photo.credit,answer)
        self.assertEqual(path.read_bytes(),self.photo.data)

    def test_missing_or_unverified_date_never_returns_an_unrelated_photo(self):
        from dataclasses import replace
        for year in (True, 2023, '2022', 22, 2022.0, '2022 | more'):
            d=dict(self.turn,text=self.turn['text']+' taken in 2022',_photoYear=year)
            answer,path=photo_request.retrieve(d,{'web':'on'},{'tools':[]})
            self.assertIsNone(path)
            self.assertIn('year',answer)
        self.lookup.assert_not_called()
        for result in (None,self.photo,replace(self.photo,year=2004)):
            self.lookup.return_value=result
            d=dict(self.turn,text=self.turn['text']+' taken in 2022',_photoYear=2022)
            answer,path=photo_request.retrieve(d,{'web':'on'},{'tools':[]})
            self.assertIsNone(path)
            self.assertIn('2022',answer)
            self.assertNotIn('https://',answer)
        self.assertFalse(list((self.home/'uploads').iterdir()))

    def test_link_text_cannot_inject_another_site(self):
        bad='[link](https://bad.example/) <img src=x> *script*'
        self.lookup.return_value=photo_lookup.Photo(b'fixture','image/png',bad,self.photo.source,bad)
        answer,path=photo_request.retrieve(self.turn,{'web':'auto'},{'tools':[]})
        html=server.render_answer(answer)
        self.assertEqual(html.count('<a '),1)
        self.assertNotIn('bad.example',html)
        self.assertNotIn('<img',html)
        self.assertTrue(path.is_file())

    def test_photo_stays_attached_to_the_chat_and_out_of_creations(self):
        self.enterContext(patch.object(chat,'DB',self.home/'local.sqlite'))
        self.enterContext(patch.object(chat,'jobs',{}))
        self.enterContext(patch.object(chat,'lock',threading.Lock()))
        name=self.enterContext(patch.object(chat.chat_titles,'suggest',return_value='Photo of Example Place'))
        self.enterContext(patch.object(f,'online',return_value=True))
        self.enterContext(patch.object(media_intent,'classify',return_value='PHOTO Example Place'))
        self.enterContext(patch.object(server.model_profiles,'read',return_value={'active':'normal','normal':'fixture'}))
        for obj,key in [(f,'generate'),(f,'stream'),(chat,'prepare_web'),(chat,'desktop_access')]:
            self.enterContext(patch.object(obj,key,side_effect=AssertionError('unexpected '+key)))
        chat.init()
        db=self.enterContext(contextlib.closing(chat.connect()))
        ticket=chat.begin(db,dict(text=self.turn['text'],web='on',_autoMedia=True))
        job=chat.jobs[ticket['job']]
        for _ in range(120):
            if job['done']:break
            time.sleep(.025)
        self.assertTrue(job['done'])
        self.assertNotIn('error',job)
        self.lookup.assert_called_once_with('Example Place',job)
        detail=server.api(db,'detail',dict(id=ticket['chat']))
        self.assertEqual(detail['title'], name.return_value)
        reply=detail['messages'][-1]
        self.assertTrue(reply['trace']['photoLookup'])
        self.assertFalse(reply['trace'].get('picture'))
        self.assertFalse(reply['trace'].get('sources'))
        self.assertEqual(reply['html'].count('<a '),1)
        self.assertIn(self.photo.source,reply['html'])
        self.assertEqual(len(reply['attachments']),1)
        self.assertEqual(reply['attachments'][0]['mime'],'image/jpeg')
        self.assertEqual(creations.list_items(db,{})['items'],[])
        self.assertEqual(next((self.home/'uploads').iterdir()).read_bytes(),self.photo.data)
