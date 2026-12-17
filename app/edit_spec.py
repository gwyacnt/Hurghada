"""Bind a planned edit to its actual references, independently of upload order."""
from dataclasses import dataclass
import re

import media_profiles
import media_render


_ID = re.compile(r'\bimage\s*#?\s*(\d+)\b', re.I)
_ASK = 'Which image should I edit, and what should I take from the other images?'


@dataclass(frozen=True)
class Edit:
    images: tuple
    order: tuple
    brief: str
    directional: bool

    def _map(self, prompt, mapping):
        if not self.directional or len(self.order) == 1:
            return prompt
        def number(match):
            index = int(match[1])
            if not 1 <= index <= len(mapping):
                raise ValueError(_ASK)
            return 'Image ' + str(mapping[index-1])
        return _ID.sub(number, prompt)

    def display(self, prompt):
        return self._map(prompt, self.order)

    def render(self, prompt):
        return self._map(prompt, [self.order.index(n)+1 for n in range(1,len(self.order)+1)])

    @property
    def detail(self):
        if not self.directional:
            return 'New composition'
        return f'Keep the scene from Image {self.order[0]}'

    @property
    def prompt(self):
        if not self.directional or len(self.images) == 1:
            return self.brief
        return ('Edit Image 1 in place. Apply the requested change visibly. Preserve all unrelated '
                'details and the original framing unless explicitly asked to change them. Use other '
                'references only for the specified attributes. Return one seamless image.\n' + self.brief)


def reference_numbers(instruction):
    """Use the same numbering rules for planning and final binding."""
    return {int(m[1]) for m in _ID.finditer(instruction)}


def bind(images, plan, original):
    """IDs in history always refer to user order. Only the renderer and reviewer see new IDs."""
    count = len(images)
    if not 1 <= count <= media_profiles.MAX_IMAGES:
        raise ValueError('Select one to four images for this edit.')
    base = plan.get('base', 1 if count == 1 else -1)
    if type(base) is not int or not 0 <= base <= count:
        raise ValueError(_ASK)
    order = list(range(1, count+1))
    if base:
        order.insert(0, order.pop(base-1))
    instruction = plan.get('still') or original
    media_render.validate_prompt(instruction)
    if count > 1 and base:
        # Never pass "first" or "second" from a free-form instruction after a
        # permutation. Require a numbered brief with all of the bound references.
        numbers = reference_numbers(instruction)
        if numbers != set(order):
            raise ValueError(_ASK)
        instruction = _ID.sub(lambda m: 'Image ' + str(order.index(int(m[1]))+1), instruction)
    return Edit(tuple(images[i-1] for i in order), tuple(order), instruction, bool(base))
