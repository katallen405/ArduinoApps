# MQTT broker on the UNO Q

The Q runs its own Mosquitto, so commands never leave your network and no internet is needed. Do this on the Q (SSH or App Lab terminal). It takes about 5 minutes and is independent of the benchmark.

## 1. Install

```bash
sudo apt update
sudo apt install -y mosquitto mosquitto-clients
```

## 2. Allow other machines to connect

Mosquitto 2.x only listens on localhost by default. Create `/etc/mosquitto/conf.d/q.conf`:

```
listener 1883
allow_anonymous true
```

Then:

```bash
sudo systemctl enable --now mosquitto
sudo systemctl restart mosquitto
```

`allow_anonymous true` is fine on a private classroom network or the Q's own hotspot. On a shared network, use a password instead:

```bash
sudo mosquitto_passwd -c /etc/mosquitto/passwd student
```

and replace `allow_anonymous true` with `allow_anonymous false` and `password_file /etc/mosquitto/passwd`.

## 3. Find the Q's address

```bash
hostname -I
```

(or use `<hostname>.local` if mDNS works on your network).

## 4. Test it

On the Q, in one terminal:

```bash
mosquitto_sub -t 'q/#' -v
```

From your laptop (replace the address; `brew install mosquitto` on macOS gives you the clients):

```bash
mosquitto_pub -h <q-address> -t q/cmd -m "type hi on the led matrix"
```

The Q's terminal should print `q/cmd type hi on the led matrix`. If the laptop can't connect, check that both are on the same network and that no firewall blocks port 1883 (`sudo ss -ltnp | grep 1883` on the Q should show it listening on `0.0.0.0`).

From Python on the laptop, the `mqttlib` wrapper in `Public stuff/useful libraries` uses `test.mosquitto.org` by default; point it at the Q's address instead (check `MQTTLIB.md` for the host option).

## Topics used by the project

`q/cmd` (you → Q, English), `q/status` (Q → you), `q/stop` (you → Q, bypasses the LLM).
