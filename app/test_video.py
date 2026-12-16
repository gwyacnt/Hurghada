"""Media tests run without real weights and never stop a running chat service."""
from pathlib import Path
import contextlib
import json
import shutil
import sqlite3
import tempfile
import threading
import time
import unittest
from unittest.mock import patch, call

from PIL import Image

import features as f
import creations
import media_intent
import media_render as render
import video


class Routing(unittest.TestCase):
    def test_select_once_and_reuse_reference(self):
        for label, src, want in (('DRAW',False,'picture'),('EDIT',True,'picture'),('FILM',False,'video'),
                                ('ANIMATE',True,'video'),('CHAT',False,None)):
            d = {'text':'a request'}
            with patch.object(media_intent, 'classify', return_value=label+' PORTRAIT') as pick:
                self.assertEqual(media_intent.choose(d, False), None if src else want)
                self.assertEqual(media_intent.choose(d, True), want)
                pick.assert_called_once()
                self.assertEqual(d['_inferredShape'],'portrait')

    def test_no_tool_on_non_label_or_failure(self):
        for value in (None, '', 'To FILM', 'DRAW /tmp/file', 'EDIT. More text', 'video', 'CHAT'):
            with patch.object(media_intent, 'classify', return_value=value):
                self.assertIsNone(media_intent.choose({'text':'test'},True))
        with patch.object(media_intent, 'classify', side_effect=TimeoutError()):
            self.assertIsNone(media_intent.choose({'text':'test'},True))

    def test_chat_only(self):
        with patch.object(media_intent, 'classify') as pick:
            for field in ('retry','continue','textOnly','sources'):
                self.assertIsNone(media_intent.choose({'text':'test',field:True},False))
            pick.assert_not_called()


class LocalMedia(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.files = self.root/'generated'
        self.files.mkdir()
        self.out = self.files/'clip.mp4'
        self.source = self.root/'reference.png'
        Image.new('RGB',(140,70),'olivedrab').save(self.source)
        self.calls = []
        self.service = self.enterContext(patch.object(f, 'service', return_value=True))
        self.enterContext(patch.multiple(f, DATA=self.root, GENERATED=self.files))
        self.enterContext(patch.object(video, 'ready', return_value=True))
        self.enterContext(patch.object(render, 'installed', return_value=True))

    def test_reference_frame_preserves_source(self):
        raw = self.source.read_bytes()
        dest = self.root/'converted.png'
        render.prepare_image(self.source,dest,video_size=(480,832))
        with Image.open(dest) as p:self.assertEqual(p.size,(480,832))
        self.assertEqual(raw,self.source.read_bytes())
        self.assertEqual(render.dimensions('auto'),(1024,1024))
        w,h = render.dimensions('auto',(1000,460))
        self.assertLess(abs(w/h-1000/460),.05)
        for x in (w,h):self.assertEqual(x%16,0)

    def test_image_uses_conditioning_and_private_prompt(self):
        def fake(argv,temp,*args):
            self.assertIn('-r',argv)
            self.assertTrue((temp/'source.png').is_file())
            self.assertEqual((temp/'prompt.txt').read_text(),'private text')
            self.assertNotIn('private text',argv)
            Image.new('RGB',(768,1152),'plum').save(temp/'result.png')
        with patch.object(render,'run',side_effect=fake):
            out = f.generate('private text',self.calls.append,{},source=self.source,shape='portrait')
        self.assertEqual([out],list(self.files.iterdir()))
        self.assertEqual(self.service.call_args_list,[call('is-active'),call('stop'),call('start')])

    def test_region_preserves_alpha_and_pixels_outside_selection(self):
        rgba=Image.new('RGBA',(140,70),(21,34,156,127))
        rgba.putpixel((139,69),(5,38,10,60))
        rgba.save(self.source)
        original=self.source.read_bytes()
        def fake(argv,temp,*args):
            self.assertIn('-r',argv)
            size=tuple(int(argv[argv.index(flag)+1]) for flag in ('-W','-H'))
            Image.new('RGB',size,'red').save(temp/'result.png')
        with patch.object(render,'run',side_effect=fake):
            out=render.image('Change color',self.calls.append,{},source=self.source,region=[0.25,0.2,0.75,0.8])
        with Image.open(out) as result:
            self.assertEqual(result.size,rgba.size)
            self.assertEqual(result.getpixel((70,35)),(255,0,0,255))
            for box in ((0,0,35,70),(105,0,140,70),(0,0,140,14),(0,56,140,70)):
                self.assertEqual(result.crop(box).tobytes(),rgba.crop(box).tobytes())
        self.assertEqual(original,self.source.read_bytes())

    def test_region_at_edges_and_on_small_sources(self):
        for region in ([0,0,.01,1],[.6,.6,1,1],[0,0,1,1]):
            dest=self.root/'context.png'
            size,selection=render.region_input(self.source,dest,region)
            Image.new('RGB',size,'navy').save(dest)
            render.merge_region(dest,selection)
            with Image.open(dest) as result:self.assertEqual(result.size,(140,70))

    def test_validate_before_engine_pause(self):
        for shape,output in (('tall',self.out),('square',self.root/'outside.mp4')):
            with self.assertRaises(ValueError):video.render('test',shape,output,self.calls.append,{})
        with self.assertRaises(InterruptedError):
            video.render('test','square',self.out,self.calls.append,{'cancel':True})
        self.service.assert_not_called()

    def test_failed_or_stopped_does_not_leave_private_files(self):
        for error in (ValueError('backend'),InterruptedError()):
            with patch.object(render,'run',side_effect=error):
                with self.assertRaises(type(error)):
                    video.render('private prompt','portrait',self.out,self.calls.append,{},self.source)
            self.assertEqual(list(self.files.iterdir()),[])
            self.assertEqual(self.service.call_args_list[-1],call('start'))

    def test_never_start_previously_stopped_service(self):
        self.service.return_value=False
        with render.session('test',self.calls.append,{}) as folder:
            self.assertTrue((folder/'prompt.txt').exists())
        self.service.assert_called_once_with('is-active')
        self.assertFalse(folder.exists())

    def test_cancel_subprocess(self):
        job={}
        timer=threading.Timer(.25,job.update,args=({'cancel':True},))
        timer.start()
        self.addCleanup(timer.cancel)
        t=time.monotonic()
        with self.assertRaises(InterruptedError):
            render.run(['sleep','8'],self.root,job,5,'failure')
        self.assertLess(time.monotonic()-t,4)

    def test_incomplete_stream_rejected(self):
        with self.assertRaisesRegex(ValueError,'incomplete'):
            video.encode(self.root,(96,64),{})

    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), 'optional MP4 encoder')
    def test_real_encoding_and_poster(self):
        def fake(argv,temp,*args):
            self.assertIn('--init-img',argv)
            self.assertEqual(argv[argv.index('-M')+1],'vid_gen')
            self.assertNotIn('private',argv)
            for i in range(video.FRAMES):
                Image.new('RGB',(96,64),(3*i,64,100)).save(temp/f'frame-{i:03}.png')
        real=render.run
        def run(argv,*args):
            return real(argv,*args) if argv[0]=='ffmpeg' else fake(argv,*args)
        with patch.object(render,'run',side_effect=run),patch.dict(video.SIZES,square=(96,64)):
            output=video.render('private','square',self.out,self.calls.append,{},source=self.source)
        self.assertEqual(output,self.out)
        mp4=output.read_bytes()
        self.assertLess(mp4.index(b'moov'),mp4.index(b'mdat'))
        self.assertNotIn(b'private',mp4)
        with Image.open(output.with_suffix('.jpg')) as poster:self.assertEqual(poster.size,(96,64))
        self.assertEqual(len(list(self.files.iterdir())),2)

    def test_gallery_paginates_and_excludes_uploads_and_imports(self):
        with contextlib.closing(sqlite3.connect(':memory:')) as c:
            c.row_factory=sqlite3.Row
            c.executescript("""
              CREATE TABLE messages(id,chat_id,parent_id,role,content,created,source);
              CREATE TABLE attachments(id,chat_id,message_id,name,path,mime,size,source);
              CREATE TABLE traces(mid,data);
              INSERT INTO messages VALUES('u','chat',NULL,'user','private local prompt',1,'local');
            """)
            for i,origin in enumerate(('local','local','imported')):
                c.execute("INSERT INTO messages VALUES(?,'chat','u','assistant','ok',?,?)",(i,i+2,origin))
                c.execute("INSERT INTO attachments VALUES(?,'chat',?,'result',?,'video/mp4',20,'local')",(i,i,str(self.out)))
                c.execute("INSERT INTO traces VALUES(?,?)",(i,json.dumps({'videoShape':'square','private':'trace'})))
            c.execute("INSERT INTO attachments VALUES(8,'chat','u','upload','/hidden','image/png',14,'local')")
            self.out.write_bytes(b'clip')
            first=creations.list_items(c,{'limit':1})
            self.assertTrue(first['more'])
            self.assertEqual(first['items'][0]['id'],1)
            self.assertTrue(first['items'][0]['available'])
            self.assertEqual(first['items'][0]['videoShape'],'square')
            for k in ('path','trace','private'):self.assertNotIn(k,first['items'][0])
            self.out.unlink()
            last=creations.list_items(c,{'offset':1})
            self.assertFalse(last['more'])
            self.assertEqual(len(last['items']),1)
            self.assertFalse(last['items'][0]['available'])
            for bad in (-1, False, '0', 2**65):
                with self.assertRaises(ValueError):creations.list_items(c,{'offset':bad})

class Screenshots(unittest.TestCase):
    def test_capture_is_interactive_desktop_draft_only(self):
        import control
        with tempfile.TemporaryDirectory() as test_home, patch.object(f,'DATA',Path(test_home)):
            (f.DATA/'web.key').write_bytes(b'synthetic test key')
            import server
        with tempfile.TemporaryDirectory() as name,contextlib.closing(sqlite3.connect(':memory:')) as c:
            root=Path(name)
            (root/'uploads').mkdir()
            source=root/'synthetic.png'
            Image.new('RGB',(42,25),'blue').save(source)
            c.execute('CREATE TABLE pending(id,name,path,mime,size,created)')
            with patch.object(f,'DATA',root),patch.object(control,'_share_screen',return_value=source) as portal:
                with self.assertRaises(ValueError):server.api(c,'screenshot',{'_desktop':False})
                portal.assert_not_called()
                with patch.object(control,'_share_screen',side_effect=ValueError('Cancelled')):
                    with self.assertRaises(ValueError):server.api(c,'screenshot',{'_desktop':True})
                self.assertEqual(list((root/'uploads').iterdir()),[])
                capture=server.api(c,'screenshot',{'_desktop':True})
                portal.assert_called_once_with()
            self.assertEqual(capture['kind'],'upload')
            self.assertNotIn('path',capture)
            self.assertEqual(capture['mime'],'image/png')
            import base64, io
            with Image.open(io.BytesIO(base64.b64decode(capture['preview'],validate=True))) as thumb:
                self.assertEqual((thumb.format,thumb.size),('JPEG',(42,25)))
            self.assertTrue(source.is_file())
            with Image.open(root/'uploads'/capture['id']) as image:self.assertEqual(image.size,(42,25))
            self.assertEqual(c.execute('SELECT count(*) FROM pending').fetchone()[0],1)


class RoutingCounters(unittest.TestCase):
    def test_accounting_sends_only_one_local_text_request(self):
        from unittest.mock import MagicMock
        reply=MagicMock()
        reply.__enter__.return_value=reply
        reply.json.return_value={'choices':[{'message':{'content':'ANIMATE SQUARE'}}],
                                 'usage':{'prompt_tokens':125,'completion_tokens':3}}
        d={'text':'Animate the image.'}
        with patch.object(f,'engine_request',return_value=reply) as ask:
            self.assertIsNone(media_intent.choose(d,False))
            self.assertEqual('video',media_intent.choose(d,True))
            ask.assert_called_once()
            self.assertEqual(ask.call_args[0][0],'chat/completions')
            self.assertEqual(d['_routeUsage'],{'input':125,'output':3,'requests':1})
            self.assertEqual(d['_inferredShape'],'square')
