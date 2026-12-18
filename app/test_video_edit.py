"""Public, deterministic tests of the full-clip editor's desktop boundary."""
import json
from pathlib import Path
import shutil
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from PIL import Image

import features as f
import video_edit as edit
from test_video_edit_worker import HAS_ENCODER, SIZE, clip, timestamps


class VideoSettings(unittest.TestCase):
    def test_profile_only_selects_new_subject_renderer(self):
        import chat
        for profile,engine in [('normal','ltx'),('unrestricted','ltx-open')]:
            flow=SimpleNamespace(profile=profile,info={'fps':'24','frames':144},
                                 images=['reference'],d={'promptMode':'original'},settings={},
                                 c=None,text='Join the others.')
            with self.subTest(profile=profile), patch.object(chat,'_source_image',return_value=(None,'portrait')), \
                    patch.object(edit.media_profiles,'resolve') as resolve:
                options=edit.subject_settings(flow)
            resolve.assert_called_once()
            self.assertEqual(options['videoEngine'],engine)
            self.assertEqual(options['videoSound'],'silent')
            self.assertEqual(options['videoSeconds'],10)
            self.assertEqual(options['videoShape'],'portrait')
            self.assertIn(flow.text,options['text'])

    def test_probe_rejects_unsupported_or_misreported_video(self):
        video=dict(codec_type='video',codec_name='h264',width=192,height=128,
                   avg_frame_rate='12',r_frame_rate='12',duration=1,nb_frames=12)
        for override in [dict(nb_frames='13'),dict(r_frame_rate='30'),dict(width=4000),
                         dict(height=127),dict(side_data_list=[dict(rotation=90)]),
                         dict(codec_name='gif'),dict(start_time=.1),dict(duration=99)]:
            data=json.dumps(dict(streams=[{**video,**override}])).encode()
            with self.subTest(override=override),patch.object(edit.subprocess,'check_output',return_value=data):
                with self.assertRaises(ValueError):
                    edit.probe('fixture.mp4')


    def test_exact_presentation_timing_and_bounded_aac_padding(self):
        video=dict(codec_type='video',codec_name='h264',width=192,height=128,time_base='1/1200',
                   avg_frame_rate='12',r_frame_rate='12',duration=1,nb_frames=12)
        audio=dict(codec_type='audio',codec_name='aac',sample_rate=48000,channels=2)
        def probe(times,duration=1):
            streams=json.dumps(dict(streams=[video,dict(audio,duration=duration)]))
            pts=json.dumps(dict(packets=[dict(pts=t) for t in times]))
            with patch.object(edit.subprocess,'check_output',side_effect=[streams,pts]):
                return edit.probe('fixture.mp4')
        # B-frames may be decoded out of presentation order.
        valid=[0,300,100,200,*range(400,1200,100)]
        self.assertTrue(probe(valid,1.022)['audio'])
        for times in (valid[:-1],valid+[1200],[0,310,100,200,*valid[4:]],
                      [0,300,100,100,*valid[4:]]):
            with self.subTest(times=times),self.assertRaises(ValueError):
                probe(times)
        for duration in (.5,1.5,900):
            with self.subTest(duration=duration),self.assertRaises(ValueError):
                probe(valid,duration)


@unittest.skipUnless(HAS_ENCODER,'requires FFmpeg')
class VideoEdit(unittest.TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.folder=self.root/'generated'
        self.folder.mkdir()
        self.enterContext(patch.multiple(f,ROOT=self.root,DATA=self.root,GENERATED=self.folder))
        self.enterContext(patch.object(edit.media_profiles,'folder',return_value=self.root/'models'))
        # Exercise the actual isolated worker transport with a local test double.
        python=self.root/'portrait-venv/bin/python'
        python.parent.mkdir(parents=True)
        python.symlink_to(sys.executable)
        self.worker=self.root/'video_edit_worker.py'
        self.source=clip(self.folder/'shot with spaces.mp4')
        self.layer=self.folder/'guide.png'
        Image.new('RGB',SIZE,(5,20,180)).save(self.layer)
        self.output=self.folder/'edit.mp4'
        self.events=[]
        self.enterContext(patch.object(edit.shutil,'disk_usage',return_value=SimpleNamespace(free=4*1024**3)))

    def composite(self,kind='propagate',job=None):
        return edit.composite(self.source,self.layer,kind,'auto',self.output,
                              {} if job is None else job,self.events.append)

    def test_check_packets_timestamps_preview_progress_and_original(self):
        self.layer=clip(self.folder/'layer.mp4',rate=6,tone=None,layer=True)
        original=self.source.read_bytes()
        self.worker.write_text("""import json,subprocess
from pathlib import Path
spec=json.loads(Path('job.json').read_text())
assert spec['rateRatio']==.5 and spec['layerFrames']==6
print('frame 1',flush=True)
subprocess.run(['ffmpeg','-nostdin','-v','error','-i',spec['source'],'-vf','hflip',
                '-c:v','libx264','-c:a','copy','result.mp4'],check=True)
print('frame 12')
print('done '+json.dumps({'frames':12,'side':'right'}))
""")
        report=self.composite('person')
        self.assertEqual(self.events[:2],['Editing frame 1 of 12','Editing frame 12 of 12'])
        self.assertEqual(report['frames'],12)
        self.assertEqual(report['fps'],'12')
        self.assertTrue(report['audioCopied'])
        self.assertEqual(self.source.read_bytes(),original)
        self.assertNotEqual(self.output.read_bytes(),original)
        self.assertEqual(timestamps(self.output),timestamps(self.source))
        self.assertEqual(timestamps(self.output,True),timestamps(self.source,True))
        with Image.open(self.output.with_suffix('.jpg')) as poster:
            self.assertEqual(poster.size,SIZE)
            self.assertGreater(poster.getpixel((173,77))[0],150)

    def test_discard_changed_sound_or_timing_and_remove_temporary_files(self):
        for rate,tone,error in [(12,880,'audio'),(6,440,'timing')]:
            def incorrect(temp,spec,job,notify):
                clip(temp/'result.mp4',rate=rate,tone=tone)
                return dict(frames=spec['frames'])
            with self.subTest(rate=rate,tone=tone),patch.object(edit,'_worker',side_effect=incorrect):
                with self.assertRaisesRegex(ValueError,error):
                    self.composite()
                self.assertEqual(set(self.folder.iterdir()),{self.source,self.layer})

    def test_worker_failure_and_cancellation_leave_no_outputs(self):
        self.worker.write_text("""from pathlib import Path
import sys
Path('result.mp4').touch()
print('error Cannot isolate a subject.')
sys.exit(1)
""")
        with self.assertRaisesRegex(ValueError,'isolate'):
            self.composite()
        self.worker.write_text("""import time
print('frame 1',flush=True)
time.sleep(30)
""")
        job={}
        with self.assertRaises(InterruptedError):
            edit.composite(self.source,self.layer,'propagate','auto',self.output,job,
                           lambda stage:job.update(cancel=True))
        self.assertEqual(set(self.folder.iterdir()),{self.source,self.layer})

    def test_missing_editor_stops_before_render(self):
        (self.root/'portrait-venv/bin/python').unlink()
        flow=SimpleNamespace(clip=SimpleNamespace(source=lambda:self.source))
        with self.assertRaisesRegex(ValueError,'setup'):
            edit.prepare(flow)

    def test_prepare_reads_original_when_preview_missing(self):
        flow=SimpleNamespace(clip=SimpleNamespace(source=lambda:self.source,motion='slow pan'),
                             text='Recolor the square.',method='propagate',job={},
                             plan={},cache={},images=[],new=[],flow=Mock())
        edit.prepare(flow)
        self.assertEqual(flow.info,dict(size=SIZE,fps='12',frames=12,audio=True))
        self.assertEqual(flow.new,flow.images)
        self.assertEqual(flow.source,self.source)
        with Image.open(flow.images[0]) as guide:
            self.assertGreater(guide.getpixel((19,77))[0],150)

    def test_reject_outside_path_overwrite_and_invalid_action(self):
        outside=self.root/'outside.mp4'
        shutil.copyfile(self.source,outside)
        before=self.source.read_bytes()
        with patch.object(edit,'_worker') as worker:
            for src,dst,kind in [(outside,self.output,'person'),(self.source,self.source,'propagate'),
                                 (self.source,self.output,'shell')]:
                with self.assertRaises(ValueError):
                    edit.composite(src,self.layer,kind,'auto',dst,{},self.events.append)
            worker.assert_not_called()
        self.assertEqual(before,self.source.read_bytes())
