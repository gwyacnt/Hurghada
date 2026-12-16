"""Media preferences, audio validation and model dispatch without installed weights."""
from contextlib import closing
from pathlib import Path
import copy
import os
import sqlite3
import media_intent
import subprocess
import tempfile
import unittest
from unittest.mock import patch, call

from PIL import Image

import audiovisual as av
import features as f
import media_profiles as profiles
import media_render as render


class Preferences(unittest.TestCase):
    def setUp(self):
        self.db=self.enterContext(closing(sqlite3.connect(':memory:')))
        self.db.execute('CREATE TABLE preferences(id TEXT PRIMARY KEY,value TEXT)')
        self.enterContext(patch.object(profiles,'supplied',return_value=True))
        self.ready=self.enterContext(patch.object(profiles,'installed',return_value=True))
        self.enterContext(patch.object(f,'image_ready',return_value=True))

    def test_defaults_are_independent(self):
        for mode,video,image in [('normal','ltx','klein4'),('unrestricted','ltx-open','klein9')]:
            data={'_modelProfile':mode,'video':True}
            profiles.resolve(self.db,data,{})
            self.assertEqual((data['videoEngine'],data['videoSound'],data['videoSeconds']),(video,'generated',10))
            data={'_modelProfile':mode,'picture':True}
            profiles.resolve(self.db,data,{})
            self.assertEqual(data['imageEngine'],image)

    def test_prompt_preferences_and_legacy_settings(self):
        import json
        legacy=copy.deepcopy(profiles.DEFAULTS)
        self.db.execute('INSERT INTO preferences VALUES(?,?)',(profiles.KEY,json.dumps(legacy)))
        prefs=profiles.read(self.db)
        self.assertEqual(prefs['normal']['promptMode'],'original')
        prefs['normal']['promptMode']='enhanced'
        prefs['unrestricted']['promptMode']='review'
        profiles.apply(self.db,prefs)
        self.assertEqual(profiles.read(self.db),prefs)
        # An older phone saving only duration/sound must not reset the prompt mode.
        profiles.apply(self.db,legacy)
        self.assertEqual(profiles.read(self.db),prefs)
        implicit=dict(_modelProfile='unrestricted',picture=True)
        profiles.resolve(self.db,implicit,{})
        self.assertEqual(implicit['promptMode'],'review')
        override=dict(_modelProfile='unrestricted',video=True,promptMode='original')
        profiles.resolve(self.db,override,{})
        self.assertEqual(override['promptMode'],'original')
        self.assertEqual(profiles.read(self.db),prefs)
        with self.assertRaises(ValueError):
            profiles.apply(self.db,dict(prefs,normal=dict(prefs['normal'],promptMode='unknown')))
        self.assertEqual(profiles.read(self.db),prefs)

    def test_select_and_persist_without_affecting_profile_or_access(self):
        self.db.execute("INSERT INTO preferences VALUES('web','true')")
        settings=profiles.read(self.db)
        settings['normal'].update(video='ltx-open',seconds=20,sound='silent')
        profiles.apply(self.db,settings)
        self.assertEqual(profiles.read(self.db),settings)
        self.assertEqual(self.db.execute("SELECT value FROM preferences WHERE id='web'").fetchone()[0],'true')
        d={'_modelProfile':'normal','video':True,'videoSeconds':15,'videoSound':'generated'}
        profiles.resolve(self.db,d,{})
        self.assertEqual(d['videoEngine'],'ltx-open')
        self.assertEqual(profiles.read(self.db)['normal']['seconds'],20)
        self.assertEqual(profiles.read(self.db)['unrestricted']['seconds'],10)
        d.update(retry='saved',videoEngine='fastwan')
        profiles.resolve(self.db,d,dict(videoEngine='ltx',videoSeconds=5,videoSound='generated'))
        self.assertEqual((d['videoEngine'],d['videoSeconds'],d['videoSound']),('ltx',5,'generated'))
        profiles.resolve(self.db,d,{})
        self.assertEqual((d['videoEngine'],d['videoSeconds'],d['videoSound']),('fastwan',5,'silent'))

    def test_reject_invalid_settings_before_writing(self):
        before=profiles.read(self.db)
        for override in [dict(seconds=True),dict(seconds=12),dict(seconds=5.0),dict(image='../file'),
                         dict(video=[]),dict(sound='music'),dict(video='fastwan'),dict(image=None)]:
            changed=copy.deepcopy(before)
            changed['normal'].update(override)
            with self.assertRaises(ValueError):profiles.apply(self.db,changed)
            self.assertEqual(profiles.read(self.db),before)
        self.ready.return_value=False
        changed=copy.deepcopy(before)
        changed['normal']['image']='klein9'
        with self.assertRaises(ValueError):profiles.apply(self.db,changed)
        # Keep a disconnected drive selected, never silently send a prompt to a different engine.
        profiles.apply(self.db,before)
        with self.assertRaises(ValueError):profiles.resolve(self.db,{'video':True,'_modelProfile':'unrestricted'},{})

    def test_chat_knows_current_media_actions(self):
        for mode in profiles.MODES:
            note=profiles.guidance(self.db,mode)
            self.assertIn('generated audio',note)
            self.assertIn('latest image in this chat',note)
            self.assertIn('Create video',note)
            self.assertNotIn('Animate image',note)
        prefs=profiles.read(self.db)
        prefs['normal'].update(video='fastwan',seconds=5,sound='silent')
        profiles.apply(self.db,prefs)
        self.assertIn('5 s, silent',profiles.guidance(self.db,'normal'))
        self.assertNotIn('generated audio',profiles.guidance(self.db,'normal'))
        self.ready.return_value=False
        self.assertEqual(profiles.guidance(self.db,'unrestricted'),'')

    def test_progress_ignores_model_loading_and_other_step_counts(self):
        self.assertEqual(render._sampling_step(b'loading 3/3',8,0),0)
        self.assertEqual(render._sampling_step(b'3/3 loaded 1/8 2/8 1/4',8,0),2)
        self.assertEqual(render._sampling_step(b'1/8',8,3),3)
        self.assertEqual(render._sampling_step(b'8 / 8',8,7),8)
        self.assertEqual(render._sampling_step(b'3/3',3,2),3)

    def test_extract_only_allowed_clip_settings(self):
        for result,expected in [('20 SOUND',dict(videoSeconds=20,videoSound='generated')),
                                ('5 SILENT',dict(videoSeconds=5,videoSound='silent')),
                                ('DEFAULT SILENT',dict(videoSound='silent')),('DEFAULT DEFAULT',{}),
                                ('file:///other',{}),('20 SILENT plus text',{}),('9999 SOUND',{})]:
            d={'text':'user scene'}
            with patch.object(media_intent,'_classify',return_value=result):
                media_intent.clip_settings(d)
            self.assertEqual(d,dict(text='user scene',**expected))

    def test_legacy_or_opt_out(self):
        with patch.object(profiles,'supplied',return_value=False):
            for preset in profiles.read(self.db).values():
                self.assertEqual(preset,dict(image='klein4',video='fastwan',seconds=5,sound='silent',promptMode='original'))


class LocalRender(unittest.TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.generated=self.root/'generated'
        self.generated.mkdir()
        self.enterContext(patch.multiple(f,DATA=self.root,GENERATED=self.generated))
        self.enterContext(patch.object(profiles,'installed',return_value=True))
        self.service=self.enterContext(patch.object(f,'service',return_value=True))

    def test_large_editor_has_independent_encoder_and_transformer(self):
        def fake(args,temp,*rest):
            model,encoder=profiles.files('klein9')
            self.assertEqual(args[args.index('--diffusion-model')+1],model)
            self.assertEqual(args[args.index('--llm')+1],encoder)
            self.assertEqual(args[args.index('--vae')+1].name,'flux2-vae.safetensors')
            self.assertNotIn('private prompt',args)
            Image.new('RGB',(1024,1024),'green').save(temp/'result.png')
        with patch.object(render,'run',side_effect=fake):
            output=f.generate('private prompt',lambda _:None,{},engine='klein9')
            self.assertTrue(output.is_file())
        self.assertEqual(self.service.call_args_list,[call('is-active'),call('stop'),call('start')])

    def test_sound_track_and_model_paths(self):
        for mode in ('ltx','ltx-open'):
            for seconds in profiles.DURATIONS:
                args=av.renderer(mode,(512,288),seconds,'generated',True)
                self.assertEqual(int(args[args.index('--video-frames')+1]),seconds*av.FPS+1)
                self.assertIn('--init-img',args)
                self.assertIn('--audio-vae',args)
                self.assertEqual(args[args.index('-o')+1],'rendered.avi')
                self.assertIn('--temporal-tiling',args)
                for name in profiles.files(mode):self.assertIn(name,args)
                silent=av.renderer(mode,(512,288),seconds,'silent',False)
                self.assertNotIn('--init-img',silent)
                self.assertNotIn('--audio-vae',silent)

    def test_failure_leaves_no_files_and_restores_chat(self):
        with patch.object(render,'run',side_effect=InterruptedError):
            with self.assertRaises(InterruptedError):
                av.render('test','square',self.generated/'clip.mp4',lambda _:None,{},
                          engine='ltx-open',seconds=10,sound='generated')
        self.assertEqual(list(self.generated.iterdir()),[])
        self.assertEqual(self.service.call_args_list,[call('is-active'),call('stop'),call('start')])

    def test_complete_real_mux_and_silent_rejection(self):
        if not av.shutil.which('ffmpeg') or not av.shutil.which('ffprobe'):
            self.skipTest('requires FFmpeg')
        temp=self.root
        size=(64,32)
        def waveform(sound=None,frames=121):
            args=['ffmpeg','-nostdin','-v','error','-y','-f','lavfi','-i','color=c=blue:s=64x32:r=24']
            if sound:args+=['-f','lavfi','-i',sound,'-c:a','pcm_s16le','-ar','24000']
            subprocess.run([*args,'-t',str(frames/24),'-c:v','mjpeg',temp/'rendered.avi'],check=True)
        waveform(frames=120)
        with self.assertRaisesRegex(ValueError,'incomplete'):av.encode(temp,size,{},5,'silent')
        waveform()
        with self.assertRaisesRegex(ValueError,'audio'):av.encode(temp,size,{},5,'generated')
        waveform('anullsrc')
        with self.assertRaisesRegex(ValueError,'silent'):av.encode(temp,size,{},5,'generated')
        waveform('sine=frequency=600')
        av.encode(temp,size,{},5,'generated')
        with self.assertRaises(ValueError):av.validate(temp/'clip.mp4',size,5,'silent')
        (temp/'clip.mp4').unlink()
        (temp/'poster.jpg').unlink()
        av.encode(temp,size,{},5,'silent')
        with self.assertRaises(ValueError):av.validate(temp/'clip.mp4',size,5,'generated')
