"""Small non-human video fixtures. Run the OpenCV tests in portrait-venv."""
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

HAS_ENCODER = bool(shutil.which('ffmpeg') and shutil.which('ffprobe'))
HAS_WORKER = all(importlib.util.find_spec(k) for k in ('cv2','numpy','onnxruntime'))
SIZE = (192,128)


def clip(path, rate=12, tone=440, layer=False):
    """One second, one moving square. Source and layer move independently."""
    frames = []
    for i in range(rate):
        frame = Image.new('RGB', SIZE, (15,15,15))
        x = 116 + 6*i if layer else 10 + 3*i
        color = (0,240,0) if layer else (235,0,0)
        frame.paste(color, (x,68,x+18,86))
        frames.append(frame.tobytes())
    args = ['ffmpeg','-nostdin','-v','error','-f','rawvideo','-pix_fmt','rgb24',
            '-s','%dx%d'%SIZE,'-framerate',str(rate),'-i','-']
    if tone:
        args += ['-f','lavfi','-i',f'sine=frequency={tone}:duration=1:sample_rate=48000',
                 '-c:a','aac']
    subprocess.run(args + ['-c:v','libx264','-threads','2','-crf','12','-pix_fmt','yuv420p',path],
                   input=b''.join(frames), check=True, timeout=15)
    return path


def timestamps(path, audio=False):
    args = ['ffprobe','-v','error','-of','json','-select_streams','a:0' if audio else 'v:0']
    if audio:
        args += ['-show_entries','packet=pts_time,duration_time,data_hash','-show_data_hash','sha256']
    else:
        args += ['-show_entries','frame=best_effort_timestamp_time']
    return json.loads(subprocess.check_output([*args,path], timeout=10))['packets' if audio else 'frames']


@unittest.skipUnless(HAS_ENCODER and HAS_WORKER,'requires FFmpeg and portrait-venv')
class FullClipWorker(unittest.TestCase):
    def setUp(self):
        import video_edit_worker as worker
        self.worker = worker
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(contextlib.chdir(self.root))
        self.output = self.root/'result.mp4'
        self.report = self.enterContext(contextlib.redirect_stdout(io.StringIO()))

    def run_edit(self, audio, **options):
        original = clip(self.root/'input.mp4',tone=440 if audio else None)
        before = original.read_bytes()
        self.worker.run(dict(size=SIZE, fps='12', frames=12, models=str(self.root),
                             source=str(original),audio=audio,**options))
        self.assertEqual(original.read_bytes(), before)
        self.assertEqual(timestamps(self.output), timestamps(original))
        self.assertEqual(timestamps(self.output, True), timestamps(original, True))
        self.assertEqual(len(timestamps(self.output)), 12)
        lines = self.report.getvalue().splitlines()
        self.assertIn('frame 12', lines)
        result = json.loads(lines[-1].removeprefix('done '))
        self.assertEqual(result['frames'], 12)
        return result

    def assert_motion(self, actor):
        # Check all decoded frames. A frozen first frame or a new guessed
        # trajectory cannot satisfy these positions at the original timestamps.
        with self.worker.frames(self.output, SIZE) as read:
            for i in range(12):
                frame = read()
                self.assertIsNotNone(frame)
                red = frame[77,:,2] > 170
                self.assertAlmostEqual(red.nonzero()[0].mean(),18.5+3*i,delta=1)
                if actor:
                    green = frame[77,:,1] > 170
                    self.assertAlmostEqual(green.nonzero()[0].mean(),124.5+6*(i//2),delta=1)
                else:
                    self.assertGreater(frame[24,148,0],160)
            self.assertIsNone(read())

    def test_combine_independent_motion_and_copy_original_packets(self):
        np = self.worker.np
        matte = self.worker.person_matte
        def place(img,*_):
            return img,(img[:,:,1]>160).astype(np.float32)
        def first(frame,img,models,side):
            return *place(img),dict(side=side)
        layer = clip(self.root/'subject.mp4',rate=6,tone=880,layer=True)
        with patch.multiple(matte,make_layer=first,place_layer=place,
                            faces=lambda *_:[(100,24,17,17)],
                            segment=lambda img,_: (img[:,:,2]>160).astype(np.float32)):
            result = self.run_edit(True, kind='person', side='right', layer=str(layer),
                                   rateRatio=.5,layerSize=SIZE,layerFrames=6)
        self.assertEqual(result['side'],'right')
        self.assertGreater(result['visibleFraction'],.008)
        self.assert_motion(True)

    def test_drop_synthetic_fade_before_resampling_only_the_subject(self):
        def sample(levels):
            it=iter(self.worker.np.full((32,32,3),v,self.worker.np.uint8) for v in levels)
            return contextlib.nullcontext(lambda:next(it,None))
        spec=dict(layer='actor.mp4',layerSize=SIZE,layerFrames=24,frames=24,rateRatio=1,fps='24')
        with patch.object(self.worker.person_matte,'faces',return_value=[(2,2,9,10)]):
            for levels,expected in (([100]*24,24),([100]*21+[80,55,2],20),([100]*18+[90,76,62,54,30,4],17)):
                with patch.object(self.worker,'frames',return_value=sample(levels)):
                    self.assertEqual(self.worker.usable_motion(spec,None),expected)

    def test_short_subject_cut_holds_only_the_added_person(self):
        track = self.worker.SubjectTrack('24')
        good = [(100,45,38,38)]
        self.assertEqual(track.select('original',good),'original')
        for suspect in ([],[(99,46,16,14)],[(12,45,38,38)],good*2):
            self.assertEqual(track.select('cut',suspect),'original')
        self.assertEqual(track.select('recovered',good),'recovered')
        self.assertEqual(track.held,4)
        for i in range(6):
            self.assertEqual(track.select(i,[]),'recovered')
        with self.assertRaisesRegex(ValueError,'out of view'):
            track.select('lost',[])

    def test_propagate_edit_preserves_moving_source_and_silence(self):
        guide = self.root/'guide.png'
        first = Image.new('RGB', SIZE, (15,15,15))
        first.paste((235,0,0),(10,68,28,86))
        first.paste((0,0,220),(132,12,164,36))
        first.save(guide)
        self.run_edit(False,kind='propagate',layer=str(guide))
        self.assert_motion(False)

    def test_background_registration_and_occlusion(self):
        np = self.worker.np
        frame = np.full((16,20,3),80,np.uint8)
        layer = np.full_like(frame,200)
        mask = np.zeros((16,20),np.float32)
        mask[2:10,1:5] = 1
        actor = np.zeros_like(mask)
        actor[:6,:] = 1
        output,area = self.worker.composite(frame,layer,mask,actor,np.float32([[1,0,4],[0,1,0]]))
        expected = frame.copy()
        expected[6:10,5:9] = 200
        np.testing.assert_array_equal(output,expected)
        self.assertAlmostEqual(area,16/320)

    def test_unchanged_guide_rejected(self):
        frame = self.worker.np.zeros((128,192,3),self.worker.np.uint8)
        with self.assertRaisesRegex(ValueError,'unchanged'):
            self.worker.Propagation(frame,frame)

    def test_follow_camera_motion_across_multiple_frames(self):
        np = self.worker.np
        rng = np.random.default_rng(42)
        scene = rng.integers(0,255,(128,208,3),dtype=np.uint8)
        tracker = self.worker.Camera()
        mask = np.zeros((128,192),np.float32)
        mask[:,50:130] = 1
        for offset in range(0,10,2):
            # Pan over a stationary texture while a foreground area changes.
            frame = scene[:,offset:offset+192].copy()
            frame[:,62+offset:100+offset] = (26,148,174)
            transform = tracker.track(frame,mask)
            self.assertAlmostEqual(transform[0,2],-offset,delta=.5)
            self.assertAlmostEqual(transform[1,2],0,delta=.5)

    def test_propagation_stops_at_cut(self):
        np = self.worker.np
        frame = np.zeros((128,192,3),np.uint8)
        transfer = self.worker.Propagation(frame,frame+30)
        transfer.apply(frame)
        with self.assertRaisesRegex(ValueError,'shots'):
            transfer.apply(frame+225)

    def test_actor_tracking_ignores_flash_and_rejects_sustained_scene_cut(self):
        np = self.worker.np
        tracker = self.worker.Camera()
        dark = np.zeros((128,192,3),np.uint8)
        mask = np.zeros((128,192),np.float32)
        for frame in (dark,dark+225,dark,dark,dark+225):
            tracker.track(frame,mask)
        with self.assertRaisesRegex(ValueError,'shots'):
            tracker.track(dark+225,mask)

    def test_decoder_error_after_last_frame_is_not_clean_eof(self):
        with patch.object(self.worker.subprocess,'Popen') as launch:
            proc = launch.return_value.__enter__.return_value
            proc.stdout.read.side_effect = [bytes(SIZE[0]*SIZE[1]*3),b'']
            proc.wait.return_value = 1
            with self.worker.frames('fixture.mp4', SIZE) as read:
                self.assertEqual(read().shape,(128,192,3))
                with self.assertRaisesRegex(ValueError,'decoded'):
                    read()
