"""Conservative checks for explicit binary arithmetic in a prose answer.

Only stand-alone, dimensionally consistent equalities are checked. No expression
is interpreted as code. Unrecognized syntax, conversions and ambiguity abstain.
"""
from collections import Counter
from decimal import Decimal, localcontext
import re


_NUMBER = r'[+-]?[0-9][0-9.,]{0,24}'
_UNIT = r'[A-Za-zµμ]{1,14}[²³]?(?:/[A-Za-zµμ]{1,14}[²³]?)?'
_TERM = rf'([$€£¥]?)\s*({_NUMBER})\s*((?:{_UNIT})?)'
_EQUATION = re.compile(rf'{_TERM}\s*([+*/×÷·x-])\s*{_TERM}\s*=\s*{_TERM}')
_CONTEXT = re.compile(
    r'[≈~≃≅“”«»"`?<>]|\b(?:approximately|approx|roughly|about|around|rounded|'
    r'estimate|estimated|nearly|almost|wrong|incorrect|false|error|mistake|bad|'
    r'counterexample|invalid|assume|suppose|if|not|claim|claims|quote|quoted|'
    r'source|example|given|input|original|prompt|said|wrote|date|year|range|'
    r'question|reported|assert|return|print|code)\b', re.I)
_LABEL = re.compile(r'^[^\W\d_]+(?: [^\W\d_]+)*(?::\s*|\s+)')
_UNSAFE = re.compile(
    r'\d(?:\*\*|__)(?=\d)|\d[eE][+-]|\b0[xX][0-9A-Fa-f]|'
    r'\b\d{4}[-/]\d{1,2}\b|\b0\d[-/]\d{1,2}\b')
_ALIASES = {
    'second': 's', 'seconds': 's', 'sec': 's', 'secs': 's',
    'minute': 'min', 'minutes': 'min', 'hour': 'h', 'hours': 'h', 'hr': 'h',
    'byte': 'B', 'bytes': 'B', 'bit': 'bit', 'bits': 'bit',
    'meter': 'm', 'meters': 'm', 'metre': 'm', 'metres': 'm',
    'gram': 'g', 'grams': 'g', 'kilogram': 'kg', 'kilograms': 'kg',
}
_TRANSLATE = str.maketrans({'−': '-', '＊': '*', '✕': '×'})


def _units(currency, unit):
    """Cancel matching units, preserving case and scale. Never guess a conversion."""
    result = Counter()
    if currency:
        result[currency] = 1
    if unit:
        for i, part in enumerate(unit.split('/')):
            name = part.rstrip('²³')
            power = {'²': 2, '³': 3}.get(part[-1], 1)
            result[_ALIASES.get(name, name)] += (-power if i else power)
    return result


def _decimal(token, point):
    """Parse only strictly grouped values, using one convention per equation."""
    group = ',' if point == '.' else '.'
    whole, sep, frac = token.partition(point)
    if sep and not frac.isdigit():
        raise ValueError
    if group in whole:
        parts = whole.lstrip('+-').split(group)
        if not (1 <= len(parts[0]) <= 3 and not parts[0].startswith('0')
                and all(len(p) == 3 for p in parts[1:])):
            raise ValueError
    return Decimal(whole.replace(group, '') + ('.' + frac if sep else ''))


def _check(match):
    ca, a, ua, op, cb, b, ub, cc, c, uc = match.groups()
    left, right, result = _units(ca, ua), _units(cb, ub), _units(cc, uc)
    if op in '+-':
        if left != right:
            return ''
    elif op in '/÷':
        left.subtract(right)
    else:
        left.update(right)
    if left != result:
        return ''

    parses = set()
    for point in ('.', ','):
        try:
            parses.add(tuple(_decimal(t, point) for t in (a, b, c)))
        except ValueError:
            continue
    if len(parses) != 1:  # e.g. 1,234 can mean a fraction or a grouped integer
        return ''
    x, y, shown = parses.pop()
    if op in '/÷':
        if not y:
            return ''
        expected = x / y
    elif op == '+':
        expected = x + y
    elif op == '-':
        expected = x - y
    else:
        expected = x * y

    # Allow rounding or truncation in the last displayed place. Trailing zeros
    # in an integer can reflect an answer given to fewer significant figures.
    places = shown.as_tuple().exponent
    if shown and places == 0:
        places = shown.normalize().as_tuple().exponent
    resolution = Decimal(1).scaleb(places)
    if abs(expected - shown) < resolution:
        return ''
    value = format(expected.normalize(), 'f')
    if len(value) > 40:
        # A non-terminating quotient needs an explicit approximation marker.
        if op not in '/÷':
            return ''
        value = f'≈{expected:.12g}'
    return f'{match[0]} → {cc}{value} {uc}'.strip()


def conflicts(answer):
    """Return up to three short calculation conflicts for a single repair pass."""
    if not isinstance(answer, str) or '=' not in answer:
        return ''
    issues = []
    fence = ''
    quoted = False
    with localcontext() as ctx:
        ctx.prec = 64
        for line in answer.splitlines():
            text = line.strip()
            if fence:
                if text.startswith(fence) and not text[len(fence):].strip(fence[0]):
                    fence = ''
                continue
            marker = re.match(r'`{3,}|~{3,}', text)
            if marker:
                fence = marker[0]
                continue
            if not text:
                quoted = False
                continue
            if len(text) > 400 or line.startswith(('    ', '\t')):
                continue
            if _CONTEXT.search(text):
                quoted = text.rstrip('*').endswith(':')
                continue
            if quoted or text.count('=') != 1 or _UNSAFE.search(text):
                continue
            text = text.translate(_TRANSLATE).replace('**', '').replace('__', '')
            text = re.sub(r'^(?:[-*•]|\d{1,3}[.)])\s+', '', text)
            # Strip a prose label only. Reject operators, digits or markup in
            # the prefix rather than accidentally checking part of an expression.
            text = _LABEL.sub('', text)
            text = re.sub(r'(?<=\d)[\u00a0\u202f\u2009](?=\d{3}\b)', '', text)
            match = _EQUATION.fullmatch(' '.join(text.split()).removesuffix('.'))
            if match:
                issue = _check(match)
                if issue and issue not in issues:
                    issues.append(issue)
                    if len(issues) == 3:
                        break
    return '\n'.join(issues)
