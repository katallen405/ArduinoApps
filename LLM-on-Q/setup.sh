#!/usr/bin/env bash
# Install and start everything "LLM on Q" needs on an Arduino UNO Q.
#
#   bash setup.sh            check, install what is missing, start everything
#   bash setup.sh --check    only report what is and isn't in place (changes nothing)
#
# Run it ON THE BOARD (ssh in, `adb shell`, or the App Lab terminal), from this folder.
# Safe to run again: it skips whatever is already done. Needs the board on the internet the first time.
set -u

CHECK_ONLY=0
[ "${1:-}" = "--check" ] && CHECK_ONLY=1

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
APPS="$HOME/ArduinoApps"
APP_DIR="$APPS/LLM-on-Q"
MODEL_DIR="$HOME/models"
MODEL="qwen2.5-0.5b-instruct-q4_k_m.gguf"
MODEL_URL="https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/resolve/main/$MODEL"
MODEL_MIN_BYTES=400000000
LLAMA_IMG="ghcr.io/arduino/app-bricks/llamacpp-runner:0.12.1"
MQTT_IMG="eclipse-mosquitto:2"
MQTT_CONF_DIR="$HOME/mosquitto"

PROBLEMS=0
ok()   { printf '  \033[32m✓\033[0m %s\n' "$*"; }
note() { printf '  \033[33m•\033[0m %s\n' "$*"; }
bad()  { printf '  \033[31m✗\033[0m %s\n' "$*"; PROBLEMS=$((PROBLEMS + 1)); }
step() { printf '\n\033[1m%s\033[0m\n' "$*"; }
die()  { printf '\n\033[31mStopped: %s\033[0m\n' "$*"; exit 1; }
port_open() { (echo >"/dev/tcp/127.0.0.1/$1") 2>/dev/null; }
container_exists() { docker ps -a --format '{{.Names}}' | grep -qx "$1"; }
container_running() { docker ps --format '{{.Names}}' | grep -qx "$1"; }

# ---------------------------------------------------------------- 1. the board
step "1. Checking the board"
[ "$(uname -m)" = "aarch64" ] && ok "aarch64 (an UNO Q)" || die "this is $(uname -m), not an UNO Q. Run this on the board itself."
command -v curl >/dev/null && ok "curl" || die "curl is missing (sudo apt install curl)"
command -v docker >/dev/null && ok "docker" || die "docker is missing. Set up the board with Arduino App Lab first."
docker ps >/dev/null 2>&1 && ok "docker works for user $(whoami)" || die "docker needs permission. Try: sudo usermod -aG docker $(whoami), then log in again."
command -v arduino-app-cli >/dev/null && ok "arduino-app-cli" || die "arduino-app-cli is missing. Update the board with App Lab."
MEM_MB=$(awk '/MemTotal/ {print int($2/1024)}' /proc/meminfo)
[ "$MEM_MB" -ge 3000 ] && ok "${MEM_MB} MB RAM" || note "${MEM_MB} MB RAM: the 4 GB board is recommended; this may be too small"
# What still has to be downloaded decides how much disk space we need.
NEED_MB=100
[ -f "$MODEL_DIR/$MODEL" ] && [ "$(stat -c %s "$MODEL_DIR/$MODEL")" -ge $MODEL_MIN_BYTES ] || NEED_MB=$((NEED_MB + 500))
docker image inspect "$LLAMA_IMG" >/dev/null 2>&1 || NEED_MB=$((NEED_MB + 400))
docker image inspect "$MQTT_IMG" >/dev/null 2>&1 || NEED_MB=$((NEED_MB + 50))
FREE_MB=$(df -Pm / | awk 'NR==2 {print $4}')
if [ "$FREE_MB" -ge "$NEED_MB" ]; then ok "${FREE_MB} MB free disk (need about ${NEED_MB} MB)"
else bad "only ${FREE_MB} MB free disk, need about ${NEED_MB} MB. Free space with: docker container prune -f; docker image prune -f; sudo apt clean"
  [ $CHECK_ONLY = 0 ] && die "not enough disk space"; fi
if curl -s -o /dev/null -m 8 https://huggingface.co; then ok "internet"; else
  if [ $NEED_MB -gt 100 ]; then bad "no internet, and there are downloads to do. Connect the board to Wi-Fi."; [ $CHECK_ONLY = 0 ] && die "no internet"
  else note "no internet (not needed right now)"; fi; fi

# ---------------------------------------------------------------- 2. the app files
step "2. The app"
if [ "$HERE" = "$(cd "$APP_DIR" 2>/dev/null && pwd -P)" ]; then ok "running from $APP_DIR"
elif [ -f "$APP_DIR/app.yaml" ]; then ok "app already at $APP_DIR"
  [ $CHECK_ONLY = 0 ] && { cp -R "$HERE"/. "$APP_DIR"/ && ok "updated it from $HERE"; }
elif [ $CHECK_ONLY = 1 ]; then bad "app not copied to $APP_DIR yet (setup will do it)"
else mkdir -p "$APP_DIR" && cp -R "$HERE"/. "$APP_DIR"/ && ok "copied the app to $APP_DIR"; fi

# ---------------------------------------------------------------- 3. the model
step "3. Language model (Qwen2.5-0.5B, 470 MB)"
if [ -f "$MODEL_DIR/$MODEL" ] && [ "$(stat -c %s "$MODEL_DIR/$MODEL")" -ge $MODEL_MIN_BYTES ]; then ok "$MODEL_DIR/$MODEL"
elif [ $CHECK_ONLY = 1 ]; then bad "model not downloaded yet"
else
  mkdir -p "$MODEL_DIR"
  echo "  downloading (resumes if interrupted)..."
  if [ -t 1 ]; then BAR="--progress-bar"; else BAR="-sS"; fi    # a bar only on a real terminal
  curl -L --fail -C - $BAR -o "$MODEL_DIR/$MODEL" "$MODEL_URL" || die "model download failed. Run setup.sh again to resume."
  [ "$(stat -c %s "$MODEL_DIR/$MODEL")" -ge $MODEL_MIN_BYTES ] && ok "downloaded" || die "the downloaded model file is too small. Delete $MODEL_DIR/$MODEL and run again."
fi

# ---------------------------------------------------------------- 4. docker images
step "4. Docker images"
for img in "$LLAMA_IMG" "$MQTT_IMG"; do
  if docker image inspect "$img" >/dev/null 2>&1; then ok "$img"
  elif [ $CHECK_ONLY = 1 ]; then bad "$img not pulled yet"
  else echo "  pulling $img ..."; docker pull -q "$img" >/dev/null && ok "$img" || die "could not pull $img"; fi
done

# ---------------------------------------------------------------- 5. broker + model server
step "5. MQTT broker and language-model server (Docker containers)"
if container_running mosquitto; then ok "mosquitto is running"
elif [ $CHECK_ONLY = 1 ]; then bad "mosquitto not running"
else
  container_exists mosquitto && docker rm -f mosquitto >/dev/null
  { port_open 1883 || port_open 9001; } && die "port 1883 or 9001 is already in use by something else"
  mkdir -p "$MQTT_CONF_DIR"
  [ -f "$MQTT_CONF_DIR/mosquitto.conf" ] || printf 'listener 1883\nallow_anonymous true\n\nlistener 9001\nprotocol websockets\nallow_anonymous true\n' > "$MQTT_CONF_DIR/mosquitto.conf"
  docker run -d --name mosquitto --restart unless-stopped --network host -v "$MQTT_CONF_DIR":/mosquitto/config "$MQTT_IMG" >/dev/null \
    && ok "started mosquitto (MQTT 1883, WebSockets 9001)" || die "could not start mosquitto"
fi
if container_running llm-server; then ok "llm-server is running"
elif [ $CHECK_ONLY = 1 ]; then bad "llm-server not running"
else
  container_exists llm-server && docker rm -f llm-server >/dev/null
  port_open 8080 && die "port 8080 is already in use by something else"
  docker run -d --name llm-server --restart unless-stopped --network host -v "$MODEL_DIR":/models \
    -e LD_LIBRARY_PATH=/opt/pkg-cpu/lib --entrypoint /opt/pkg-cpu/bin/llama-server "$LLAMA_IMG" \
    -m "/models/$MODEL" -c 2048 -np 1 -t 4 --port 8080 --device none --host 0.0.0.0 >/dev/null \
    && ok "started llm-server" || die "could not start llm-server"
fi
if container_running llm-server; then
  printf '  waiting for the model to load'
  for _ in $(seq 1 60); do curl -s -m 2 localhost:8080/health | grep -q '"ok"' && break; printf '.'; sleep 3; done; echo
  curl -s -m 2 localhost:8080/health | grep -q '"ok"' && ok "language model is answering" || bad "llm-server is not answering yet: docker logs llm-server"
fi

# ---------------------------------------------------------------- 6. the app
step "6. The LLM on Q app (flashes the LED-matrix sketch and starts the agent)"
if [ $CHECK_ONLY = 1 ]; then
  container_running llm-on-q-main-1 && ok "app is running" || bad "app is not running"
else
  # The board runs one app at a time: stop whatever else is running.
  for name in $(docker ps --format '{{.Names}}' | grep -- '-main-1$' | sed 's/-main-1$//'); do
    [ "$name" = "llm-on-q" ] && continue
    for d in "$APPS"/*/; do
      [ "$(basename "$d" | tr 'A-Z' 'a-z')" = "$name" ] && { note "stopping the running app '$(basename "$d")'"; arduino-app-cli app stop "${d%/}" >/dev/null 2>&1; }
    done
  done
  # `app start` refuses to start an app that is already running, so stop ours first (a re-run).
  container_running llm-on-q-main-1 && arduino-app-cli app stop "$APP_DIR" >/dev/null 2>&1
  echo "  starting (the first time this compiles the sketch and downloads a Python package: 1-3 minutes)..."
  arduino-app-cli app start "$APP_DIR" >/tmp/llm-on-q-start.log 2>&1 && ok "app started" || { tail -15 /tmp/llm-on-q-start.log; die "the app did not start (log above)"; }
  for _ in $(seq 1 30); do arduino-app-cli app logs "$APP_DIR" --tail 40 2>/dev/null | grep -q 'mqtt\] connected' && break; sleep 3; done
  arduino-app-cli app logs "$APP_DIR" --tail 40 2>/dev/null | grep -q 'mqtt\] connected' && ok "the agent is connected to the broker" || bad "the agent has not connected yet: arduino-app-cli app logs $APP_DIR"
fi

# ---------------------------------------------------------------- done
IP=$(ip -4 route get 1.1.1.1 2>/dev/null | awk '{for (i=1;i<=NF;i++) if ($i=="src") print $(i+1)}')
step "Summary"
if [ $PROBLEMS = 0 ]; then printf '  \033[32mEverything is in place.\033[0m\n'; else printf '  \033[31m%d problem(s) above.\033[0m\n' "$PROBLEMS"; fi
cat <<EOF

  This board's address:  ${IP:-unknown (run: hostname -I)}

  On your computer, open web/index.html in a browser, or use this address in the page's "Board" box:
      ${IP:-<board address>}
  Then try:  "Type Hi on the LED matrix"   "What time is it?"   "Blink twice then show a check mark"
  See README.md ("Share it / set it up on another board") for more.
EOF
[ $PROBLEMS = 0 ]
