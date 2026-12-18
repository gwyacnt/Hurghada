"""Small public timeline of real stage transitions. Never capture model or tool payloads."""
import re
import threading
import time


_LIMIT = 64
# Exact app-owned stages only. A new stage needs an explicit display decision.
_LABELS = {label: label for label in (
    'Check the image', 'Check the revised image', 'Waiting for desktop approval',
    'Loading reasoning model', 'Checking reply language', 'Checking image roles', 'Refining the edit',
    'Preparing', 'Reading context', 'Checking this computer', 'Waiting for the local model',
    'Plan request', 'Prepare reference images', 'Find and verify a photo', 'Research public sources',
    'Create image', 'Edit image', 'Create video', 'Animate image', 'Write response', 'Check the result',
    'Review the image', 'Check the video preview', 'Review context', 'Check sources and tools', 'Prepare results', 'Prepare render instructions',
    'Retry response without tools', 'Thinking', 'Writing', 'Naming chat', 'Saving reply', 'Suggesting a follow-up', 'Saved',
    'Checking arithmetic', 'Aligning the portraits', 'Matching portrait colors', 'Matching the expression', 'Transferring the face',
    'Finding related project context', 'Planning checks for each requested outcome',
    'Checking whether public sources would help',
    'Reviewing evidence for each requested outcome','Revising the incomplete steps',
    'Planning independent checks', 'Combining independent checks',
    'Checking the result against the request', 'Checking for conflicting sources',
    'Waiting for you to review the public search plan', 'Planning the research', 'Searching the web', 'Reading linked pages',
    'Using local connector', 'Using browser follow', 'Using browser find',
    'Reading public pages', 'Checking additional sources', 'Checking source relevance',
    'Checking constraints, calculations and citations', 'Checking claims against sources',
    'Checking for unrelated claims', 'Verifying the conclusion against the evidence',
    'Rechecking the answer format and source links', 'Cross-checking source details',
    'Checking the local media file', 'Sampling video frames locally', 'Transcribing speech locally',
    'Checking how the request relates to the last video',
    'Open the full video and references', 'Prepare video edit', 'Animate the new person', 'Edit a guide frame',
    'Track and composite all frames', 'Checking frame count, timing and original audio', 'Review edited video',
    'Enhancing prompt locally', 'Prompt approved', 'Preparing video', 'Rendering',
)}
_LABELS.update({
    'Planning web research locally': 'Planning the research',
    'Searching public sources': 'Searching the web',
    'Reading web pages': 'Reading public pages',
    'Checking shorter public search terms': 'Refining the search',
    'Planning another search for gaps in the evidence': 'Planning a follow-up search',
    'Inspecting visual evidence on source pages': 'Checking images on source pages',
    'Inspecting source images locally': 'Checking images on source pages',
    'Resolving gaps in the draft': 'Revising the draft',
    'Comparing evidence and drafting the answer': 'Drafting from the evidence',
    'Drafting an answer before the independent review': 'Drafting for independent review',
    'Analyzing the first assignment': 'Analyst checking the first assignment',
    'Checking the second assignment': 'Reviewer checking the second assignment',
    'Looking for a photo and checking its source': 'Checking a public photo source',
    # The dispatcher records the start of an attempt. Access may later be declined.
    'Using clock': 'Checking the local time',
    'Using python': 'Requesting isolated Python',
    'Using find files': 'Searching local files',
    'Using create document': 'Preparing a document',
    'Using system info': 'Checking this computer',
    'Using desktop view': 'Requesting a screen view',
    'Using desktop python': 'Requesting Python on this computer',
    'Using desktop command': 'Requesting a desktop command',
    'Review your prompt': 'Waiting for prompt approval',
    'Making room on the GPU…': 'Preparing GPU memory',
    'Animating your image…': 'Animating an image',
    'Generating video locally…': 'Creating a video',
    'Creating a 512 × 512 image locally…': 'Creating an image',
    'Creating your image…': 'Creating an image',
    'Editing your image…': 'Editing an image',
    'Blending the selected area…': 'Blending the selected area',
    'Finishing the render…': 'Finishing the render',
    'Encoding MP4 and checking all frames…': 'Encoding and checking the video',
    'Encoding picture and sound…': 'Encoding video and sound',
    'Encoding the silent clip…': 'Encoding the silent video',
    'Restoring your chat model…': 'Restoring the chat model',
    'Restarting the language model…': 'Restoring the chat model',
})
for _number in range(1, 10):
    _prefix = f'Research pass {_number}'
    for _suffix in ('looking for sources', 'looking for independent evidence'):
        _LABELS[_prefix + ' · ' + _suffix] = _prefix
    _LABELS[_prefix + ' · checking coverage and counterexamples'] = 'Checking coverage and counterexamples'

_ALLOWED = frozenset(_LABELS.values())
_STEP = re.compile(r'Rendering · step ([1-9][0-9]{0,3}) of ([1-9][0-9]{0,3})')
_FRAME = re.compile(r'Editing frame ([1-9][0-9]{0,3}) of ([1-9][0-9]{0,3})')
_VIDEO = re.compile(r'(Animating|Creating) [1-9][0-9]? s with .{1,80}…')


def _stage(value):
    """Return a safe current status and a fixed timeline label, or omit unknown events."""
    if type(value) is str:
        # Legacy searches include the entire query in the status string.
        if value.startswith('Searching the web · '):
            return 'Searching the web', 'Searching the web'
        if len(value) <= 128:
            if value in _LABELS:
                return value, _LABELS[value]
            step = _STEP.fullmatch(value)
            if step and int(step[1]) <= int(step[2]):
                # Keep the live step but record only the start of rendering.
                return value, 'Rendering'
            frame = _FRAME.fullmatch(value)
            if frame and int(frame[1]) <= int(frame[2]) <= 1215:
                return value, 'Track and composite all frames'
            video = _VIDEO.fullmatch(value)
            if video:
                label = 'Animating an image' if video[1] == 'Animating' else 'Creating a video'
                return label, label
    return 'Working', None


class Job(dict):
    """A normal chat job with a bounded, copy-on-write activity list for polling clients."""

    def __init__(self, *args, **kwargs):
        self._start = time.monotonic()
        self._guard = threading.Lock()
        super().__init__(activity=[])
        self.update(*args, **kwargs)

    def __setitem__(self, key, value):
        if key != 'stage':
            if key != 'activity':
                dict.__setitem__(self, key, value)
            return
        # Called per token during streaming. No clock reads, locks or allocations
        # for repeated stage signals from the same model pass.
        if type(value) is str and value == self.get('stage'):
            return
        current, label = _stage(value)
        with self._guard:
            dict.__setitem__(self, 'stage', current)
            rows = self['activity']
            if label is None or (rows and rows[-1]['label'] == label):
                return
            at = round(time.monotonic() - self._start, 2)
            if len(rows) >= _LIMIT:
                rows = rows[:1] + rows[-(_LIMIT - 2):]
            dict.__setitem__(self, 'activity', rows + [{'label': label, 'at': at}])

    def update(self, *args, **kwargs):
        # dict.update would bypass __setitem__ for stage.
        for key, value in dict(*args, **kwargs).items():
            self[key] = value

    def __ior__(self, other):
        self.update(other)
        return self


def snapshot(job):
    """Detached, JSON-safe rows for the matching assistant trace. No inferred history."""
    rows = job.get('activity') if isinstance(job, dict) else None
    if not isinstance(rows, list):
        return []
    result = []
    for row in rows[:_LIMIT]:
        if not isinstance(row, dict):
            continue
        label, at = row.get('label'), row.get('at')
        if (type(label) is not str or label not in _ALLOWED or type(at) not in (int, float)
                or not 0 <= at < 2**53):
            continue
        if result and (at < result[-1]['at'] or label == result[-1]['label']):
            continue
        result.append({'label': label, 'at': round(at, 2)})
    return result
