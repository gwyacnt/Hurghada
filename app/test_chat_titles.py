"""Private first-message labels, with no engine, network or database needed."""
import unittest
from contextlib import closing
from unittest.mock import patch

import chat_titles as titles


QUESTION = ('Can you explain how rainbows form when sunlight passes through tiny droplets of '
            'water in the atmosphere, with a simple example for children?')


@patch('chat_titles.online_research._local')
class TitleTests(unittest.TestCase):
    def test_short_questions_are_summarized_in_their_language(self, local):
        for message, reply in [('My laptop keeps crashing', 'Troubleshooting laptop crashes'),
                               ('How do I install Python 3.12?', 'Python 3.12 installation'),
                               ('How are you?', 'Casual greeting'),
                               ('Hoe maak ik zelf brood?', 'Zelf brood bakken'),
                               ('كيف يتكون قوس قزح؟', 'تكوّن قوس قزح'),
                               ('你好，今天过得怎么样？', '日常问候')]:
            local.return_value = reply
            self.assertEqual(titles.suggest(message, {}), reply)
            self.assertIn(message, local.call_args.args[1])
            self.assertEqual(local.call_args.kwargs['timeout'], 15)
        self.assertEqual(local.call_count, 6)

    def test_redacted_or_empty_messages_skip_inference(self, local):
        for message in ('', '  ', 'api_key: abcdefgh', 'https://example.org'):
            self.assertEqual(titles.suggest(message, {}), 'New chat')
        local.assert_not_called()

    def test_first_message_only(self, local):
        local.return_value = '“How rainbows form for children”'
        job = {'text': 'Earlier model response', 'sources': ['another source'], 'tools': ['a tool']}
        self.assertEqual(titles.suggest(QUESTION, job), 'How rainbows form for children')
        system, text, original, budget = local.call_args.args
        self.assertEqual(text, 'Message: ' + QUESTION + '\nTitle:')
        self.assertNotIn('Earlier model response', system + text)
        self.assertNotIn('another source', system + text)
        self.assertIs(original, job)
        self.assertLessEqual(budget, 64)

    def test_fallback_is_complete_words(self, local):
        local.return_value = ''
        text = 'Could you please explain exactly how to select a suitable laptop from the refurbished marketplace?'
        actual = titles.suggest(text, {})
        self.assertEqual(actual, titles.fallback(text))
        self.assertLessEqual(len(actual), 74)
        self.assertTrue(actual.endswith('…'))
        self.assertTrue(text.lower().split('please ')[1].startswith(actual[:-1].lower() + ' '))
        self.assertNotEqual(actual[-4:], 'the…')
        self.assertEqual(titles.fallback('X' * 250), 'New chat')
        self.assertEqual(titles.fallback('a' * 73 + ' words'), 'a' * 73 + '…')

    def test_cancelled_and_unavailable(self, local):
        fallback = titles.fallback(QUESTION)
        self.assertEqual(titles.suggest(QUESTION, {'cancel': True}), fallback)
        local.assert_not_called()
        for error in (ConnectionError(), InterruptedError(), RuntimeError()):
            local.side_effect = error
            self.assertEqual(titles.suggest(QUESTION, {}), fallback)

    def test_reject_inventions_instructions_and_formatting(self, local):
        fallback = titles.fallback(QUESTION)
        for reply in ('Rainbow colors on Mars', 'How rainbows form for 3 children',
                      'Rainbows form 2026', 'How rainbows form\nMore', 'Title: Rainbows form',
                      '**Rainbows form**', 'How can you help me', 'Rainbows form ' * 9,
                      'https://example.org/rainbows', '', None):
            local.return_value = reply
            self.assertEqual(titles.suggest(QUESTION, {}), fallback, reply)

    def test_real_versions_only(self, local):
        question = ('Can you summarize the practical differences between Python 3.12 and Python 3.13 '
                    'for a scientific data processing project with many dependencies?')
        local.return_value = 'Python 3.12 and Python 3.13 differences'
        self.assertEqual(titles.suggest(question, {}), local.return_value)
        local.return_value = 'Python 3.14 differences'
        self.assertEqual(titles.suggest(question, {}), titles.fallback(question))

    def test_product_and_quantity_survive_long_preamble(self, local):
        q = ('I have been looking at current storage options for the past few weeks and '
             'would like some advice on upgrading portable drives to 8 TB SSD storage.')
        local.return_value = 'Portable SSD storage upgrade to 8TB'
        self.assertEqual(titles.suggest(q, {}), local.return_value)
        self.assertIn('8 TB SSD', titles.fallback(q))
        for bad in ('Portable SSD storage upgrade to 16TB', 'Portable SSD storage upgrade to 8GB',
                    'Portable SSD storage upgrade to 8 TB Samsung'):
            local.return_value = bad
            self.assertEqual(titles.suggest(q, {}), titles.fallback(q))

    def test_unit_whitespace_and_names(self, local):
        q = ('Can you compare several different varieties of 50W bulbs and lamps, including '
             'the differences in their construction, safety and energy use over time?')
        local.return_value = '50 W bulb and lamp comparison'
        self.assertEqual(titles.suggest(q, {}), local.return_value)
        local.return_value = '50 W Philips bulb comparison'
        self.assertEqual(titles.suggest(q, {}), titles.fallback(q))

    def test_credentials_and_identifiers_excluded_from_all_titles(self, local):
        local.return_value = 'How rainbows form'
        for private in ('someone@example.org', 'https://example.org/a?query=SECRET', '10.23.42.2',
                        '2001:db8:0:1:b3:4:5:6', '01:23:45:67:89:ab', 'password=guessme',
                        '12345678-9abc-4def-8123-456789abcdef', '/tmp/example/private.txt',
                        'api_key: something', 'ghp_AbC123456789xyz', '1234567891'):
            q = private + '\n' + QUESTION
            self.assertNotIn(private, titles.fallback(q))
            self.assertNotIn(private, titles.suggest(q, {}))
            self.assertNotIn(private, local.call_args.args[1])
        self.assertEqual(titles.suggest('api_key: abcdefgh', {}), 'New chat')

    def test_large_input_and_comparisons(self, local):
        q = ('Could you please compare the battery life and repair costs of electric bicycles '
             'and electric scooters for a daily commute? ') * 110 + 'ENDMARK'
        local.return_value = 'Electric Bicycle vs. Electric Scooter Commute Comparison'
        self.assertEqual(titles.suggest(q, {}), local.return_value)
        self.assertLessEqual(len(local.call_args.args[1]), 1420)
        self.assertIn('ENDMARK', local.call_args.args[1])


class LocalOnlyTests(unittest.TestCase):
    @patch('online_research.features.config', return_value={'model': 'qwen4-local'})
    @patch('online_research.features.stream', return_value=('How rainbows form', []))
    @patch('online_research.web_search.search', side_effect=AssertionError('unexpected search'))
    def test_no_tools_or_context(self, search, stream, config):
        job = {'text': 'Prior answer', 'stage': 'Saved'}
        self.assertEqual(titles.suggest(QUESTION, job), 'How rainbows form')
        request, private = stream.call_args.args
        self.assertNotIn('tools', request)
        self.assertEqual([msg['role'] for msg in request['messages']], ['system', 'user'])
        self.assertNotIn('Prior answer', repr(request))
        self.assertIsNot(private, job)
        self.assertEqual(job['text'], 'Prior answer')
        search.assert_not_called()


class TitleLifecycle(unittest.TestCase):
    def setUp(self):
        import chat, tempfile, threading
        from pathlib import Path
        self.chat = chat
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.multiple(chat, DB=root/'db.sqlite', lock=threading.Lock(), jobs={}))
        self.enterContext(patch.multiple(chat.f, DATA=root, online=lambda: True,
                                         config=lambda: {'model':'fixture','name':'Test','context':8192}))
        self.enterContext(patch.object(chat, 'prepare_web', return_value=None))
        self.model = self.enterContext(patch.object(chat.f, 'stream', return_value=('Fixture answer', [])))
        self.namer = self.enterContext(patch.object(titles, 'suggest', return_value='Laptop startup troubleshooting'))
        chat.init()
        self.c = self.enterContext(closing(chat.connect()))

    def send(self, **kw):
        request = dict(text='Why will my laptop not start?', web='off', agents='off', tools=False)
        request.update(kw)
        ticket = self.chat.begin(self.c, request)
        with self.chat.lock:
            pass
        job = self.chat.jobs[ticket['job']]
        self.assertNotIn('error', job)
        return ticket

    def title(self, key):
        return self.chat.sidebar(self.c, watch=key)['title']

    def test_new_chat_named_before_answer_only_once(self):
        def answer(body, job):
            with closing(self.chat.connect()) as reader:
                self.assertEqual(self.chat.sidebar(reader, watch=job['chat'])['title'], self.namer.return_value)
            return 'Try the power supply.', []
        self.model.side_effect = answer
        ticket = self.send()
        key = ticket['chat']
        self.assertEqual(self.title(key), self.namer.return_value)
        self.send(id=key, text='What next?')
        self.send(id=key, retry=ticket['user'])
        self.namer.assert_called_once()

    def test_empty_placeholder_only_and_no_workflow_or_import_renames(self):
        for key, title, source in [('p', 'Desktop session', 'local'), ('m', 'Chosen by me', 'local'),
                                   ('i', 'New chat', 'chatgpt')]:
            with self.c:
                self.c.execute('INSERT INTO chats VALUES(?,?,NULL,1,1,?,NULL)', (key,title,source))
            self.send(id=key)
            self.assertEqual(self.title(key), self.namer.return_value if key=='p' else title)
        self.send(_workflow=True)
        self.namer.assert_called_once()

    def test_manual_rename_wins_while_model_is_naming(self):
        def rename(text, job):
            with closing(self.chat.connect()) as db, db:
                db.execute('UPDATE chats SET title=? WHERE id=?', ('Custom name', job['chat']))
            return 'Model choice'
        self.namer.side_effect = rename
        ticket = self.send()
        self.assertEqual(self.title(ticket['chat']), 'Custom name')
        self.assertEqual(self.chat.jobs[ticket['job']]['text'], 'Fixture answer')


if __name__ == '__main__':
    unittest.main()
