# Skills

A skill is one Python file in this folder. Drop it in, restart the agent, and you can ask for it in plain English.

Status: the loader (`python/skill_loader.py`) is not written yet; this page defines the format it will read. See [../PLAN.md](../PLAN.md).

## Writing one

```python
from skill_api import skill, hw

@skill(examples=[
    'blink the led 3 times -> blink_led times=3',
    'flash the light twice -> blink_led times=2',
])
def blink_led(times: int = 3):
    """Blink the built-in LED."""
    for _ in range(hw.clamp(times, 1, 20)):
        hw.led(True);  hw.sleep(0.3)
        hw.led(False); hw.sleep(0.3)
```

Rules:
1. **One file can hold several related skills** (see `show_text.py`, which has `show_text` and `scroll_text`). Keep them separate skills, not one skill with a mode argument: a small model is more reliable choosing between two names than filling in a mode.
2. **Function name = skill name.** Short, verb first (`blink_led`, `show_text`).
3. **Docstring = what the model reads.** One short sentence, plain words.
4. **Type hints are required.** Allowed: `int`, `float`, `str`, and `Literal["slow", "fast"]` for a fixed set of choices. They become the grammar, so the model cannot pass anything else.
5. **Give 2-3 examples** in the form `english sentence -> skill_name arg=value`. These matter more than anything else for a small model. Use different wordings.
6. **Touch hardware only through `hw`.** It clamps values and enforces limits. Use `hw.sleep()` instead of `time.sleep()` so `stop` can interrupt you.
7. **Keep loops cancellable:** `while not hw.cancelled(): ...`
8. **No `input()`, no `sys.exit()`, no writing files. Web access only through `hw.fetch(url)`**, which allows only the hosts listed in `ALLOWED_HOSTS` in `python/skill_api.py` (add a host there on purpose). Show what you fetch to the user with `hw.say(...)`; never pass web text back into the language model.

## Please keep the list short

The model reads every skill's docstring and examples on every command. A small model does best with about **15 skills or fewer**. If two skills do almost the same thing, merge them.

## Checking before you run on the robot

```
python tools/check_skill.py skills/my_skill.py
```

(coming with the loader.) It runs your skill on fake hardware and checks your examples parse.

## Default skills

`show_text` + `scroll_text`, `show_symbol`, `blink_led`, `wait`, `follow_line`, `drive`, `turn`. Read these first; they are the best examples.
