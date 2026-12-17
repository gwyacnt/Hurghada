"""Local prediction tests. All model calls are fakes, all stored turns are temporary."""
from contextlib import closing
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

import chat
import features as f
import predictions


ASK = 'How do I look after a small indoor garden?'
ANSWER = 'Check the soil moisture before watering.'
NEXT = 'How can I tell when the soil is dry?'


class Predictions(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (root/'engine').mkdir()
        (root/'engine/config.json').write_text(json.dumps(dict(
            model='fixture', name='Test', context=8192, extra_body={'chat_template_kwargs': {}, 'tools': ['ignored']})))
        (root/'engine.key').touch()
        self.enterContext(patch.multiple(f, ROOT=root, DATA=root, online=lambda: True))
        self.engine = self.enterContext(patch.object(f, 'engine_request'))
        self.response = self.engine.return_value.__enter__.return_value
        self.complete()

    def complete(self, text=NEXT, language='en', finish='stop', **message):
        content = json.dumps(dict(language=language, suggestion=text))
        self.response.json.return_value = dict(choices=[
            dict(message=dict(content=content, **message), finish_reason=finish)])

    def test_bounded_request_without_tools_or_extra_context(self):
        job = dict(text='previous draft', usage={'input': 400}, tools=['tools'], sources=['unrelated'])
        self.assertEqual(predictions.suggest(ASK, ANSWER, 'en', job), NEXT)
        path, timeout, body = self.engine.call_args.args
        self.assertEqual(path, 'chat/completions')
        self.assertLessEqual(timeout, 15)
        self.assertLessEqual(body['max_tokens'], 96)
        self.assertNotIn('tools', body)
        self.assertFalse(body['stream'])
        self.assertEqual([x['role'] for x in body['messages']], ['system', 'user'])
        self.assertEqual(json.loads(body['messages'][1]['content']), dict(language='en', user=ASK, assistant=ANSWER))
        self.assertEqual(job['usage'], {'input': 400})
        self.assertEqual(job['text'], 'previous draft')

    def test_private_paths_code_urls_and_identifiers(self):
        private = ['"/home/person/My project/notes.md"', 'path=C:\\folder\\name',
                   'https://example.org/secret', 'password=guessme', 'user@example.org']
        private.append(chr(96)+'inline_code'+chr(96))
        prompt = ASK + '\n' + '\n'.join(private)
        self.assertEqual(predictions.suggest(prompt, ANSWER * 100, 'en', {}), NEXT)
        data = self.engine.call_args.args[2]['messages'][1]['content']
        self.assertLess(len(data), 2000)
        for word in ('person', 'project', 'notes.md', 'folder', 'example.org', 'guessme', 'inline_code'):
            self.assertNotIn(word, data)

    def test_excerpt_preserves_comparisons_and_link_text(self):
        self.assertEqual(predictions._excerpt('Compare A/B and [C](https://example.net/page) models.', 200),
                         'Compare A/B and C models.')

    def test_skip_missing_incomplete_and_cancelled(self):
        for state in ('cancel', 'restartWarning', 'truncated', 'error'):
            self.assertFalse(predictions.suggest(ASK, ANSWER, 'en', {state: True}))
        for question, reply in [('', ANSWER), (ASK, ''), ('/tmp/a.png', ANSWER), (ASK, '  ')]:
            self.assertFalse(predictions.suggest(question, reply, '', {}))
        (f.DATA/'engine.key').unlink()
        self.assertFalse(predictions.suggest(ASK, ANSWER, 'en', {}))
        self.engine.assert_not_called()

    def test_validate_result(self):
        for text in ('', None, 'Three sentences. No question.', 'Why?\nWhen?', 'What about /tmp/f.png?',
                     'What about https://example.org?', 'How about someone@site.test?', ASK, ANSWER+'?',
                     'Please explain '+('very ' * 45)+'slowly?'):
            self.complete(text)
            self.assertFalse(predictions.suggest(ASK, ANSWER, 'en', {}), text)
        self.complete(finish='length')
        self.assertFalse(predictions.suggest(ASK, ANSWER, '', {}))
        self.complete(tool_calls=[{'name': 'tool'}])
        self.assertFalse(predictions.suggest(ASK, ANSWER, '', {}))
        self.complete('Hoe kan ik de vochtigheid meten?', 'nl')
        self.assertFalse(predictions.suggest(ASK, ANSWER, 'en', {}))
        self.assertEqual(predictions.suggest(ASK, ANSWER, 'nl', {}), 'Hoe kan ik de vochtigheid meten?')

    def _chat(self):
        self.enterContext(patch.multiple(chat, DB=f.DATA/'test.sqlite', jobs={}, lock=threading.Lock()))
        self.enterContext(patch.object(chat, 'prepare_web', return_value=None))
        self.enterContext(patch.object(f, 'stream', return_value=(ANSWER, [])))
        self.enterContext(patch.object(chat.chat_titles, 'suggest', return_value='Gardening'))
        chat.init()
        self.db = self.enterContext(closing(chat.connect()))

    def send(self):
        ticket = chat.begin(self.db, dict(text=ASK, web='off', agents='off', tools=False))
        with chat.lock:
            pass
        job = chat.jobs[ticket['job']]
        self.assertNotIn('error', job)
        self.assertTrue(job['done'])
        messages = chat.detail(self.db, dict(id=ticket['chat']))['messages']
        self.assertEqual([x['content'] for x in messages], [ASK, ANSWER])
        self.assertEqual(messages[-1]['trace'], job['trace'])
        return messages[-1]['trace']

    def test_lifecycle_and_setting(self):
        self._chat()
        self.assertTrue(chat.preferences(self.db)['predictions'])
        self.assertEqual(self.send()['suggestion'], NEXT)
        with self.db:
            self.db.execute("INSERT INTO preferences VALUES('predictions','false')")
        self.assertNotIn('suggestion', self.send())
        self.engine.assert_called_once()

    def test_response_is_durable_before_optional_request(self):
        self._chat()
        committed = []
        def unavailable(*args):
            with closing(chat.connect()) as reader:
                committed.append(reader.execute("SELECT content FROM messages WHERE role='assistant'").fetchone()[0])
            raise TimeoutError()
        self.engine.side_effect = unavailable
        self.assertNotIn('suggestion', self.send())
        self.assertEqual(committed, [ANSWER])

    def test_malformed_and_cancelled_predictions_leave_reply_unchanged(self):
        self._chat()
        self.response.json.return_value = {}
        self.assertNotIn('suggestion', self.send())
        self.complete()
        def cancel():
            for job in chat.jobs.values():
                if not job['done']:
                    job['cancel'] = True
            return self.response.json.return_value
        self.response.json.side_effect = cancel
        self.assertNotIn('suggestion', self.send())
        self.assertEqual(self.engine.call_count, 2)


if __name__ == '__main__':
    unittest.main()
