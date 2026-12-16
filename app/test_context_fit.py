"""Offline context accounting and preservation tests. No engine or database required."""
from copy import deepcopy
import json
import unittest
from unittest.mock import patch

import context_fit as cf


MODEL = 'qwen4-35b-a3b-synthetic'


def msg(role, content, **fields):
    return dict(role=role, content=content, **fields)


def request(n=3):
    messages = [msg('system', 'Keep the original source numbers.')]
    for index in range(n):
        messages.extend([msg('user', f'Q{index} ' + 'x' * 1100), msg('assistant', f'A{index} ' + 'y' * 1100)])
    messages.append(msg('user', 'Compare both sources [1], [2].\n[1] First\n[2] Second'))
    return {'model': MODEL, 'max_tokens': 2048, 'reasoning_effort': 'high', 'reasoning_budget_tokens': 1500,
            'messages': messages}


def add_tool(body):
    body['tools'] = [{'type': 'function', 'function': {
        'name': 'area', 'description': 'Calculate area', 'parameters': {'type': 'object',
        'properties': {'width': {'type': 'integer'}}}}}]
    calls = [{'type': 'function', 'id': f'call{i}',
              'function': {'name': 'area', 'arguments': json.dumps({'width': i})}} for i in [3, 5]]
    body['messages'].extend([msg('assistant', '', tool_calls=calls),
                             msg('tool', 'first result', tool_call_id='call3'),
                             msg('tool', 'second result ' + 'a' * 2100, tool_call_id='call5')])


class ContextTests(unittest.TestCase):
    def setUp(self):
        self.config = self.enterContext(patch.object(cf.features, 'config', return_value={'model': MODEL, 'context': 4096}))
        self.engine = self.enterContext(patch.object(cf.features, 'engine_request'))
        self.count = self.enterContext(patch.object(cf, '_count'))
        self.job = {}

    def test_short_or_unrelated_requests_are_unchanged(self):
        for model in (MODEL, 'qwen-local', 'qwen4-local', 'qwen4-35b-a3b-other'):
            body = request(0 if model == MODEL else 3)
            body['model'] = model
            original = deepcopy(body)
            self.assertIsNone(cf.fit(body, self.job))
            self.assertEqual(body, original)
        self.count.assert_not_called()
        self.engine.assert_not_called()
        self.assertEqual(self.job, {})

    def test_gemma_counter_fits_long_turns_without_losing_media(self):
        body = request(0)
        self.config.return_value['model'] = body['model'] = 'gemma-4-test'
        body['chat_template_kwargs'] = {'enable_thinking': False}
        body.pop('reasoning_effort')
        body.pop('reasoning_budget_tokens')
        body['messages'][-1]['content'] = [
            {'type':'text', 'text':'Describe the picture.'*150},
            {'type':'image_url', 'image_url':{'url':'data:image/png;base64,test'}}]
        original = deepcopy(body['messages'])
        self.count.return_value = 1200
        cf.fit(body, self.job)
        self.assertEqual(body['messages'], original)
        self.assertNotIn('base64', json.dumps(self.count.call_args.args[0]))
        self.assertEqual(self.count.call_args.args[0]['thinking'], {'type':'disabled'})
        self.assertEqual(body['max_tokens'], 4096 - cf._MARGIN - 1280 - 1200)

    def test_counted_and_already_fits(self):
        body = request()
        original = deepcopy(body)
        self.count.return_value = 1500
        cf.fit(body, self.job)
        self.assertEqual(body, original)
        self.assertEqual(self.job['contextFit']['input'], 1500)
        self.assertFalse(self.job.get('windowed'))
        self.count.assert_called_once()

    def test_minimal_complete_turns_preserve_sources(self):
        body = request()
        original = deepcopy(body['messages'])
        self.count.side_effect = lambda wire, timeout: 300 * len(wire['messages'])
        cf.fit(body, self.job)
        self.assertEqual(body['messages'], original[:1] + original[3:])
        self.assertEqual(body['max_tokens'], 2048)
        self.assertTrue(self.job['windowed'])
        self.assertEqual(self.job['contextFit']['dropped'], 2)
        self.assertLessEqual(self.count.call_count, cf._MAX_CALLS)

    def test_interrupted_response_includes_original_user(self):
        body = request()
        body['messages'].extend([msg('assistant', 'Partly answered ' + 'z' * 1900),
                                 msg('user', 'The previous response was interrupted. Only supply the missing ending.')])
        original = deepcopy(body['messages'])
        self.count.side_effect = lambda wire, timeout: 500 * len(wire['messages'])
        cf.fit(body, self.job)
        self.assertEqual(body['messages'], original[:1] + original[-3:])
        self.assertEqual(body['max_tokens'], 2048)

    def test_tool_pairing_screenshot_and_completion_budget(self):
        body = request(2)
        add_tool(body)
        body['messages'].append(msg('user', [{'type': 'text', 'text': 'Examine the shared image.'},
                                            {'type': 'image_url', 'image_url': {'url': 'data:image/jpeg;base64,ABCD'}}]))
        original = deepcopy(body)
        self.count.side_effect = lambda wire, timeout: 2500 if len(wire['messages']) == 5 else 5100
        cf.fit(body, self.job)
        self.assertEqual(body['messages'], original['messages'][:1] + original['messages'][-5:])
        self.assertEqual(body['tools'], original['tools'])
        wire = self.count.call_args.args[0]
        self.assertNotIn('base64', repr(wire))
        self.assertEqual(wire['tools'][0]['input_schema']['type'], 'object')
        self.assertEqual(wire['messages'][1]['content'][1]['input'], {'width': 5})
        self.assertEqual(wire['messages'][2]['content'][0]['tool_use_id'], 'call3')
        self.assertEqual(wire['messages'][3]['content'][0]['tool_use_id'], 'call5')
        self.assertEqual(body['max_tokens'], 4096 - 2500 - cf._MARGIN - cf._IMAGE)
        self.assertEqual(body['reasoning_budget_tokens'], body['max_tokens'] // 2)
        self.assertEqual(self.job['thinkingLimit'], body['reasoning_budget_tokens'])

    def test_repeated_fits_after_tools(self):
        body = request()
        self.count.return_value = 1200
        cf.fit(body, self.job)
        add_tool(body)
        before = deepcopy(body['messages'])
        self.count.side_effect = lambda wire, timeout: 2000 if len(wire['messages']) == 4 else 4500
        cf.fit(body, self.job)
        self.assertEqual(body['messages'], before[:1] + before[-4:])
        self.assertEqual(self.job['contextFit']['input'], 2000)
        self.assertEqual(body['max_tokens'], 4096 - 2000 - cf._MARGIN)

    def test_enormous_protected_input_is_never_sliced(self):
        body = request(0)
        add_tool(body)
        original = deepcopy(body)
        self.count.return_value = 9100
        cf.fit(body, self.job)
        self.assertEqual(body, original)
        self.assertTrue(self.job['contextFit']['overflow'])

    def test_failures_cancel_and_malformed_tools_are_atomic(self):
        for effects in ([TimeoutError()], [5000, ConnectionError()]):
            body = request()
            original = deepcopy(body)
            self.count.side_effect = effects
            cf.fit(body, self.job)
            self.assertEqual(body, original)
            self.assertEqual(self.job, {})
        self.count.reset_mock()
        cf.fit(request(), {'cancel': True})
        body = request()
        add_tool(body)
        body['messages'][-3]['tool_calls'][0]['function']['arguments'] = '{bad'
        original = deepcopy(body)
        cf.fit(body, self.job)
        self.assertEqual(body, original)
        self.count.assert_not_called()

    def test_bounded_calls_for_large_histories(self):
        body = request(95)
        self.count.side_effect = lambda wire, timeout: 100 * len(wire['messages'])
        cf.fit(body, self.job)
        self.assertLessEqual(self.count.call_count, cf._MAX_CALLS)
        self.assertTrue(self.job['windowed'])
        self.assertEqual(body['messages'][1]['role'], 'user')
        self.assertEqual(len(body['messages']), 20)  # system and 19 fitting messages
        self.assertLessEqual(self.job['contextFit']['input'] + cf._MARGIN + body['max_tokens'], 4096)

    def test_off_template_and_inputs(self):
        body = request()
        body['chat_template_kwargs'] = {'enable_thinking': False}
        self.count.return_value = 1400
        cf.fit(body, self.job)
        wire = self.count.call_args.args[0]
        self.assertEqual(wire['thinking'], {'type': 'disabled'})
        self.assertNotIn('output_config', wire)
        self.assertEqual(wire['system'], body['messages'][0]['content'])
        self.assertEqual(wire['messages'][-1], body['messages'][-1])


class CounterTests(unittest.TestCase):
    @patch.object(cf.features, 'engine_request')
    def test_counter_only_and_response_validation(self, local):
        response = local.return_value.__enter__.return_value
        response.status_code = 200
        response.json.return_value = {'input_tokens': 57}
        payload = {'messages': [msg('user', 'A text sample.')]}
        self.assertEqual(cf._count(payload, 1.1), 57)
        local.assert_called_once_with('messages/count_tokens', 1.1, payload)
        for malformed in (None, '17', True, -3, 0):
            response.json.return_value = {'input_tokens': malformed}
            with self.assertRaises(ValueError):
                cf._count(payload, 1)
        response.status_code = 404
        with self.assertRaises(ValueError):
            cf._count(payload, 1)


if __name__ == '__main__':
    unittest.main()
