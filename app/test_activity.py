"""Public progress only. No chat database, service, inference or external request."""
import json
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import activity


class ActivityTests(unittest.TestCase):
    def setUp(self):
        self.clock = Mock(return_value=100.0)
        self.enterContext(patch.object(activity, 'time', SimpleNamespace(monotonic=self.clock)))

    def test_full_video_progress_is_bounded_and_does_not_log_file_names(self):
        for frame in range(1,121):
            value=f'Editing frame {frame} of 120'
            self.assertEqual(activity._stage(value),(value,'Track and composite all frames'))
        for value in ('Editing frame 121 of 120','Editing frame 1 of 120 /private','Editing frame 0 of 120'):
            self.assertEqual(activity._stage(value),('Working',None))

    def test_dictionary_update_direct_assignment_and_save(self):
        job = activity.Job({'stage': 'Preparing', 'text': '', 'tools': []}, id='test')
        self.assertIsInstance(job, dict)
        original = job['activity']
        self.clock.return_value = 100.25
        job.update(stage='Reading context')
        self.clock.return_value = 102
        job['stage'] = 'Thinking'
        self.clock.return_value = 103.376
        job.update([('text', 'visible answer'), ('stage', 'Writing')])
        self.clock.return_value = 104
        job |= {'done': False, 'stage': 'Saving reply'}
        saved = activity.snapshot(job)
        self.assertEqual(saved, [
            {'label': 'Preparing', 'at': 0.0},
            {'label': 'Reading context', 'at': .25},
            {'label': 'Thinking', 'at': 2.0},
            {'label': 'Writing', 'at': 3.38},
            {'label': 'Saving reply', 'at': 4.0},
        ])
        self.assertEqual(original, saved[:1])
        self.assertEqual(job['id'], 'test')
        self.assertEqual(job['text'], 'visible answer')
        self.assertEqual(job['tools'], [])
        job.update(stage='Saved', done=True)
        self.assertEqual(job['activity'][-1]['label'], 'Saved')
        self.assertEqual(len(saved), 5)
        saved[0]['label'] = 'modified'
        self.assertEqual(job['activity'][0]['label'], 'Preparing')
        self.assertEqual(json.loads(json.dumps(job))['activity'], activity.snapshot(job))

    def test_streaming_has_no_per_token_events_or_clock_calls(self):
        job = activity.Job(stage='Thinking')
        prior = job['activity']
        self.clock.reset_mock()
        for i in range(5000):
            job['stage'] = 'Thinking'
            job['text'] = str(i)
        self.assertIs(prior, job['activity'])
        self.clock.assert_not_called()
        for _ in range(1000):
            job['stage'] = 'Writing'
        self.clock.assert_called_once_with()
        self.assertEqual([r['label'] for r in job['activity']], ['Thinking', 'Writing'])

    def test_no_fake_thinking_or_tool_success(self):
        job = activity.Job(stage='Waiting for the local model', thinkingLimit=4000)
        job.update(usage={'reasoning': 900}, text='sample', stage='Using desktop command')
        job.update(stage='Writing')
        self.assertEqual([row['label'] for row in activity.snapshot(job)], [
            'Waiting for the local model', 'Requesting a desktop command', 'Writing'])
        self.assertNotIn('Thinking', str(job['activity']))

    def test_no_sensitive_payloads_or_unrecognized_stages(self):
        secret = 'private-example-key'
        job = activity.Job(stage='Preparing', activity=[{'label': secret, 'at': 0}])
        job.update(systemInfo=secret, promptReview={'token': secret}, tools=[secret],
                   sources=[{'text': secret}], topic=secret, text=secret,
                   web={'query': secret}, reasoning_content=secret, _proof=secret)
        job['stage'] = 'Searching the web · ' + secret
        self.assertEqual(job['stage'], 'Searching the web')
        for bad in ('Using desktop command ' + secret, 'Thinking ' + secret, 'Using ' + secret,
                    'Research pass 1 · ' + secret, 'Rendering · step 1 of 5\n' + secret,
                    secret * 1000, None, {secret: 1}, [secret]):
            job.update(stage=bad)
            self.assertEqual(job['stage'], 'Working')
        job['activity'] = [{'label': secret, 'at': 0}]
        job.update(activity=[{'label': secret, 'at': 0}])
        timeline = activity.snapshot(job)
        self.assertEqual([r['label'] for r in timeline], ['Preparing', 'Searching the web'])
        self.assertEqual(job['activity'], timeline)
        self.assertNotIn(secret, json.dumps(timeline))

    def test_research_agent_and_attachment_transitions(self):
        job = activity.Job()
        for name in ('Checking the local media file', 'Transcribing speech locally',
                     'Research pass 2 · looking for independent evidence', 'Searching public sources',
                     'Reading public pages', 'Research pass 2 · checking coverage and counterexamples',
                     'Planning independent checks', 'Analyzing the first assignment',
                     'Checking the second assignment', 'Combining independent checks',
                     'Checking claims against sources', 'Verifying the conclusion against the evidence'):
            job.update(stage=name)
        labels = [r['label'] for r in activity.snapshot(job)]
        self.assertEqual(len(labels), 12)
        self.assertEqual(labels[2:6], ['Research pass 2', 'Searching the web', 'Reading public pages',
                                       'Checking coverage and counterexamples'])
        self.assertIn('Analyst', labels[7])
        self.assertIn('Reviewer', labels[8])

    def test_media_review_and_progress_are_concise(self):
        job = activity.Job(stage='Enhancing prompt locally')
        job.update(stage='Review your prompt', promptReview={'proposed': 'private'})
        job.update(stage='Prompt approved')
        job.update(stage='Animating 10 s with a private model name…')
        for i in range(1, 21):
            job['stage'] = f'Rendering · step {i} of 20'
        self.assertEqual(job['stage'], 'Rendering · step 20 of 20')
        job['stage'] = 'Finishing the render…'
        job['stage'] = 'Encoding picture and sound…'
        job['stage'] = 'Restoring your chat model…'
        self.assertEqual([r['label'] for r in job['activity']], [
            'Enhancing prompt locally', 'Waiting for prompt approval', 'Prompt approved',
            'Animating an image', 'Rendering', 'Finishing the render', 'Encoding video and sound',
            'Restoring the chat model'])
        self.assertNotIn('private', str(activity.snapshot(job)))

    def test_long_timeline_preserves_start_and_recent_events(self):
        job = activity.Job(stage='Preparing')
        for i in range(400):
            self.clock.return_value = 101 + i
            job['stage'] = 'Thinking' if i % 2 else 'Writing'
        job.update(stage='Saved')
        events = activity.snapshot(job)
        self.assertLessEqual(len(job['activity']), 64)
        self.assertEqual(events[0], {'label': 'Preparing', 'at': 0})
        self.assertEqual(events[-1], {'label': 'Saved', 'at': 400})
        self.assertEqual(events, sorted(events, key=lambda x: x['at']))
        self.assertTrue(all(set(r) == {'label', 'at'} for r in events))

    def test_plain_mocks_and_untrusted_rows(self):
        for job in ({}, {'stage': 'Thinking'}, {'activity': 'data'}, None):
            self.assertEqual(activity.snapshot(job), [])
        rows = [None, [], {'label': ['Preparing']}, {'label': 'untrusted', 'at': 0},
                {'label': 'Preparing', 'at': 0, 'query': 'private'},
                {'label': 'Writing', 'at': 8.5}, {'label': 'Thinking', 'at': 7}]
        for t in (None, float('nan'), float('inf'), -1, 2**64, '99', True, {}):
            rows.append({'label': 'Saved', 'at': t})
        self.assertEqual(activity.snapshot({'activity': rows}),
                         [{'label': 'Preparing', 'at': 0}, {'label': 'Writing', 'at': 8.5}])


if __name__ == '__main__':
    unittest.main()
