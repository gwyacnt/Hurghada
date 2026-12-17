"""Non-rendering regression tests for upload order, reference binding and retries."""
from contextlib import closing
from pathlib import Path
import sqlite3
import unittest
from unittest.mock import patch

import chat
import media_intent
import media_profiles as profiles
import media_render


class References(unittest.TestCase):
    def setUp(self):
        self.db=self.enterContext(closing(sqlite3.connect(':memory:')))
        self.db.row_factory=sqlite3.Row
        self.db.executescript("""
        CREATE TABLE preferences(id TEXT PRIMARY KEY,value TEXT);
        CREATE TABLE pending(id TEXT PRIMARY KEY,name TEXT,path TEXT,mime TEXT);
        CREATE TABLE attachments(id TEXT PRIMARY KEY,name TEXT,path TEXT,mime TEXT,
                                 chat_id TEXT,message_id TEXT,source TEXT);
        """)
        for n in range(1,9):
            self.db.execute("INSERT INTO pending VALUES(?, 'same.png', ?, 'image/png')",(str(n),str(n)+'.png'))
        self.enterContext(patch.object(chat,'_source_image',side_effect=lambda row:(Path(row['path']),'square')))
        self.enterContext(patch.object(profiles,'installed',return_value=True))
        self.enterContext(patch.object(profiles,'supplied',return_value=True))
        self.enterContext(patch.object(chat.f,'image_ready',return_value=True))
        self.enterContext(patch.object(chat.f,'image_model_name',return_value='Test'))
        self.enterContext(patch.object(media_render,'run',side_effect=AssertionError('unexpected render')))
        settings=profiles.read(self.db)
        # Choose the other editor to catch accidental use of the text-to-image default.
        settings['normal'].update(sourceImage='klein9',sourceVideo='wan14')
        settings['unrestricted'].update(sourceImage='klein4',sourceVideo='wan14')
        profiles.apply(self.db,settings)

    def prepare(self,order,decision='COMBINE',mode='normal',original=None,**extra):
        d=dict(_modelProfile=mode,_autoMedia=True,text='input binding',files=[
            dict(kind='upload',id=str(n)) for n in order])
        d.update(extra)
        with patch.object(media_intent,'classify',return_value=decision):
            chat._prepare_media(self.db,d,original or {})
        return d

    def test_multiple_inputs_use_klein_and_keep_order(self):
        for mode,model in [('normal','klein9'),('unrestricted','klein4')]:
            for order in ((3,2),(4,1,2),(2,3,1,4)):
                for explicit in (True,False):
                    d=self.prepare(order,mode=mode,picture=explicit,_mediaRefs=['untrusted'])
                    self.assertEqual(d['imageEngine'],model)
                    self.assertEqual([p.stem for p in (d['_mediaSource'],*d['_mediaRefs'])],list(map(str,order)))
                    trace=chat._media_trace(d)
                    self.assertEqual(trace['sourceImageCount'],len(order))
                    self.assertNotIn('_mediaRefs',trace)
            self.assertEqual(self.prepare([1],mode=mode,decision='EDIT')['imageEngine'],model)
        self.assertEqual(media_render.reference_arguments(3),['-r','source.png','-r','source-2.png','-r','source-3.png'])

    def test_omni_text_single_multiple_and_region_trace_for_both_modes(self):
        prefs=profiles.read(self.db)
        for mode in profiles.MODES:prefs[mode]['sourceImage']='omni8'
        profiles.apply(self.db,prefs)
        for mode in profiles.MODES:
            text=self.prepare([],mode=mode,picture=True,imageEngine='omni8')
            self.assertEqual(chat._media_trace(text)['imageEngine'],'omni8')
            self.assertNotIn('sourceImage',chat._media_trace(text))
            for order in ((1,),(3,2),(4,1,2),(2,3,1,4)):
                data=self.prepare(order,decision='EDIT' if len(order)==1 else 'COMBINE',mode=mode)
                self.assertEqual(data['imageEngine'],'omni8')
                self.assertEqual([p.stem for p in (data['_mediaSource'],*data.get('_mediaRefs',()))],
                                 list(map(str,order)))
                trace=chat._media_trace(data)
                self.assertEqual(trace['imageEngine'],'omni8')
                self.assertTrue(trace['sourceImage'])
                self.assertEqual(trace.get('sourceImageCount',1),len(order))
            region=[.1,.2,.8,.9]
            edit=self.prepare([2],mode=mode,picture=True,imageEngine='omni8',editRegion=region)
            self.assertEqual(chat._media_trace(edit)['editRegion'],region)
            with self.assertRaises(ValueError):self.prepare([1,2],mode=mode,picture=True,imageEngine='omni8',editRegion=region)
            with self.assertRaises(ValueError):self.prepare([1,2,3,4,5],mode=mode,picture=True,imageEngine='omni8')

    def test_omni_dispatch_passes_only_validated_inputs_and_rejects_bad_options(self):
        source=Path('primary.png')
        region=[.1,.2,.8,.9]
        notify,job=lambda _:None,{}
        with patch.object(media_render,'image') as render, patch.object(chat.f,'_legacy_image') as legacy:
            for first,refs,selection in ((None,(),None),(source,(),None),(source,(),region),
                                          (source,(Path('b.png'),Path('c.png'),Path('d.png')),None)):
                render.reset_mock()
                chat.f.generate('dry run',notify,job,source=first,engine='omni8',region=selection,references=refs)
                render.assert_called_once_with('dry run',notify,job,first,'auto',engine='omni8',
                                               region=selection,references=refs)
            render.reset_mock()
            for options in (dict(references=(source,)),dict(region=region),dict(source=source,references='bad'),
                            dict(source=source,references=(source,)*4),dict(source=source,region=region,shape='square'),
                            dict(source=source,region=region,references=(Path('other.png'),)),
                            dict(source=source,region=[0,0,float('nan'),1])):
                with self.assertRaises(ValueError):
                    chat.f.generate('dry run',notify,job,engine='omni8',**options)
            for invalid in ('omni8/other','omni8 --steps 12',True,[]):
                with self.assertRaises(ValueError):chat.f.generate('dry run',notify,job,engine=invalid)
            render.assert_not_called()
            legacy.assert_not_called()

    def test_omni_retry_recovers_original_editor_and_order(self):
        saved=chat._media_trace(self.prepare([4,1],picture=True,imageEngine='omni8'))
        for image in ('4','1'):
            self.db.execute("INSERT INTO attachments VALUES(?, 'same.png', ?, 'image/png','chat','saved','local')",
                            ('retry'+image,image+'.png'))
        result=self.prepare([2],id='chat',retry='saved',picture=True,imageEngine='klein9',original=saved)
        self.assertEqual(result['imageEngine'],'omni8')
        self.assertEqual((result['_mediaSource'],*result['_mediaRefs']),(Path('4.png'),Path('1.png')))

    def test_limits_and_chat_only_are_separate(self):
        for args in (dict(video=True),dict(picture=True,editRegion=[0,0,1,1]),dict(picture=True,imageEngine='unknown')):
            with self.assertRaises(ValueError):self.prepare([1,2],**args)
        with self.assertRaises(ValueError):self.prepare([1,1])
        with self.assertRaises(ValueError):self.prepare([1,2,3,4,5])
        self.assertFalse(chat._media_trace(self.prepare(range(1,9),decision='CHAT')))
        self.assertFalse(chat._media_trace(self.prepare([1,2],textOnly=True)))
        self.db.execute("UPDATE pending SET mime='text/plain' WHERE id='2'")
        self.assertFalse(chat._media_trace(self.prepare([1,2])))
        with self.assertRaises(ValueError):self.prepare([1,2],picture=True)

    def test_history_and_retry_never_substitute_an_image(self):
        for image,mid in [('B','a'),('A','b'),('Z','other')]:
            self.db.execute("INSERT INTO attachments VALUES(?, 'same.png', ?, 'image/png','chat',?,'local')",
                            (image,image+'.png',mid))
        chat.importer.init_db(self.db)
        self.db.executescript("""
        CREATE TABLE traces(mid TEXT PRIMARY KEY,data TEXT);
        INSERT INTO chats(id,title,current_id) VALUES('chat','Branch selection','b');
        INSERT INTO messages(id,chat_id,parent_id,role,content) VALUES
            ('a','chat',NULL,'user','First'), ('b','chat','a','user','Second'),
            ('other','chat','a','user','Sibling');
        """)
        d=self.prepare([],id='chat')
        self.assertEqual([item['id'] for item in d['files']],['B','A'])
        d=self.prepare([2],id='chat')
        self.assertEqual([item['id'] for item in d['files']],['2','A'])
        original=chat._media_trace(d)
        args=dict(id='chat',retry='saved',picture=True,original=original)
        for image in ('B','A'):
            self.db.execute("INSERT INTO attachments VALUES(?, 'same.png', ?, 'image/png','chat','saved','local')",
                            ('retry'+image,image+'.png'))
        retry=self.prepare([4],**args)
        self.assertEqual([str(p) for p in (retry['_mediaSource'],*retry['_mediaRefs'])],['B.png','A.png'])
        self.db.execute("DELETE FROM attachments WHERE id='retryA'")
        with self.assertRaisesRegex(ValueError,'unavailable'):self.prepare([],**args)

    def test_klein_editors_pass_ordered_arguments_without_invoking_a_renderer(self):
        from contextlib import nullcontext
        from tempfile import TemporaryDirectory
        class StopBeforeRender(Exception):
            pass
        for model in ('klein4','klein9'):
            with TemporaryDirectory() as tmp, patch.object(media_render,'installed',return_value=True), \
                    patch.object(media_render,'session',return_value=nullcontext(Path(tmp))), \
                    patch.object(media_render,'prepare_image',return_value=(1024,1024)) as prepare, \
                    patch.object(media_render,'run',side_effect=StopBeforeRender) as execute:
                refs=(Path('third.png'),Path('first.png'),Path('second.png'))
                with self.assertRaises(StopBeforeRender):
                    chat.f.generate('dry run',lambda _:None,{},source=refs[0],references=refs[1:],engine=model)
                self.assertEqual([x.args[0] for x in prepare.call_args_list],list(refs))
                argv=execute.call_args.args[0]
                self.assertEqual([argv[i+1] for i,v in enumerate(argv) if v=='-r'],
                                 [x.args[1].name for x in prepare.call_args_list])
                self.assertNotIn('--init-img',argv)


class OmniRenderer(unittest.TestCase):
    """Build real local renderer arguments against synthetic uploads without a GPU."""
    def test_schedule_is_eight_steps_without_terminal_stretch(self):
        for size in [(1024,1024), (1152,768), (768,1152)]:
            sigmas = [float(x) for x in media_render.omni_sigmas(size).split(',')]
            self.assertEqual(len(sigmas), 9)
            self.assertEqual((sigmas[0],sigmas[-1]), (1,0))
            self.assertTrue(all(a>b for a,b in zip(sigmas,sigmas[1:])))
            self.assertTrue(.20 < sigmas[-2] < .24)
        self.assertNotEqual(media_render.omni_sigmas((512,512)),media_render.omni_sigmas((1024,1024)))

    def test_inline_file_directives_are_rejected_before_interacting_with_services(self):
        with patch.object(profiles, 'installed', return_value=True), patch.object(media_render.f, 'service') as service:
            for prompt in ('try <lora:test:1>', '<LORA:unexpected:2>', 'style <image:other.png>', '<embedding:other>'):
                with self.assertRaisesRegex(ValueError, 'LoRA'):
                    media_render.image(prompt, lambda _: None, {}, engine='omni8')
                with patch.object(media_render, 'installed', return_value=False), self.assertRaisesRegex(ValueError, 'LoRA'):
                    media_render.f.generate(prompt, lambda _: None, {})
            service.assert_not_called()

    def test_invalid_reference_count(self):
        with patch.object(media_render, 'session') as session:
            with self.assertRaisesRegex(ValueError,'four'):
                media_render.image('test',lambda _:None,{},source='file',references=('a','b','c','d'),engine='omni8')
            session.assert_not_called()

    def test_adapter_confirmation_required_even_on_successful_process_exit(self):
        from tempfile import TemporaryDirectory
        import sys
        report=media_render.OMNI_REPORT
        with TemporaryDirectory() as td:
            def check(script):
                media_render.run([sys.executable,'-c',script],Path(td),{},5,'failure',required_report=report)
            for incomplete in (b'',report.replace(b'448 /',b'320 /'),report.replace(b'diffusion:',b'encoder:')):
                with self.assertRaisesRegex(ValueError, 'adapter'):
                    check(f'print({incomplete!r}.decode())')
            check(f'print({report!r}.decode())')
            check(f'import os,time;os.write(1,{report[:19]!r});time.sleep(.32);os.write(1,{report[19:]!r})')

    def test_omni_text_and_ordered_sources_use_pinned_components(self):
        from tempfile import TemporaryDirectory
        from PIL import Image
        f = media_render.f
        colors = ['navy','crimson','gold','purple']
        with TemporaryDirectory() as td, patch.object(profiles,'installed',return_value=True), \
                patch.object(f,'service',return_value=False), \
                patch.multiple(f,DATA=Path(td),GENERATED=Path(td)/'generated'):
            sources=[]
            for i, color in enumerate(colors):
                img = Path(td)/f'{i}.png'
                Image.new('RGB',(141+i,88+i),color).save(img)
                sources.append(img)
            originals = [p.read_bytes() for p in sources]
            def verify(argv,temp,*args):
                self.assertEqual(args[-1],media_render.OMNI_REPORT)
                model,vae,encoder,vision,adapter=profiles.files('omni8')
                for flag,expected in [('--llm',encoder),('--diffusion-model',model),('--vae',vae),
                                      ('--lora-model-dir',adapter.parent),('--steps','8'),('--cfg-scale','1')]:
                    self.assertEqual(argv[argv.index(flag)+1], expected)
                self.assertNotIn('private sample', str(argv))
                self.assertEqual((temp/'prompt.txt').read_text(), 'private sample <lora:'+adapter.name+':1>')
                self.assertEqual('--llm_vision' in argv, bool(count))
                if count:
                    self.assertEqual(argv[argv.index('--llm_vision')+1],vision)
                self.assertEqual(argv.count('-r'),count)
                refs=[temp/argv[i+1] for i,val in enumerate(argv) if val=='-r']
                for i,path in enumerate(refs):
                    with Image.open(path) as im, Image.open(sources[i]) as original:
                        self.assertTrue(all(side%32==0 for side in im.size))
                        self.assertEqual(im.getpixel((0,0)), original.getpixel((0,0)))
                size=tuple(int(argv[argv.index(flag)+1]) for flag in ('-W','-H'))
                self.assertTrue(all(side%32==0 for side in size))
                Image.new('RGB',size,'blue').save(temp/'result.png')
            with patch.object(media_render,'run',side_effect=verify):
                for count in range(5):
                    path=media_render.image('private sample',lambda _:None,{},engine='omni8',
                                            source=sources[0] if count else None,references=sources[1:count])
                    self.assertTrue(path.is_file())
                    self.assertEqual([p.read_bytes() for p in sources],originals)
