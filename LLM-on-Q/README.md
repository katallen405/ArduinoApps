# LLM on Q

Send the Arduino UNO Q an English command over MQTT and have it do it, with the language model running **on the board**. Examples: `Type Hi on the LED matrix`, `Blink three times then show a check mark`, `Follow the line`.

This page explains **what we chose and why**, with the measurements behind each choice. The full design and milestones are in [PLAN.md](PLAN.md).

**Status:** working end to end on the board (tested 2026-11-13). The agent runs as the App Lab app `LLM on Q`; you talk to it from a web page or the command line. Drive, turn and follow-line are **simulated** (no motors wired yet); LED matrix text and symbols, the LED and `stop` are real.

## Share it / set it up on another board

You can zip this folder and give it to someone with an Arduino UNO Q. `setup.sh` checks and installs everything on the board.

**What they need:** a 4 GB UNO Q already set up with Arduino App Lab, on Wi-Fi with internet, about 1 GB of free disk space, and a computer on the same network with a web browser.

**You (making the zip), from the folder that contains `LLM on Q`:**
```bash
zip -r LLM-on-Q.zip "LLM on Q" -x "*/__pycache__/*" "*/.DS_Store" "*/bench/results-*"
```

**They:**

1. **Unzip** it and copy the folder to the board. With the board plugged in by USB (needs `adb`), from the unzipped folder's parent:
   ```bash
   adb push "LLM on Q" /home/arduino/ArduinoApps/LLM-on-Q
   ```
   or `scp -r "LLM on Q" arduino@<board-address>:ArduinoApps/LLM-on-Q`.
2. **Open a terminal on the board** (`adb shell`, or `ssh arduino@<board-address>`, or the terminal in App Lab) and run:
   ```bash
   cd ~/ArduinoApps/LLM-on-Q
   bash setup.sh
   ```
   It checks the board (disk space, RAM, internet, Docker), downloads the 470 MB model and two Docker images, starts the broker and the model server, and starts the app. It takes about 5-10 minutes the first time, and it is safe to run again. It stops whichever other App Lab app is running, because the board runs one at a time. At the end it prints **the board's IP address**. (`bash setup.sh --check` only reports what is missing and changes nothing.)
3. **On their computer**, open `web/index.html` in a browser. Type the board's IP address in the **Board** box and press **Connect** (or open `web/index.html?host=<board-address>` once, which remembers it). The dot at the top turns green and says **Robot agent online**.
4. **Send a few commands.** Type them or click the example buttons:

   | Try | What should happen |
   |---|---|
   | `Type Hi on the LED matrix` | "Hi" appears on the matrix (instant) |
   | `Show a heart` | a heart on the matrix |
   | `Blink twice then show a check mark` | the LED blinks twice, then a check mark appears |
   | `Scroll Hello World across the display` | text scrolls across the matrix |
   | `What time is it?` / `What's the temperature in Boston?` / `Read me the news` | the answer appears on the page and scrolls on the matrix |
   | `Back up 20 centimeters` | the page says it did it; **motors are simulated**, nothing moves |
   | `Make me a sandwich` | refused (not a robot command) |

   The red **STOP** button always works. The first command after the app starts can take about 30 s while the language model warms up; the page shows "ready" when it is done.

**Troubleshooting**
- *"Robot agent is offline" under a green broker dot:* the app isn't running. On the board: `arduino-app-cli app logs ~/ArduinoApps/LLM-on-Q`, or run `bash setup.sh` again.
- *The dot never turns green:* wrong IP, or the computer and board aren't on the same network (or the network blocks device-to-device traffic, as some campus Wi-Fi does; use a phone hotspot or the board's own network).
- *Setup says not enough disk space:* run `docker container prune -f; docker image prune -f; sudo apt clean` on the board, then run setup again.
- *The LED stays on, or the matrix does nothing:* see the notes under "How a command flows" below.
- The default weather place is Medford, MA; change `HOME` at the top of `skills/web_info.py`.
- The broker has no password (anyone on the network can send commands). Fine at home; add one on a shared network ([broker/README.md](broker/README.md)).

## Using it

Three things run on the Q: **Mosquitto** and **llm-server** (Docker containers that restart by themselves) and the **LLM on Q** app (App Lab).

| What | How |
|---|---|
| Web interface | Open [web/index.html](web/index.html) in a browser on a computer on the same network as the Q. Type the Q's address in "Board" (or open `web/index.html?host=<address>`). Type a command, press Send; the big red STOP always works. (It has to be a local file: a published https page can't talk to a plain `ws://` broker on your LAN.) |
| Command line | `UNOQ_HOST=<q-address> python tools/say.py "type hi on the led matrix"`, or `python tools/say.py --stop` |
| Any MQTT client | Publish English to `q/cmd`; watch `q/status` (JSON); `q/stop` stops; `q/online` is `1` when the agent is up |
| Deploy changes | Open a file in this folder and press Cmd+Shift+B > **Run on UNO Q** (copies the folder and restarts the app) |
| Add a skill | Drop a file in [skills/](skills/) (see its README), then redeploy |

If the board reboots: the two containers restart by themselves; start the app again with the deploy task. The first command after the app starts warms up the model (about 25 s); the page shows "ready" when it is done.

Set up once (already done on this board):
```bash
# broker: plain MQTT on 1883, WebSockets on 9001 (for the web page). No apt/sudo needed.
docker run -d --name mosquitto --restart unless-stopped --network host -v /home/arduino/mosquitto:/mosquitto/config eclipse-mosquitto:2
# (config file /home/arduino/mosquitto/mosquitto.conf: listener 1883 / listener 9001 + protocol websockets / allow_anonymous true)
# language model server
docker run -d --name llm-server --restart unless-stopped --network host -v /home/arduino/models:/models \
  -e LD_LIBRARY_PATH=/opt/pkg-cpu/lib --entrypoint /opt/pkg-cpu/bin/llama-server \
  ghcr.io/arduino/app-bricks/llamacpp-runner:0.12.1 -m /models/qwen2.5-0.5b-instruct-q4_k_m.gguf \
  -c 2048 -np 1 -t 4 --port 8080 --device none --host 0.0.0.0
```
The broker allows anyone on the network to publish (`allow_anonymous true`). Fine on a private network or the Q's own hotspot; add a password (see [broker/README.md](broker/README.md)) on a shared one.

## How a command flows

1. `q/cmd` arrives. **`stop` words** (stop, halt, freeze, abort...) are caught first and never reach the model.
2. **Fast path:** `type/write/print X [on the matrix]` is matched by a pattern: instant, no model.
3. Otherwise the **0.5B model** is asked (about 1.3-2.5 s) and its answer is forced into the grammar generated from `skills/`.
4. **Sanity check** ([python/sanity.py](python/sanity.py)): if your words clearly say a direction (back/reverse/left/...), they override the model's choice. This was added after `back up 20 centimeters` came back as *forward*.
5. The steps run one by one; a new command or `stop` interrupts the running skill.

Test run on the board: `Type Hi on the LED matrix` (fast path, 0 ms), `show a heart` (1.3 s), `blink three times then show a check mark` (2.4 s), `back up 20 centimeters` (corrected to backward), `make me a sandwich` (refused), and a STOP in the middle of `follow the line` (interrupted). What I could not check is the physical LED matrix and LED, since I can't see the board: the Bridge calls ran without errors, but please confirm by eye. If the LED is lit when it should be off, flip `LED_ACTIVE_LOW` in [sketch/sketch.ino](sketch/sketch.ino).

## The choices, in one table

| Choice | Decision | Why (details below) |
|---|---|---|
| Where the LLM runs | On the Q, CPU only | Safety, no internet/API key, and to see what's possible |
| LLM software | llama.cpp from Arduino's `llamacpp-runner` Docker image, already on the board | No 15-40 min build, saves about 1 GB of a nearly full disk |
| Model | **Qwen2.5-0.5B-Instruct, Q4_K_M** (469 MB) | 3x faster than the 1.5B and almost as accurate |
| Output format | One line per step, e.g. `show_text text="Hi"`, **forced by a grammar** | Small models can't be trusted with free-form output; fewer tokens is faster |
| Prompt | Short, fixed, cached | Prompt speed is the slowest part of the board |
| Commands the model does not see | `stop` (and other safety words) handled by plain pattern matching | A 0.5B model sometimes gets simple things wrong; `stop` must never depend on it |
| Broker | Mosquitto on the Q, in Docker (no sudo on the board for apt) | Everything stays local; see [broker/README.md](broker/README.md) |
| Extensibility | A `skills/` folder students add Python files to | See [skills/README.md](skills/README.md) |

## The board

Measured on the board:

- 4 Cortex-A53 cores, CPU only. Nothing here uses the GPU.
- 3.6 GB RAM (about 2.8 GB available when idle) plus 1.8 GB swap.
- **Disk is the real constraint:** the root partition is 9.8 GB, and was 90% full. Docker images were most of it. We freed space by pruning stopped containers, build cache and unused images, and removed the Edge Impulse image (`ei-models-runner`, 969 MB). It now has about 3 GB free.

## Choice 1: run it on the board, with Arduino's llama.cpp image

The board already had `ghcr.io/arduino/app-bricks/llamacpp-runner:0.12.1`, which contains `llama-server` and `llama-bench` in `/opt/pkg-cpu/bin` (llama.cpp build 9868, aarch64, CPU). We run those inside Docker and give them our models folder. No build is needed. Arduino's own entry script starts it with `--device none` (CPU only), and so do we.

Trade-off: it is a generic aarch64 build. A native build (`-DGGML_NATIVE=ON`) might be a bit faster on these cores, but it costs about 1 GB and 15-40 minutes. We haven't tried it. It is worth trying only if the 0.5B turns out to be too slow.

## Choice 2: what the speed numbers say

`llama-bench`, 4 threads, 400-token prompt, 64 generated tokens:

| Model | Size | Prompt speed | Generation speed |
|---|---|---|---|
| Qwen2.5-0.5B Q4_K_M | 463 MiB | 16.3 tokens/s | 10.3 tokens/s |
| Qwen2.5-1.5B Q4_K_M | 1.04 GiB | 5.2 tokens/s | 3.2 tokens/s |

**Prompt processing is slow**, only about 1.6x faster than generation (usually it is 5-10x faster). So a long prompt is expensive: a 400-token prompt is about 25 s on the 0.5B and about 77 s on the 1.5B. This is what drives the next two choices.

## Choice 3: how we keep it fast

1. **Cache the system prompt.** The list of skills and examples is the same for every command, so the server keeps it in memory. After the first command, the server only processes your one sentence: **about 10 new tokens per command** in the benchmark.
2. **Keep the prompt short.** The current stand-in prompt is about 400 tokens. Every skill added makes the cold start slower and gives a small model more to confuse. Budget: **about 15 skills**.
3. **Short output.** One line per step, not JSON. Each token costs 0.1 s on the 0.5B and 0.3 s on the 1.5B.
4. **Cap the output** (the benchmark uses 80 tokens). The 1.5B once looped, blinking forever between two symbols, and took 26.7 s before the cap stopped it. The real agent should also cap the **number of steps** (for example 5) in the grammar.
5. **Cold start:** the first command after the server starts takes **18.8 s (0.5B) or 57.8 s (1.5B)**. The agent should send a warm-up request when it starts, and later we can save the cache to disk so a reboot doesn't repeat it.

## Choice 4: grammar-constrained output

The server is given a grammar ([bench/skills.gbnf](bench/skills.gbnf)) that only allows lines like `blink_led times=3`, with known skill names and the right argument types. The model **cannot** invent a skill, misspell one or return prose. The real agent will generate this grammar from the `skills/` folder.

Limits of a grammar: it makes the *form* valid, not the *meaning* right. In the benchmark the model still chose wrong but valid actions (see below). So skills must also be safe on their own: clamped values and a `stop` that always works.

## Choice 5: model size, from the accuracy benchmark

27 test sentences ([bench/cases.json](bench/cases.json)): simple commands, argument variations, two-step commands, and things the robot can't do. Both models ran with the grammar. Results are in `bench/results-*.json`.

| | 0.5B | 1.5B |
|---|---|---|
| Exact match | **20 / 27** | **22 / 27** |
| Right skills (arguments may differ) | 23 / 27 | 25 / 27 |
| Cold first command | 18.8 s | 57.8 s |
| Warm command, median | **1.3 s** | 3.9 s |
| Warm command, slowest | 3.4 s | 26.7 s (a runaway loop) |
| New prompt tokens per warm command | 10 | 10 |
| Server memory (resident) | about 140 MB | about 180 MB |

Memory is not an issue for either. The model file is memory-mapped, so it shows up as 0.5-1.1 GB of file cache, and about 2.8 GB stays available.

**What each model got wrong**

- **0.5B**
  - Fails all three "robot can't do this" requests, which are the most important failures. It echoed its own few-shot examples (`make me a sandwich` produced a five-step drive-and-turn sequence) or showed text instead.
  - `back up 20 centimeters` became `wait seconds=20`.
  - Left/right sign errors on turns.
- **1.5B**
  - Handles refusals well: all three correct.
  - Failed `stop` (answered `cannot_do`).
  - Gave `show a cross` as a check mark.
  - Had a left/right sign error on turns.
  - Had the 26.7 s runaway loop on `draw a smiley face`.

**Decision: use the 0.5B.** It is 3x faster (1.3 s vs 3.9 s) and only 2 sentences worse. Most of the failures look fixable without a bigger model:

| Failure | Fix |
|---|---|
| `stop` must always work | Handle `stop` and similar words with a pattern match **before** the LLM |
| Left/right sign errors | Don't make the model do signs: use `turn direction=left\|right degrees=N` and compute the sign in code |
| Refusals fail on 0.5B | More `cannot_do` examples, and fewer multi-step examples to copy from. Consider a rule that treats very long answers to short commands as a refusal |
| Runaway outputs | Limit steps in the grammar and cap `max_tokens` |
| "back up" becomes wait | Add an example or a `reverse` wording to the `drive` skill |

If the improved prompt still isn't accurate enough, the 1.5B is the fallback, and it is workable (about 4 s per command), but not as responsive.

**Caveat:** this is one run at temperature 0 on 27 sentences written by us, using a stand-in prompt. Treat the percentages as a rough guide. Students will phrase things differently, so we should add their real sentences to `cases.json` and rerun.

## Round 2: improved prompt, rerun on the 0.5B

Changes: `turn`/`drive` take a direction word instead of a signed number; more refusal examples; a 4-step cap in the grammar; examples that are not copies of the test sentences; 10 more test sentences (37 total, harder than before).

| | 0.5B, round 1 (27 sentences) | 0.5B, round 2 (37 sentences) |
|---|---|---|
| Exact | 20/27 | **25/37** |
| Right skills | 23/27 | 29/37 |
| Warm command, median / slowest | 1.3 s / 3.4 s | 1.6 s / 3.9 s |
| Cold first command | 18.8 s | 24.2 s |

Refusals improved (5 of 6 correct, up from 0 of 3). `stop`, `halt right now` and `please stop moving` all failed, which is why they are handled by pattern matching, not the model; excluding them it is 25/34. The model is still noisy on simple things (`wait for 4 seconds` became a blink; `drive forward 50 cm` became a symbol sequence), so the model's plan should be treated as a suggestion that the rules above can correct. Results: `bench/results-qwen-0.5b-v2.json`. The generated prompt and grammar in the app are close to, but not exactly, the ones benchmarked; rerun with `python python/skill_loader.py --write bench` to benchmark exactly what the app uses.

## How to rerun it

[bench/README.md](bench/README.md) has the steps (Docker image, model downloads, speed test, accuracy test). To drive the board from your Mac, use the deploy tool described in `../ArduinoApps/tools/README.md`, for example `python3 ../ArduinoApps/tools/deploy.py --cmd "..."`, or Cmd+Shift+B > Terminal on UNO Q in VS Code.

Stop any App Lab app before benchmarking, because the board has little spare memory and the server uses port 8080.

## Next steps

1. Wire up motors; make `drive` and `turn` real (with a watchdog in the sketch that stops them if Python goes quiet).
2. `follow_line` as a standalone controller first, then as a skill. Still open: does the robot sense the line with a camera or an IR array?
3. Rerun the benchmark with the app's exact generated prompt; add students' real sentences to `cases.json`.
4. Skill checker (`tools/check_skill.py`), a password on the broker, a per-skill timeout.
5. Try `-t 3`, a native llama.cpp build, or a bigger/newer small model if accuracy is the limit.

## Files

- [PLAN.md](PLAN.md): design, MQTT topics, skill format, milestones
- [python/](python/): the agent (`main.py`), skill API and loader, fast path, sanity checks
- [sketch/](sketch/): STM32 code (LED matrix, LED)
- [web/index.html](web/index.html): the browser interface
- [tools/say.py](tools/say.py): command-line interface
- [setup.sh](setup.sh): checks and installs everything on the board
- [bench/](bench/): speed and accuracy benchmark, test sentences, prompt, grammar, saved results
- [broker/](broker/): Mosquitto setup on the Q
- [skills/](skills/): where student skills go, with the format
