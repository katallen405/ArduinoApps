"""Turn the skills/ folder into: the prompt, the grammar, and a way to run the model's answer.

    python skill_loader.py            print the generated prompt and grammar
    python skill_loader.py --write DIR   write DIR/system_prompt.txt and DIR/skills.gbnf (for the benchmark)
"""
import importlib.util
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import skill_api  # noqa: E402
from skill_api import REGISTRY  # noqa: E402

BUILTIN_HELP = [
    ("stop", "Stop everything."),
    ('cannot_do reason="..."', "Use this for anything that is not a robot command."),
]
# Always in the prompt: the small model needs to see what a refusal looks like.
REFUSALS = [
    ("tell me a joke", 'cannot_do reason="not a robot command"'),
    ("what is the capital of France", 'cannot_do reason="not a robot command"'),
    ("bake a cake", 'cannot_do reason="no skill for that"'),
]
MAX_STEPS = 4


def load_skills(folder):
    REGISTRY.clear()
    for f in sorted(Path(folder).glob("*.py")):
        if f.name.startswith("_"):
            continue
        spec = importlib.util.spec_from_file_location(f"skill_{f.stem}", f)
        mod = importlib.util.module_from_spec(spec)
        try:
            spec.loader.exec_module(mod)
        except Exception as e:
            print(f"[skills] {f.name} NOT loaded: {e!r}", flush=True)
    return REGISTRY


def build_prompt(reg):
    lines = ["You control a small robot. Turn the user's request into robot steps, one per line, using ONLY these skills:", ""]
    for s in reg.values():
        lines.append(f"{s.signature():<38} {s.doc}")
    for sig, doc in BUILTIN_HELP:
        lines.append(f"{sig:<38} {doc}")
    lines += ["", f"Rules: at most {MAX_STEPS} steps. Do only what was asked, nothing extra. "
              "Questions, chat and anything the robot cannot do get cannot_do.", ""]
    for s in reg.values():
        for ex in s.examples:
            request, calls = ex.split("->", 1)
            lines.append(f"Request: {request.strip()}")
            lines += [c.strip() for c in calls.split(";")]
            lines.append("")
    for request, call in REFUSALS:
        lines += [f"Request: {request}", call, ""]
    return "\n".join(lines).rstrip() + "\n"


def _value_rule(p):
    if p.kind == "choice":
        return "(" + " | ".join(f'"{c}"' for c in p.choices) + ")"
    return {"int": "int", "float": "num", "str": "str"}[p.kind]


def build_grammar(reg):
    rules, names = [], []
    for s in reg.values():
        rule = s.name.replace("_", "-")
        names.append(rule)
        parts = [f'"{s.name}"'] + [f'" {p.name}=" {_value_rule(p)}' for p in s.params]
        rules.append(f"{rule} ::= " + " ".join(parts))
    names += ["stop", "cannot"]
    rules += ['stop ::= "stop"', 'cannot ::= "cannot_do reason=" str']
    head = [f'root ::= step ("\\n" step){{0,{MAX_STEPS - 1}}}', "step ::= " + " | ".join(names)]
    tail = ['str ::= "\\"" [^"\\n]{0,40} "\\""', "int ::= [0-9]{1,3}", 'num ::= [0-9]{1,3} ("." [0-9]{1,2})?']
    return "\n".join(head + rules + tail) + "\n"


_ARG = re.compile(r'(\w+)=("(?:[^"\\]|\\.)*"|\S+)')


def parse_step(line, reg):
    """'drive direction=backward cm=20' -> ('drive', {'direction': 'backward', 'cm': 20.0})"""
    line = line.strip()
    name = line.split(None, 1)[0]
    given = dict(_ARG.findall(line))
    if name == "stop":
        return "stop", {}
    if name == "cannot_do":
        r = given.get("reason", '"no skill for that"')
        return "cannot_do", {"reason": r[1:-1] if r.startswith('"') else r}
    s = reg.get(name)
    if s is None:
        raise ValueError(f"unknown skill {name!r}")
    kwargs = {}
    for p in s.params:
        if p.name in given:
            kwargs[p.name] = p.coerce(given[p.name])
        elif p.default is not skill_api.EMPTY:
            kwargs[p.name] = p.default
        else:
            raise ValueError(f"{name}: missing {p.name}")
    return name, kwargs


if __name__ == "__main__":
    reg = load_skills(Path(__file__).resolve().parent.parent / "skills")
    if len(sys.argv) > 2 and sys.argv[1] == "--write":
        out = Path(sys.argv[2])
        (out / "system_prompt.txt").write_text(build_prompt(reg))
        (out / "skills.gbnf").write_text(build_grammar(reg))
        print(f"wrote {out}/system_prompt.txt and skills.gbnf ({len(reg)} skills)")
    else:
        print(build_prompt(reg))
        print("---- grammar ----")
        print(build_grammar(reg))
