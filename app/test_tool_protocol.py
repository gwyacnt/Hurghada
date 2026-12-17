"""Private SSE fixtures. No tools, desktop service, network or real transcripts."""
from contextlib import nullcontext
import json
import unittest
from unittest.mock import patch

import features as f


class RecordingJob(dict):
    """Check every value that could have been seen by a live poll."""
    def __init__(self):
        super().__init__(text='')
        self.displayed = []

    def __setitem__(self, key, value):
        if key == 'text':
            self.displayed.append(value)
        super().__setitem__(key, value)


class Stream:
    status_code = 200

    def __init__(self, chunks):
        self.chunks = chunks

    def iter_lines(self, **kw):
        for chunk in self.chunks:
            delta = {'content': chunk} if isinstance(chunk, str) else chunk
            yield b'data: ' + json.dumps({'choices': [{'delta': delta}]}).encode()
        yield b'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}'
        yield b'data: [DONE]'


class ModelProtocolTests(unittest.TestCase):
    def run_stream(self, chunks):
        self.job = RecordingJob()
        response = nullcontext(Stream(chunks))
        with patch.object(f, 'engine_request', return_value=response):
            return f.stream({'stream': True}, self.job)

    def rejected(self, chunks, allowed=''):
        with self.assertRaises(f.ToolProtocolError) as err:
            self.run_stream(chunks)
        self.assertNotIn('private_fixture', str(err.exception))
        self.assertEqual(self.job['text'], '')
        self.assertTrue(all(allowed.startswith(state) for state in self.job.displayed), self.job.displayed)

    def test_fragmented_template_markup_never_reaches_a_poll(self):
        for text in ('<|tool_call>call:desktop_python{code:<|"|>private_fixture<|"|>}<tool_call|>',
                     '<tool_call>{"name":"private_fixture"}</tool_call>',
                     '<|tool_call|>private_fixture', '<tool_call name="private_fixture"/>',
                     '<tool_calls>[{"private_fixture":1}]</tool_calls>',
                     '<FUNCTION=private_fixture><parameter=command>example</parameter></function>',
                     'call:unregistered_tool{input:private_fixture}'):
            with self.subTest(template=text[:12]):
                self.rejected(list(text))
                for i in range(len(text)+1):
                    self.rejected(['One moment. ' + text[:i], text[i:]], 'One moment. ')

    def test_mixed_responses_cannot_return_structured_calls(self):
        real = {'tool_calls': [{'index': 0, 'id': 'safe', 'function': {'name':'clock','arguments':'{}'}}]}
        for chunks in ((real, '<tool_call>private_fixture'), ('<|tool', real, '_call>private_fixture'),
                       ({'content': 'private <tool_call>', **real},)):
            self.rejected(chunks)

    def test_incomplete_tokens_or_invalid_content_cannot_be_displayed(self):
        for fragment in ('<|tool_c', '</tool_cal', '<tool_', '<|python_t', '<function_cal'):
            self.rejected(['Start ', *fragment], 'Start ')
            with self.assertRaises(f.ToolProtocolError):
                f.validate_model_text('Start ' + fragment)
        self.rejected(['Start ', {'content': {'name':'private_fixture'}}], 'Start ')

    def test_real_calls_stay_separate_from_text(self):
        text, calls = self.run_stream([
            {'reasoning_content':'hidden private_fixture'},
            'Checking the file.',
            {'tool_calls':[{'index':0,'id':'id0','function':{'name':'find_', 'arguments':'{"query":'}}]},
            {'tool_calls':[{'index':0,'function':{'name':'files','arguments':'"private_fixture"}'}},
                           {'index':1,'id':'id1','function':{'name':'clock','arguments':'{}'}}]}])
        self.assertEqual(text, 'Checking the file.')
        self.assertEqual(self.job['text'], text)
        self.assertEqual([x['function']['name'] for x in calls], ['find_files','clock'])
        self.assertEqual(json.loads(calls[0]['function']['arguments']), {'query':'private_fixture'})
        self.assertNotIn('private_fixture', repr(self.job.displayed))

    def test_ordinary_code_still_streams(self):
        for text in ('Use <b>emphasis</b> and 2 < 5', 'if step < total:\n    tool_call(args)',
                     'std::vector<tool_callback> items;', 'The final comparison uses <',
                     'Tool user guide about function_call and tool_calls.',
                     '```python\nimport math\nprint(math.pi)\n```', 'A phone call', 'call: later'):
            with self.subTest(text=text):
                self.assertEqual(f.validate_model_text(text), text)
                self.assertEqual(self.run_stream(list(text)), (text, []))
                self.assertEqual(self.job['text'], text)
                self.assertGreater(len(self.job.displayed), 1)

    def test_non_streamed_model_text_is_guarded(self):
        for text in ('<tool_call>private_fixture', 'First line\n<|tool_call>call:anything{}',
                     '<|python_tag|>private_fixture', 'abc</tool_call>', '<tool_call|>', None):
            with self.assertRaises(f.ToolProtocolError):
                f.validate_model_text(text)


if __name__ == '__main__':
    unittest.main()
