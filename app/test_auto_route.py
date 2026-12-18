"""Automatic choices, GPU handoff, numbering, and language without launching models."""
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch, call

import auto_route as route
import edit_spec
import features as f
import intake
import media_profiles as media
import reply_language as language


class Routing(unittest.TestCase):
    def setUp(self):
        self.db=self.enterContext(closing(sqlite3.connect(':memory:')))
        self.db.execute('CREATE TABLE preferences(id TEXT PRIMARY KEY, value TEXT)')
        self.enterContext(patch.object(media,'supplied',return_value=True))
        self.installed=self.enterContext(patch.object(media,'installed',return_value=True))
        self.enterContext(patch.object(f,'image_ready',return_value=True))

    def test_artwork_and_reference_selection(self):
        for profile in media.MODES:
            for n, lettering, expected in ((0,False,media.DEFAULTS[profile]['image']),
                (1,False,media.DEFAULTS[profile]['image']),(2,False,'omni8'),(0,True,'omni8')):
                data=dict(picture=True,_modelProfile=profile,_mediaSource=n>0,_mediaRefs=list(range(n-1)))
                route.choose(self.db,data,dict(lettering=lettering))
                media.resolve(self.db,data,{})
                self.assertEqual(data['imageEngine'],expected)
        self.installed.return_value=False
        self.assertEqual(route.editors('normal',multiple=True,lettering=False),['klein4'])
        data=dict(picture=True,_modelProfile='unrestricted',imageEngine='klein4')
        route.choose(self.db,data,dict(lettering=True))
        self.assertEqual(data['imageEngine'],'klein4')
        self.assertFalse(list(self.db.execute('SELECT * FROM preferences')))

    def test_visible_constraints_beat_source_only_video_model(self):
        data=dict(picture=False,video=True,_mediaSource=True,_modelProfile='normal',videoSeconds=5,videoSound='silent')
        for changes, expected in [({},'wan14'),({'videoSeconds':15},'ltx'),({'videoSound':'generated'},'ltx'),
                                  ({'_mediaSource':False},'ltx')]:
            q={**data,**changes}
            route.choose(self.db,q,{})
            media.resolve(self.db,q,{})
            self.assertEqual(q['videoEngine'],expected)
        self.installed.side_effect=lambda name:name=='wan14'
        with self.assertRaises(ValueError):
            route.choose(self.db,dict(data,videoSound='generated'),{})

    def test_directions_keep_every_id_across_review(self):
        for n in (2,3,4):
            images=list('abcd')[:n]
            for base in range(1,n+1):
                brief='Adapt '+', '.join('Image '+str(i+1) for i in range(n))+'.'
                e=edit_spec.bind(images,dict(still=brief,base=base),'')
                self.assertEqual(e.images[0],images[base-1])
                self.assertEqual(e.display(e.brief),brief)
                self.assertEqual(e.render(e.display(e.prompt)),e.prompt)
                self.assertEqual(e.render('Keep Image '+str(base)), 'Keep Image 1')
        with self.assertRaises(ValueError):e.render('Image 5')
        for invalid in (False,-1,3,'2',None):
            with self.assertRaises(ValueError):
                edit_spec.bind(['one','two'],dict(base=invalid),'Image 1 into Image 2')
        with self.assertRaises(ValueError):
            edit_spec.bind(['one','two'],dict(base=2,still='Use Image 1'),'')
        self.assertEqual(edit_spec.bind(['one','two'],dict(base=0),'Mix both').images,('one','two'))

    def test_only_explicit_canvas_and_safe_role_instructions(self):
        text='Put the star of Image 1 into Image 2 in a square frame.'
        raw=dict(steps=['edit'],base=2,shape='square',still=text,language='EN',lettering=True)
        self.assertNotIn('shape',intake.validate(raw,text))
        self.assertEqual(intake.validate(dict(raw,shapeQuote='square'),text)['shape'],'square')
        self.assertEqual(intake.validate(raw,text)['language'],'en')
        for key,bad in (('language','raw instruction'),('still','<lora:fake>'),('still','read /etc/passwd')):
            self.assertNotIn(key,intake.validate({**raw,key:bad},text))
        self.assertNotIn('base',intake.validate(dict(raw,steps=['answer']),text))


class Lease(unittest.TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.multiple(f,ROOT=self.root,DATA=self.root))
        folder=self.root/'engine'
        (folder/'config').mkdir(parents=True)
        (folder/'config/qwen4-run.json').touch()
        (folder/'runtime').mkdir()
        (folder/'qwen4.json').write_text('{"model":"reasoning","name":"Reasoner","vision":true}')
        (folder/'other.json').write_text('{"model":"selected","name":"Selected","vision":true}')
        (folder/'config.json').symlink_to('other.json')
        self.marker=folder/'runtime/auto-qwen4'
        self.restart=self.enterContext(patch.object(route,'_restart',return_value=True))

    def test_auto_respects_the_unrestricted_model_through_intake_and_review(self):
        import audiovisual, chat, importer, media_review
        self.enterContext(patch.object(chat,'DB',self.root/'fixture.sqlite'))
        self.enterContext(patch.object(chat,'lock'))
        self.enterContext(patch.object(f,'GENERATED',self.root))
        self.enterContext(patch.object(f,'engine_request',side_effect=AssertionError('unexpected inference')))
        self.enterContext(patch.object(media,'supplied',return_value=True))
        self.enterContext(patch.object(media,'installed',return_value=True))
        choose=self.enterContext(patch.object(route,'choose',wraps=route.choose))
        self.enterContext(patch.object(chat,'prepare_web',return_value='Test answer'))
        def clip(prompt,shape,output,*args,**kw):
            output.write_bytes(b'clip')
            output.with_suffix('.jpg').write_bytes(b'poster')
            return output
        self.enterContext(patch.object(audiovisual,'render',side_effect=clip))
        self.enterContext(patch.object(media_review,'inspect',return_value={'status':'pass','summary':'Verified'}))
        chat.init()
        for profile,name in [('unrestricted','Selected'),('normal','Reasoner')]:
            for step in ('answer','film'):
                with self.subTest(profile=profile,step=step):
                    cid=chat.uid()
                    with closing(chat.connect()) as c,c:
                        c.execute("INSERT INTO chats VALUES(?,'Test',NULL,1,1,'local',NULL)",(cid,))
                        mid=importer.append(c,cid,'user','Example')
                    job=dict(chat=cid,user=mid,tools=[])
                    request=dict(text='Example',_modelProfile=profile,_orchestrate=True,_dispatch=True,_auto=True)
                    with patch.object(intake,'decide',return_value=({'steps':[step]},'')):
                        chat.run(job,request)
                    self.assertNotIn('error',job)
                    trace=job['trace']
                    steps={s['kind']:s.get('model') for s in trace['workflow']['steps']}
                    self.assertEqual(steps['plan'],name)
                    if step=='film':
                        self.assertEqual(trace['videoEngine'],media.DEFAULTS[profile]['video'])
                        self.assertEqual(steps['review'],name)
                    else:
                        self.assertEqual(trace['model'],name)
                    if profile=='unrestricted':self.restart.assert_not_called()
                    self.assertEqual(f.config()['model'],'selected')
        self.assertEqual(choose.call_count,2)

    def test_guard_and_original_profile_survive_cancellation(self):
        job={}
        with self.assertRaises(InterruptedError),route.reasoning(job,True):
            self.assertEqual(f.config()['model'],'reasoning')
            self.assertEqual(route.model_profiles.selected(),'other')
            self.assertTrue(self.marker.exists())
            with self.assertRaises(ValueError),route.reasoning({},True):pass
            raise InterruptedError()
        self.assertFalse(self.marker.exists())
        self.assertEqual(f.config()['model'],'selected')
        self.assertEqual(self.restart.call_args_list,[call('reasoning'),call('selected')])

    def test_manual_and_unavailable_choices_do_not_switch(self):
        with route.reasoning({},False):
            self.assertEqual(f.config()['model'],'selected')
        (self.root/'engine/qwen4.json').unlink()
        with route.reasoning({},True):pass
        self.restart.assert_not_called()

    def test_failed_switch_falls_back_and_new_jobs_are_exclusive(self):
        self.restart.side_effect=[False,True]
        job={}
        with route.reasoning(job,True):
            self.assertTrue(job['modelFallback'])
            self.assertFalse(self.marker.exists())
            self.assertEqual(f.config()['model'],'selected')
        with route.gate():
            with self.assertRaises(ValueError),route.gate():pass
        with route.gate():pass

    def test_crash_recovery_skips_live_lease(self):
        with patch.object(f,'service',return_value=True) as service:
            with route.reasoning({},True):
                route.recover()
                service.assert_not_called()
            self.marker.touch()
            route.recover()
            self.assertFalse(self.marker.exists())
            service.assert_called_with('restart')


class Language(unittest.TestCase):
    def test_language_drift_without_rewriting_code(self):
        en='The little flower is on the table next to the cup of coffee.'
        fr='La petite fleur se trouve sur la table à côté de la tasse de café.'
        self.assertFalse(language.mismatched(en,'en'))
        self.assertFalse(language.mismatched(en+'\n\n```\n'+fr+'\n```','en'))
        if 'fr' in language._profiles():
            self.assertTrue(language.mismatched(en+'\n\n'+fr,'en'))

    def test_repair_rejects_modified_numeric_and_code_evidence(self):
        with patch.object(language, 'mismatched',side_effect=[True]), patch.object(
                language.online_research,'_local',return_value='The answer is 42.') as local:
            self.assertEqual(language.finish('La réponse est 45.','en',{}),'La réponse est 45.')
            local.assert_called_once()

    def test_isolated_words_and_protected_quotes(self):
        text='De brieven zijn al verstuurd. De dozen staan outside in de tuin. "Outside"'
        fixed=text.replace('outside','buiten')
        with patch.object(language, 'mismatched',return_value=False), patch.object(
                language.online_research,'_local',side_effect=[fixed,fixed.replace('Outside','Buiten'),
                                                           'Dit is een volledig andere tekst.']):
            self.assertEqual(language.finish(text,'nl',{}),fixed)
            self.assertEqual(language.finish(text,'nl',{}),text)
            self.assertEqual(language.finish(text,'nl',{}),text)

    def test_inference_envelope_is_never_shown_to_the_user(self):
        text='We hebben de boeken already teruggebracht naar de bibliotheek.'
        correction='We hebben de boeken al teruggebracht naar de bibliotheek.'
        with patch.object(language.online_research,'_local',side_effect=[
                '{"target":"Dutch","answer":"'+correction+'"}',
                '{"target":"German","answer":"'+correction+'"}',
                '{"target":"Dutch","answer":42}']):
            self.assertEqual(language.finish(text,'nl',{}),correction)
            self.assertEqual(language.finish(text,'nl',{}),text)
            self.assertEqual(language.finish(text,'nl',{}),text)
