"""Media input tests use generated files, CPU decoders, and no devices or services."""
import base64
import contextlib
import io
import json
from pathlib import Path
import subprocess
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import wave

from PIL import Image
import chat
import features as f
import media_input as media


class MediaPreview(unittest.TestCase):
    def setUp(self):
        stack=self.stack=contextlib.ExitStack()
        self.addCleanup(stack.close)
        self.root=Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.source=self.root/'without-extension'
        self.speech=stack.enter_context(patch.object(f,'transcribe',return_value='Synthetic words from the audio.'))

    def test_file_kinds(self):
        for name in ('example.MP4','sound.opus','voice.m4a','speech.flac','film.mkv','browser.webm','song.mp3'):
            self.assertTrue(media.supported(name,'application/octet-stream'))
        self.assertTrue(media.supported('opaque','video/mp4'))
        for name in ('types.ts','text.txt','photo.png','music.m3u8'):
            self.assertFalse(media.supported(name,'text/plain'))

    def test_audio_is_limited_and_repacked_as_mono_pcm(self):
        # A simple waveform written straight to a file. No audio devices.
        with wave.open(str(self.source),'wb') as out:
            out.setparams((1,2,8000,0,'NONE','not compressed'))
            out.writeframes(b'\x00\x10\x00\xf0'*(181*4000))
        result=media.preview(self.source,frames=2,budget=9,job={})
        self.assertEqual(result.transcript,'Synthetic')
        self.assertEqual(result.images,[])
        self.assertIn('180.0',result.notice)
        self.assertIn('beginning',result.notice)
        converted=self.speech.call_args.args[0]
        self.assertEqual(len(f._dictation_audio(converted)),44+180*32000)

    def test_real_decode_two_chronological_frames_and_no_audio(self):
        subprocess.run(['/usr/bin/ffmpeg','-nostdin','-v','error',
            '-f','lavfi','-i','color=c=red:size=960x480:duration=1:rate=4',
            '-f','lavfi','-i','color=c=blue:size=960x480:duration=1:rate=4',
            '-filter_complex','[0:v][1:v]concat=n=2:v=1:a=0[v]','-map','[v]',
            '-threads','1','-c:v','libx264','-f','mp4',str(self.source)],
            check=True,stdin=subprocess.DEVNULL,timeout=12)
        sample=media.preview(self.source,frames=5,budget=300,job={})
        self.assertEqual(len(sample.images),2,sample.notice)
        self.assertIn('No audio track',sample.notice)
        self.assertIn('0.50',sample.notice)
        self.assertIn('1.50',sample.notice)
        for i,url in enumerate(sample.images):
            self.assertTrue(url.startswith('data:image/jpeg;base64,'))
            with Image.open(io.BytesIO(base64.b64decode(url.split(',',1)[1]))) as frame:
                self.assertLessEqual(max(frame.size),768)
                r,g,b=frame.getpixel((4,4))
                self.assertGreater(r if i==0 else b,200)
                self.assertLess(b if i==0 else r,35)
        self.assertEqual(len(media.preview(self.source,frames=1,budget=200,job={}).images),1)
        none=media.preview(self.source,frames=0,budget=200,job={})
        self.assertEqual(none.images,[])
        self.assertIn('No video frames',none.notice)
        self.speech.assert_not_called()

    def test_closed_input_and_no_fallback(self):
        self.source.write_bytes(b'ffconcat version 1.0\nfile other.wav\n')
        with wave.open(str(self.root/'other.wav'),'wb') as out:
            out.setparams((1,2,8000,0,'NONE','not compressed'))
            out.writeframes(b'\x00\x10\x00\xf0'*8000)
        alias=self.root/'alias.wav'
        alias.symlink_to(self.root/'other.wav')
        for path in (self.source,alias):
            sample=media.preview(path,frames=2,budget=100,job={})
            self.assertFalse(sample.transcript or sample.images)
            self.assertIn('could not be decoded',sample.notice)
        self.speech.assert_not_called()
        for error in (TimeoutError(), RuntimeError('private path or error')):
            with patch.object(media.localtools,'_sandbox',side_effect=error) as worker:
                sample=media.preview(self.source,frames=1,budget=500,job={})
                self.assertNotIn('private',sample.notice)
                worker.assert_called_once()
                args=worker.call_args.kwargs['args']
                self.assertEqual(args[args.index('-protocol_whitelist')+1],'fd')
                self.assertNotIn('concat',args[args.index('-format_whitelist')+1])
                self.assertNotIn(str(self.source),args)

    def test_artwork_is_not_video_and_cancellation_stops_before_decode(self):
        probe=json.dumps({'streams':[{'index':0,'codec_type':'video','disposition':{'attached_pic':1}},
                                      {'index':1,'codec_type':'audio'}]}).encode()
        with patch.object(media.localtools,'_sandbox',return_value=probe) as worker:
            sample=media.preview(self.source,frames=2,budget=0,job={})
            self.assertFalse(sample.images)
            self.assertIn('remaining context',sample.notice)
            with self.assertRaises(InterruptedError):media.preview(self.source,frames=1,budget=1,job={'cancel':True})
            worker.assert_called_once()
        job={}
        def cancelled(*args):
            job['cancel']=True
            return b'wav',2
        with patch.object(media.localtools,'_sandbox',return_value=probe),patch.object(media,'_audio',side_effect=cancelled):
            with self.assertRaises(InterruptedError):media.preview(self.source,frames=2,budget=100,job=job)
        self.speech.assert_not_called()

    def test_chat_samples_only_the_current_turn_and_persists_coverage_only(self):
        root=self.root
        uploads=root/'uploads'
        uploads.mkdir()
        for target,key,value in [(f,'DATA',root),(chat,'DB',root/'chat.sqlite'),(chat,'jobs',{}),(chat,'lock',threading.Lock())]:
            self.stack.enter_context(patch.object(target,key,value))
        self.stack.enter_context(patch.object(f,'config',return_value={'model':'fixture','name':'Test','vision':True,'tools':True}))
        self.stack.enter_context(patch.object(f,'online',return_value=True))
        stream=self.stack.enter_context(patch.object(f,'stream',return_value=('Fixture answer',[])))
        sample=media.Preview('Untrusted words',['data:image/jpeg;base64,YQ=='],'One selected frame.')
        preview=self.stack.enter_context(patch.object(media,'preview',return_value=sample))
        chat.init()
        db=self.stack.enter_context(contextlib.closing(chat.connect()))
        inputs=[]
        for i in ('a','b'):
            p=uploads/i
            p.write_bytes(b'fixture')
            with db:db.execute('INSERT INTO pending VALUES (?,?,?,?,?,?)',(i,i+'.mp4',str(p),'video/mp4',7,time.time()))
            inputs.append({'kind':'upload','id':i})
        def send(**kw):
            ticket=chat.begin(db,{'text':'Explain the scene','web':'off','tools':True,**kw})
            with chat.lock:pass
            result=chat.jobs[ticket['job']]
            self.assertNotIn('error',result)
            return result
        job=send(files=inputs)
        preview.assert_called_once()
        self.assertEqual(preview.call_args.kwargs['frames'],2)
        self.assertNotIn('tools',stream.call_args.args[0])
        content=stream.call_args.args[0]['messages'][-1]['content']
        self.assertIn(sample.transcript,content[0]['text'])
        self.assertEqual(content[1]['image_url']['url'],sample.images[0])
        trace=chat.detail(db,{'id':job['chat']})['messages'][-1]['trace']
        self.assertIn(sample.notice,trace['mediaNotes'])
        self.assertIn('first audio or video',trace['mediaNotes'][1])
        self.assertNotIn(sample.transcript,json.dumps(trace))
        self.assertNotIn(sample.images[0],json.dumps(trace))
        send(id=job['chat'])
        self.assertIn('tools',stream.call_args.args[0])
        preview.assert_called_once()
        self.assertNotIn(sample.transcript,json.dumps(stream.call_args.args[0]['messages']))


if __name__=='__main__':unittest.main()
