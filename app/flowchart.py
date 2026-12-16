"""Small offline renderer for a single ordered sequence of plain-text labels.

Pass a whole chain or one fenced block to render_flowchart. An unsupported input
returns None so the caller can keep its ordinary, escaped text presentation.
"""
from html import escape
import re
import unicodedata


_MAX_INPUT = 1600
_MAX_STEPS = 10
_MAX_LABEL = 96
_MAX_ROWS = 5
_LINE_WIDTH = 156  # Tenths of an em, with room for font fallback.
_FENCE = re.compile(r'```(?:flowchart|flow|plain|plaintext|text)?', re.I)
_BREAK = re.compile(r'->|→')
_DOWN = {'↓', 'v', 'V', '▼', '⇩', '->', '→'}
_GRAPH = re.compile(r'^(?:graph|flowchart)\s+(?:LR|RL|TD|TB|BT)\b', re.I)
_URI = re.compile(r'\b(?:javascript|vbscript|file|data|https?)\s*:', re.I)


def _labels(text):
    if not isinstance(text, str) or not text or len(text) > _MAX_INPUT:
        return None
    if any(ch not in '\n\r\t' and not ch.isprintable() for ch in text):
        return None
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        return None
    if lines[0].startswith('```'):
        if len(lines) < 3 or not _FENCE.fullmatch(lines[0]) or lines[-1] != '```':
            return None
        lines = lines[1:-1]
    # A model may wrap a long chain immediately before or after a connector.
    # Require an arrow at every line boundary to avoid joining unrelated text.
    if all(left.endswith(('->', '→')) or right.startswith(('->', '→'))
           for left, right in zip(lines, lines[1:])):
        labels = _BREAK.split(' '.join(lines))
    else:
        labels = [lines[0]]
        pos = 1
        while pos < len(lines):
            if lines[pos] in {'|', '│'}:
                pos += 1
            if pos + 1 >= len(lines) or lines[pos] not in _DOWN:
                return None
            labels.append(lines[pos+1])
            pos += 2
    if not 2 <= len(labels) <= _MAX_STEPS:
        return None
    clean = []
    for value in labels:
        label = ' '.join(value.split())
        if (not label or len(label) > _MAX_LABEL or label.endswith(('-', '=', '–', '—'))
                or not any(ch.isalnum() for ch in label)
                or _GRAPH.match(label) or _URI.search(label)
                or any(ch in '<>`{}[]|\\▼' or 'ARROW' in unicodedata.name(ch, '') for ch in label)):
            return None
        clean.append(label)
    return clean


def _advance(ch):
    """Estimate text width without loading a font, an external layout engine or CSS."""
    if unicodedata.category(ch) in ('Mn', 'Me'):
        return 0
    if unicodedata.east_asian_width(ch) in ('W', 'F') or ch in 'mwMW@%&#':
        return 11
    if ch in " .,:;!|ilI'":
        return 4
    if ch.isupper() or ord(ch) > 0x7f:
        return 9
    return 7


def _wrap(label):
    rows, line, used = [], '', 0
    for word in label.split(' '):
        width = sum(_advance(ch) for ch in word)
        if line and used + 4 + width > _LINE_WIDTH:
            rows.append(line)
            line, used = '', 0
        if line:
            line += ' '
            used += 4
        for ch in word:
            advance = _advance(ch)
            if line and used + advance > _LINE_WIDTH:
                rows.append(line)
                line, used = '', 0
            line += ch
            used += advance
    if line:
        rows.append(line)
    return rows


def render_flowchart(text: str) -> str | None:
    """Render 2–10 steps, each at most 96 characters and five wrapped rows.

    Inline chains use -> or → and can wrap next to an arrow.
    Vertical chains put ↓, v, ▼, ⇩, -> or → on
    their own lines. An optional | or │ can precede a vertical connector.
    An optional fenced block may be untagged or use flow, flowchart, text,
    plain or plaintext. The output has no links, references, IDs or scripts.
    """
    labels = _labels(text)
    if not labels:
        return None
    rows = [_wrap(label) for label in labels]
    if any(len(group) > _MAX_ROWS for group in rows):
        return None

    gap = 26
    heights = [max(50, 22 + 20*len(group)) for group in rows]
    total = sum(heights) + gap*(len(labels)-1) + 8
    description = ' → '.join(f'{index}. {label}' for index, label in enumerate(labels, 1))
    alt = escape(description, quote=True)
    elements = [
        f'<svg xmlns="http://www.w3.org/2000/svg" class="local-flowchart" role="img" '
        f'aria-label="{alt}" width="100%" viewBox="0 0 336 {total}" '
        f'preserveAspectRatio="xMidYMin meet" font-family="system-ui, sans-serif">',
        f'<title>{len(labels)} steps</title><desc>{alt}</desc>',
    ]
    y = 4
    for step, (group, height) in enumerate(zip(rows, heights), 1):
        cy = y + height//2
        elements += [
            f'<rect x="4" y="{y}" width="328" height="{height}" rx="12" '
            'fill="currentColor" fill-opacity="0.045" stroke="currentColor" stroke-opacity="0.32"/>',
            f'<circle cx="29" cy="{cy}" r="13" fill="#146c63"/>',
            f'<text x="29" y="{cy+4}" text-anchor="middle" fill="#ffffff" '
            f'font-size="12" font-weight="650">{step}</text>',
        ]
        first = cy + 5 - 10*(len(group)-1)
        for offset, line in enumerate(group):
            direction = next((v for ch in line if (v := unicodedata.bidirectional(ch)) in ('L', 'R', 'AL')), 'L')
            direction = 'rtl' if direction in ('R', 'AL') else 'ltr'
            elements.append(
                f'<text x="186" y="{first+20*offset}" direction="{direction}" text-anchor="middle" '
                f'fill="currentColor" font-size="15" font-weight="550">{escape(line, quote=True)}</text>')
        y += height
        if step < len(labels):
            elements.append(
                f'<path d="M168 {y+4}v16m-5 -5 5 5 5 -5" fill="none" stroke="currentColor" '
                'stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>')
            y += gap
    elements.append('</svg>')
    return ''.join(elements)
