# LLM on Q: English commands to the Arduino UNO Q, all on the board

Goal: publish a sentence to an MQTT topic and the UNO Q does it. Everything runs **on the UNO Q (4 GB)**: broker, LLM, skills. No cloud, no API key, no internet needed.

- Simple: `Type Hi on the LED matrix`
- Medium: `Blink three times, then show a check mark`
- Hard: `Follow the line`

## The core idea

A small local LLM is a **router/planner**. It reads the English and picks from a folder of **skills** that students can add to. The skills are ordinary Python. The LLM never controls motors directly and never writes code that runs on the robot.

```
laptop / phone                 UNO Q
mosquitto_pub ──"follow the line"──▶ ┌──────────────────────────────────────────────┐
  (over Wi-Fi/LAN)                   │ Linux side (MPU)                             │
                                     │  Mosquitto broker (local)                    │
                                     │     │                                        │
                                     │  agent.py                                    │
                                     │   1. fast path: pattern match ("stop", ...)  │
                                     │   2. else llama.cpp + GBNF grammar built     │
                                     │      from skills/ ──▶ "follow_line speed=slow"│
                                     │   3. run skill (background, cancellable)     │
                                     │     │            camera / PID loops          │
                                     └─────┼────────────────────────────────────────┘
                                           │ Bridge.call
                                     ┌─────▼──────────┐
                                     │ STM32 sketch   │  LED matrix, LED, motors,
                                     │ + watchdog     │  motors off if Python goes quiet
                                     └────────────────┘
```

Reuses the pattern in [Midterm/fingers_safe_unoq](../Midterm/fingers_safe_unoq/) (Python on Linux, sketch on STM32, `Bridge.call`) and `mqttlib` from [../MQTT](../MQTT/).

## Why a small model needs a different design than a cloud one

Estimates for four Cortex-A53 cores, CPU only (**to be measured, see [bench/README.md](bench/README.md)**): a 0.5B model at Q4 runs at about 8-15 tokens/s, a 1.5B model about 3-5, and prompt processing is the slow part. So:

1. **Grammar-constrained output.** The grammar is generated from the skills folder, so the model *can only* emit a valid call to an existing skill with arguments of the right type. Bad parse is impossible instead of merely handled.
2. **Short output format**, one line per step, no JSON: `show_text text="Hi"`, `follow_line speed=slow`. Fewer tokens means faster.
3. **Cached system prompt.** The skill list is the same every time, so llama.cpp keeps it in the KV cache and each command only processes your one sentence.
4. **Fast path** for common commands (`stop`, `type X`, `blink N times`) with simple patterns. Instant, and `stop` never depends on the model.
5. **Few-shot examples** from each skill's `EXAMPLES` carry most of the accuracy of a small model.
6. A `cannot_do reason="..."` option is always in the grammar, so the model has a way out for requests no skill covers.

## MQTT contract

Broker is Mosquitto **on the Q**; the laptop connects to the Q's address. Optional password in `mosquitto.conf`. Setup: [broker/README.md](broker/README.md).

| Topic | Direction | Payload |
|---|---|---|
| `q/cmd` | you → Q | plain English |
| `q/status` | Q → you | `{"state": "thinking/running/done/error", "plan": [...], "msg": "..."}` |
| `q/stop` | you → Q | anything. **Bypasses the LLM**, cancels the running skill, motors off |

One command runs at a time; a new command cancels the old one.

## The skills folder (students add to it)

```
skills/
  README.md          how to write a skill (the one page students read)
  _template.py       copy this
  show_text.py       default
  show_symbol.py     default: check, cross, heart, smile...
  blink_led.py       default
  wait.py            default
  follow_line.py     default: camera + simple controller
  drive.py, turn.py  default (if the robot has motors)
```

A skill is **one Python file**: a function with type hints and a docstring, plus a few example sentences.

```python
from skill_api import skill, hw

@skill(examples=['blink the led 3 times -> blink_led times=3',
                 'flash the light twice -> blink_led times=2'])
def blink_led(times: int = 3):
    """Blink the built-in LED."""
    for _ in range(hw.clamp(times, 1, 20)):
        hw.led(True);  hw.sleep(0.3)
        hw.led(False); hw.sleep(0.3)
```

`agent.py` discovers every file at startup and generates three things from it: the prompt (name, docstring, examples), the grammar (from the type hints; `Literal["slow","fast"]` becomes a choice), and the dispatch table.

Guard rails that make student code safe to add:
- Skills reach hardware only through `hw` (clamps values, enforces pin allowlist, motors have a max-run time).
- `hw.sleep()` and loops check a cancel flag, so `stop` and a new command interrupt any skill. A per-skill timeout is enforced by the agent.
- `tools/check_skill.py <file>` loads the skill against fake hardware, runs its examples through the grammar parser, and reports problems **before** it goes on the robot.
- Small models get confused by long menus. Budget: **about 15 skills** in the prompt at once; if more are wanted, a later version can retrieve the 5-8 most relevant skills per command (embedding or keyword match) and build the grammar from only those.

## Folder layout

```
LLM on Q/
  PLAN.md
  bench/               START HERE: feasibility benchmark (see bench/README.md)
  skills/              student-populated skills
  python/
    main.py            MQTT in, fast path, LLM call, run skill, status out
    skill_api.py       @skill decorator, hw wrapper (Bridge, with console fallback)
    skill_loader.py    folder -> prompt + GBNF + dispatch
    requirements.txt
  sketch/
    sketch.ino         LED matrix, LED, motors, watchdog (extends finger-safe sketch)
    sketch.yaml
  tools/
    say.py             laptop CLI: say.py "type hi" ; watches q/status
    check_skill.py
  app.yaml
  README.md            written once v1 works
```

`hw` has a console fallback (as the finger-safe code does), so skills and the agent can be developed on a laptop and only the last step needs the board.

## Milestones

1. **Benchmark** (`bench/`): pick the model size from measured speed, RAM and accuracy.
2. **Tier 1 on the Q:** `Type Hi on the LED matrix` via MQTT through the real model. Sketch + watchdog + `q/stop`.
3. **Skill loader:** generate prompt and grammar from `skills/`; `check_skill.py`; the default skills.
4. **Multi-step commands** and `cannot_do` handling.
5. **`follow_line`:** test standalone with no LLM first, then wrap it as a skill.
6. **Student pass:** hand out the README, collect skills, see how accuracy degrades with more skills.

## Open questions

- What does the Q drive, and what senses the line? The default plan is a USB camera + simple controller; an IR array read by the sketch is the alternative.
- Model choice and whether 1.5B is worth its latency: decided by the benchmark.
- Does the Q have a private Wi-Fi/hotspot for laptops to reach its broker, or does it join a shared network?

## Deploying to the board

Once `app.yaml` exists, open any file in this folder and press Cmd+Shift+B > **Run on UNO Q**
(tasks in `ME193-Robotics/.vscode/tasks.json`, which use `../ArduinoApps/tools/deploy.py`).
The app lands on the board as `/home/arduino/ArduinoApps/LLM-on-Q`.
On the board, llama.cpp comes from Arduino's `llamacpp-runner` Docker image (already installed), so no build is needed; the same image can serve the model in the final app.
The benchmark steps in `bench/` are run by hand on the board (Cmd+Shift+B > **Terminal on UNO Q**).

## Housekeeping

This folder is in `ME193-code`, so it is **private** by default. Nothing is published unless copied to `Public stuff`.
