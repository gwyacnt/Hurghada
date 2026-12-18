"""Private media quality checks with synthetic patterns and no inference server."""
import base64
import io
import json
from pathlib import Path
import tempfile
import subprocess
import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw, ImageOps

import media_review as review


class QualityChecks(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(review.f, 'config', return_value={'vision': True}))
        self.active = self.enterContext(patch.object(review.f, 'service', return_value=True))
        self.online = self.enterContext(patch.object(review.f, 'online', return_value=True))
        self.model = self.enterContext(patch.object(review.online_research, '_local'))
        self.success = dict(status='pass', scene='preserved', change='visible',
                            summary='The small orange circle is now blue.', language='en')
        self.model.return_value = json.dumps(self.success)
        self.base = Image.new('RGB', (480, 320), 'orange')
        ImageDraw.Draw(self.base).rectangle((50, 0, 125, 320), fill='white')
        self.source = Image.new('RGB', (320, 480), 'blue')
        ImageDraw.Draw(self.source).rectangle((0, 120, 320, 240), fill='cyan')
        self.refs = [self.save(self.base, 'canvas'), self.save(self.source, 'detail')]
        edit = self.base.copy()
        ImageDraw.Draw(edit).ellipse((260, 100, 274, 114), fill='blue')
        self.output = self.save(edit)

    def save(self, image, name='result'):
        path = self.home / (name + '.png')
        image.save(path)
        return path

    def inspect(self, path=None, **options):
        request = dict(references=self.refs, language='en', directional=True)
        request.update(options)
        return review.inspect(path or self.output, 'Use the blue of Image 2 for a small circle.',
                              request.pop('video', False), request.pop('job', {}), **request)

    def test_strong_framing_errors_override_false_positive(self):
        result = self.inspect(self.refs[1])
        self.assertEqual(result['status'], 'mismatch')
        self.assertIn('framing', result['correction'])
        self.model.assert_not_called()
        self.assertEqual(self.inspect(self.output, shape='portrait')['status'], 'mismatch')

    def test_resized_or_cropped_secondary_copy_is_not_a_pass(self):
        for ref in (self.source.resize(self.base.size), ImageOps.fit(self.source, self.base.size)):
            with self.subTest():
                shifted = ref.point(lambda channel: max(channel-7, 0))
                result = self.inspect(self.save(shifted))
                self.assertEqual(result['status'], 'mismatch')
                self.assertIn('base scene', result['summary'])
                self.assertNotRegex(result['summary'], r'\d')
                self.assertIn('Image 1', result['correction'])
        self.model.assert_not_called()

    def test_reference_layout_copy_despite_different_exposure(self):
        # Large RGB changes defeat a raw pixel threshold but preserve the pattern.
        changed = self.source.resize(self.base.size).point(lambda channel: 65 + channel * .55)
        self.assertEqual(self.inspect(self.save(changed))['status'], 'mismatch')
        self.model.assert_not_called()

    def test_no_change_vs_local_edit_and_private_review(self):
        self.assertEqual(self.inspect(self.refs[0])['status'], 'mismatch')
        result = self.inspect(language='English')
        self.assertEqual(result, dict(status='pass', summary=self.success['summary'], correction=''))
        self.model.assert_called_once()
        content = self.model.call_args.args[1]
        self.assertNotIn(str(self.home), json.dumps(content))
        payload = json.loads(content[0]['text'])
        self.assertEqual(payload['inputs'], 2)
        self.assertTrue(payload['directional'])
        self.assertEqual(payload['response_language'], 'English')
        data = content[1]['image_url']['url'].split(',')[1]
        with Image.open(io.BytesIO(base64.b64decode(data))) as sheet:
            self.assertFalse(sheet.getexif())
            w, h = sheet.size
            for point, expected in (((w//4, h//4), 0), ((3*w//4, h//4), 2), ((w//4, 3*h//4), 0)):
                self.assertGreater(sheet.getpixel(point)[expected], 220)

    def test_open_composition_does_not_require_a_specific_base(self):
        self.model.return_value = json.dumps(dict(self.success, scene='replaced'))
        self.assertEqual(self.inspect(directional=False)['status'], 'pass')
        self.assertEqual(self.inspect()['status'], 'uncertain')

    def test_report_missing_or_inconclusive_feature(self):
        self.model.return_value = json.dumps(dict(self.success, change='unknown'))
        self.assertEqual(self.inspect()['status'], 'uncertain')
        message = dict(status='mismatch', summary='The circle is still red.', language='en',
                       correction='Match the blue accent in Image 2.')
        self.model.return_value = json.dumps(message)
        result = self.inspect()
        self.assertEqual(result['status'], 'mismatch')
        self.assertEqual(result['correction'], message['correction'])
        self.model.return_value = json.dumps(dict(message, status='uncertain'))
        self.assertFalse(self.inspect()['correction'])

    def test_repair_response_language_without_sharing_images_or_changing_status(self):
        french = dict(self.success, language='fr', summary='Le cercle est bleu.')
        self.model.side_effect = [json.dumps(french), json.dumps(dict(summary='The circle is blue.', language='en'))]
        result = self.inspect(language='en-GB')
        self.assertEqual(result['summary'], 'The circle is blue.')
        self.assertEqual(result['status'], 'pass')
        self.assertNotIn('base64', self.model.call_args.args[1])
        self.model.side_effect = [json.dumps(french), json.dumps(french)]
        self.assertEqual(self.inspect(), dict(status='pass', summary='', correction=''))

    def test_failed_panel_label_cleanup_does_not_block_animation(self):
        accepted = json.dumps(dict(self.success, summary='The circle matches Image 2.'))
        for translation in ('invalid', accepted, TimeoutError()):
            with self.subTest(translation=translation):
                self.model.side_effect = [accepted, translation]
                self.assertEqual(self.inspect(), dict(status='pass', summary='', correction=''))

    def test_false_language_tag_and_internal_panel_labels(self):
        for text in ('Le cercle est bleu.', 'The circle appears in Image 2.'):
            with self.subTest(text=text), patch.object(review.reply_language, 'mismatched',
                                                    side_effect=lambda s, lang: s.startswith('Le ')):
                self.model.side_effect = [json.dumps(dict(self.success, summary=text)),
                                          json.dumps(dict(language='en', summary='The circle is blue.'))]
                self.assertEqual(self.inspect()['summary'], 'The circle is blue.')

    def test_failed_localization_preserves_veto(self):
        self.model.side_effect = ['invalid', TimeoutError()]
        for _ in range(2):
            result = self.inspect(self.refs[1], language='nl')
            self.assertEqual(result['status'], 'mismatch')
            self.assertTrue(result['correction'])

    def test_translate_structural_report_for_other_language(self):
        self.model.return_value = json.dumps(dict(language='nl', summary='De beeldverhouding klopt niet.'))
        result = self.inspect(self.refs[1], language='nl')
        self.assertEqual(result['status'], 'mismatch')
        self.assertEqual(result['summary'], 'De beeldverhouding klopt niet.')
        self.assertNotIn('base64', self.model.call_args.args[1])

    def test_local_palette_shift_despite_stable_global_tone(self):
        base=Image.new('RGB',(280,280),(120,120,120))
        target=Image.new('RGB',(280,280),(125,120,110))
        result=base.copy()
        draw=ImageDraw.Draw(result)
        draw.rectangle((0,0,59,59),fill=(240,100,0))
        draw.rectangle((220,220,279,279),fill=(0,140,240))
        failed=review._palette_check([base,target],result,2)
        self.assertEqual(failed['status'],'mismatch')
        self.assertIn('local',failed['summary'])
        self.assertIsNone(review._palette_check([base,target],result,0))
        self.assertIsNone(review._palette_check([base,result],result,2))
        # One small, intentional marker should not veto the whole composition.
        result=base.copy()
        ImageDraw.Draw(result).ellipse((20,20,28,28),fill='red')
        self.assertIsNone(review._palette_check([base,target],result,2))

    def test_movie_checks_actual_samples_with_poster_fallback(self):
        clip=self.home/'example.mp4'
        subprocess.run(['/usr/bin/ffmpeg','-nostdin','-v','error',
            '-f','lavfi','-i','color=c=red:size=160x80:duration=1:rate=4',
            '-f','lavfi','-i','color=c=blue:size=160x80:duration=1:rate=4',
            '-filter_complex','[0:v][1:v]concat=n=2:v=1:a=0[v]','-map','[v]',
            '-threads','1','-c:v','libx264',str(clip)],check=True,timeout=12)
        job={'stage':'Checking movie'}
        result=self.inspect(self.refs[0],video=True,clip=clip,references=[],job=job)
        self.assertEqual(result['frames'],3)
        self.assertEqual(job['stage'],'Checking movie')
        payload=self.model.call_args.args[1]
        self.assertNotIn(str(clip),json.dumps(payload))
        self.assertIn('3 video stills',payload[0]['text'])
        raw=payload[1]['image_url']['url'].split(',',1)[1]
        with Image.open(io.BytesIO(base64.b64decode(raw))) as sheet:
            self.assertGreater(sheet.getpixel((720,260))[0],220)
            self.assertGreater(sheet.getpixel((240,760))[2],220)
        clip.write_bytes(b'broken')
        result=self.inspect(self.refs[0],video=True,clip=clip,references=[])
        self.assertEqual(result['frames'],1)

    def test_poster_only_fallback_no_duplicate_veto_or_correction(self):
        self.model.return_value = json.dumps(dict(self.success, status='mismatch', correction='Add a circle.'))
        result = self.inspect(self.refs[0], video=True)
        self.assertFalse(result['correction'])
        self.assertIn('single video frame', self.model.call_args.args[1][0]['text'])

    def test_plain_text_only_no_prompts_links_or_followup_questions(self):
        for unsafe in ('Try another version?', 'Try again？', 'رد؟', 'See https://invalid.example',
                       'Visit /private/name', '<|tool_call>', 'call:desktop_python{}', 'data:text',
                       'Read [me](file:///a)', '<lora:adapter:1>', 'Hidden\u202econtrol'):
            with self.subTest(unsafe=unsafe):
                self.assertIsNone(review.parse(json.dumps(dict(self.success, summary=unsafe))))
                rejected = review.parse(json.dumps(dict(self.success, status='mismatch', correction=unsafe)))
                self.assertFalse(rejected['correction'])

    def test_unavailable_review_never_certifies_an_edit(self):
        self.active.return_value = False
        self.assertEqual(self.inspect()['status'], 'uncertain')
        self.assertEqual(self.inspect(self.refs[1])['status'], 'mismatch')
        self.model.assert_not_called()
        self.active.return_value = True
        self.model.side_effect = ['unstructured', TimeoutError()]
        for _ in range(2):
            self.assertEqual(self.inspect()['status'], 'uncertain')

    def test_cancel_before_or_during_assessment(self):
        with self.assertRaises(InterruptedError):
            self.inspect(job={'cancel': True})
        self.model.assert_not_called()
        job = {}
        def cancel(*args, **kwargs):
            job['cancel'] = True
            return json.dumps(self.success)
        self.model.side_effect = cancel
        with self.assertRaises(InterruptedError):
            self.inspect(job=job)
