"""Fit a chat request to the selected local model without generating a reply."""
import json
import math
import re
import time

import features


# Strata reserves 8 tokens itself. Leave room for template differences between
# Anthropic's text counting route and the OpenAI generation route. CPU vision in
# this profile is capped at 300 per image. No image bytes go to the text counter.
_MARGIN = 128
_IMAGE = 512
_MAX_CALLS = 5
_SECONDS = 2.5
_CONTINUE = re.compile(r'^\s*(?:the previous response was interrupted\b|(?:please )?(?:continue|resume)\b)', re.I)


def _text(content):
    if isinstance(content, str):
        return content, 0
    if content is None:
        return '', 0
    if not isinstance(content, list):
        raise ValueError('Unknown message content')
    parts, images = [], 0
    for part in content:
        if part.get('type') in ('image_url', 'image'):
            images += 1
        elif part.get('type') == 'text':
            parts.append(part['text'])
        else:
            raise ValueError('Unknown message part')
    return '\n'.join(parts), images


def _counter_request(body):
    """Translate without modifying source text, message objects or function calls."""
    converted = []
    payload = {'model': body['model'], 'messages': converted}
    images = 0
    for index, message in enumerate(body['messages']):
        role = message['role']
        text, pictures = _text(message.get('content'))
        images += pictures
        if role == 'system' and index == 0:
            payload['system'] = text
            continue
        if role == 'tool':
            role = 'user'
            text = [{'type': 'tool_result', 'tool_use_id': message['tool_call_id'], 'content': text}]
        elif role == 'assistant' and message.get('tool_calls'):
            blocks = [{'type': 'text', 'text': text}] if text else []
            for call in message['tool_calls']:
                fn = call['function']
                args = fn.get('arguments') or {}
                if isinstance(args, str):
                    args = json.loads(args)
                if not isinstance(args, dict):
                    raise ValueError('Invalid function arguments')
                blocks.append({'type': 'tool_use', 'id': call['id'], 'name': fn['name'], 'input': args})
            text = blocks
        elif role not in ('user', 'assistant'):
            raise ValueError('Unsupported role')
        converted.append({'role': role, 'content': text})
    if body.get('tools'):
        functions = [t['function'] for t in body['tools']]
        payload['tools'] = [{'name': f['name'], 'description': f.get('description', ''),
                             'input_schema': f.get('parameters', {})} for f in functions]
    effort = body.get('reasoning_effort')
    if effort == 'off' or body.get('chat_template_kwargs', {}).get('enable_thinking') is False:
        payload['thinking'] = {'type': 'disabled'}
    elif effort:
        payload['output_config'] = {'effort': effort}
    return payload, images


def _cuts(messages):
    """Only whole text turns before the current user or the first tool exchange can go."""
    users = []
    for i, message in enumerate(messages):
        if message.get('tool_calls') or message['role'] == 'tool':
            break
        if message['role'] == 'user':
            users.append(i)
    if len(users) > 1 and _CONTINUE.match(_text(messages[users[-1]].get('content'))[0]):
        users.pop()  # Keep both the original task and the interrupted assistant response.
    return [0] + [n for n in users if n > 0]


def _count(payload, timeout):
    with features.engine_request('messages/count_tokens', timeout, payload) as response:
        if response.status_code != 200:
            raise ValueError('Local token counter unavailable')
        count = response.json().get('input_tokens')
        if type(count) is not int or count < 1:
            raise ValueError('Invalid token count')
        return count


def _fit(body, job):
    # Other profiles and stub engines need no token-count endpoint.
    model = body.get('model', '')
    requested = body.get('max_tokens')
    if (job.get('cancel') or not model.startswith(('qwen4-35b-a3b', 'gemma-4-')) or
            type(requested) is not int or requested <= 0 or not body.get('messages')):
        return
    config = features.config()
    context = config.get('context')
    if config.get('model') != model or type(context) is not int or context < 1024:
        return
    payload, images = _counter_request(body)
    # The counter sees only the text. Leave extra room for Gemma's variable
    # resolution image tokens. Always preserve the actual image in the request.
    image_budget = 1280 if model.startswith('gemma-4-') else _IMAGE
    margin = _MARGIN + image_budget * images
    wire = payload['messages']
    # UTF-8 bytes overestimate ordinary BPE text. JSON framing and additional
    # per-message slack let short requests avoid any second trip to the engine.
    size = len(json.dumps(payload, ensure_ascii=False).encode())
    if size + 48 * len(wire) + 256 + margin + requested <= context:
        return
    if size > 1_000_000:
        return
    messages = body['messages']
    offset = int(messages[0]['role'] == 'system')
    cuts = _cuts(messages[offset:])
    deadline = time.monotonic() + _SECONDS

    def measure(index):
        remaining = deadline - time.monotonic()
        if remaining <= 0 or job.get('cancel'):
            raise InterruptedError()
        return _count(dict(payload, messages=wire[cuts[index]:]), min(1.5, remaining))

    target = context - margin - requested
    chosen, count = 0, measure(0)
    if count > target and len(cuts) > 1:
        # Count the protected suffix first. It sets an upper bound on usable
        # completion space even if historical turns have very different lengths.
        full = count
        chosen = len(cuts) - 1
        count = measure(chosen)
        lo = 0
        for probe in range(_MAX_CALLS - 2):
            if count > target or chosen - lo <= 1:
                break
            # Interpolate for many similarly sized turns, then bisect if the
            # first estimate encountered a particularly long or short turn.
            if probe == 0:
                mid = min(chosen - 1, max(1, math.ceil(chosen * (full - target) / (full - count))))
            else:
                mid = (lo + chosen) // 2
            candidate = measure(mid)
            if candidate <= target:
                chosen, count = mid, candidate
            else:
                lo = mid
    if job.get('cancel'):
        return
    room = context - margin - count
    stats = {'context': context, 'input': count, 'margin': margin, 'dropped': 0}
    if room < min(128, requested):
        # The protected input alone cannot fit safely. Do not lose data, send
        # a zero (unlimited) budget, or slice a tool result. The engine can
        # still apply its own exact check and report a context error.
        job['contextFit'] = dict(stats, overflow=True)
        return
    dropped = cuts[chosen]
    if dropped:
        body['messages'] = messages[:offset] + messages[offset + dropped:]
        job['windowed'] = True
        stats['dropped'] = dropped
    if room < requested:
        body['max_tokens'] = room
        thinking = body.get('reasoning_budget_tokens')
        if type(thinking) is int and thinking > room // 2:
            job['thinkingLimit'] = body['reasoning_budget_tokens'] = max(1, room // 2)
    job['contextFit'] = dict(stats, completion=body['max_tokens'])


def fit(body, job):
    """Best-effort in-place fit immediately before features.stream, on each tool turn.

    An unavailable counter leaves the original request intact. Only the server
    decides whether an irreducible protected prompt can be processed.
    """
    try:
        _fit(body, job)
    except Exception:
        # Neither an unsupported count route nor malformed optional input should
        # prevent the normal generation path from handling the original request.
        return
