"""Cheap rule-based cross-checks of the model's plan against the user's own words.

A 0.5B model sometimes picks the wrong direction ("back up" -> forward). Direction words are easy to
check without a model, so if the sentence clearly says one of a skill's choices, that choice wins.
"""
import re

WORDS = {
    "forward": ["forward", "forwards", "ahead", "straight"],
    "backward": ["backward", "backwards", "back", "reverse", "behind"],
    "left": ["left", "counterclockwise", "anticlockwise"],
    "right": ["right", "clockwise"],
}


def _mentions(text, choice):
    return any(re.search(rf"\b{w}\b", text) for w in WORDS.get(choice, [choice]))


def fix(text, steps, reg):
    """steps: [(name, kwargs)] -> (steps, [notes about what was corrected])"""
    t, notes, out = text.lower(), [], []
    # "anticlockwise" contains "clockwise" only as a suffix: \b protects against it, but be explicit.
    for name, kwargs in steps:
        skill = reg.get(name)
        kwargs = dict(kwargs)
        if skill:
            for p in skill.params:
                if p.kind == "choice" and p.name == "direction":
                    hits = [c for c in p.choices if _mentions(t, c)]
                    if len(hits) == 1 and kwargs.get(p.name) != hits[0]:
                        notes.append(f"{name}: {p.name} {kwargs.get(p.name)} -> {hits[0]} (from your words)")
                        kwargs[p.name] = hits[0]
        out.append((name, kwargs))
    return out, notes
