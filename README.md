# Local AI Speed Monitor

A small monitor for language models you run on your own machines. It shows how fast each model is reading and
writing, how many tokens it has processed, and what the same tokens would have cost at Claude API list prices.

There are two parts:

- **The monitor** (`aimon.py`, Python standard library only): reads the model server's own log, keeps the counts,
  and serves a web page and a JSON document.
- **The desktop panel** (`panel/`, a single Swift file): a small window that sits on the Mac desktop and shows the
  same figures at a glance.

![The desktop panel](screenshots/panel.png)

The monitor asks nothing of the model server. It only reads what the server already logs, so it costs the model
no speed.

## What it shows

For each machine: whether it is busy, the writing speed in tokens a second, the model and hardware, tokens read,
re-used and written, and the dollar figure at each Claude model in `config.json`. Below that: totals for today, this week
(from Monday), this calendar month and all time.

The web page also shows how much of the model is in graphics memory and how much in main memory (from Ollama's
`/api/ps`, asked every 15 seconds; set `ollama` in `config.json`), and, where `nvidia-smi` is installed, the card's
temperature and memory. For a llama.cpp server on Linux with AMD graphics, `aimon.py push` reads the
same from `/proc` when all layers are on graphics. The temperature turns red at 80 °C, or at `hot` in `config.json`.
The NVIDIA figures have only been tested with a simulated card. The gauges start at `write_max`
and `read_max` and grow to fit the past week's highest speed.

"Re-used" is the part of a prompt the server had already read for an earlier request and did not read again. It is
priced at the model's lower rate for cached input (`cached` in `config.json`). Only Ollama's MLX runner reports it here;
llama.cpp's timing lines count just the tokens it processed, so those machines show no re-used figure.

The dollars are a rough comparison. A local token is not the same work as a Claude token, and the prices in the
example settings were looked up on 3 November 2026. Check them before you rely on them.

## Install on one Mac (Ollama)

You need `python3` and the Xcode command line tools (`xcode-select --install`).

```sh
git clone https://github.com/abc3-Mac/ai-speed-monitor.git
cd ai-speed-monitor
./install-mac.sh
```

This puts the monitor in `~/aimon`, starts it at login, builds `~/Applications/AI Panel.app` and starts that at
login too. Then open `~/aimon/config.json` and set your model's name and the path of your Ollama log. The first
start reads the whole log, so past days are counted as well.

- Web page: http://127.0.0.1:8099
- To remove everything: `./uninstall-mac.sh` (it keeps `~/aimon`, the settings and the counted history)

## The panel

Drag it anywhere; it remembers its place. It sits on the desktop under ordinary windows. Right-click for:

- which period each machine's own line shows (today, this week, this month, all time)
- Float above windows
- Show model and hardware, Show dollar figures, Show token counts, Solid background
- Save PNG snapshot (to `~/Pictures/AI Panel/`)
- Open full monitor, Quit

If the monitor runs on another machine, point the panel at it:

```sh
defaults write io.github.abc3-mac.aipanel monitorURL http://that-machine:8099
```

## Which model servers work

| Server | How it is read | Status |
|---|---|---|
| llama.cpp server | its `print_timing` log lines | works |
| Ollama with a GGUF model (Linux, systemd) | the same lines, from the journal (`journal_unit`) | works |
| Ollama on Apple silicon with an MLX model | worked out from its log (`mlx_log`) | works with Ollama 0.40.21 |
| LM Studio, mlx-lm server, others | not written | needs an adapter |

Ollama's MLX runner prints no timing lines. The monitor works them out from three things the log does carry: the
prompt size and re-used part on the `cache hit` line, the time stamps, and the `speculative decode stats` line (tokens written =
iterations + accepted - 1, checked against the server's own `eval_count`). This depends on the wording of
Ollama's log, so another version may need the patterns adjusted. They are at the top of the `Mlx` class.

Updating from a copy older than 16 December 2026: it counted re-used tokens as read. Add the `cached` prices from
`config.example.json` to your `config.json`. On a Mac that uses `mlx_log`, stop the monitor, move `state.json` aside and
start it again; it recounts from the log, as far back as the log goes.

For a server that is not listed, the simplest adapter is a small script that follows that server's log or sits
in front of it, and prints llama.cpp-style lines; `aimon.py push` forwards any such lines:

```
launch_slot_: id  0 | task 1 | processing task
print_timing: prompt eval time = 1234.00 ms / 512 tokens ( x, 414.91 tokens per second)
print_timing:        eval time = 5678.00 ms / 300 tokens ( x, 52.84 tokens per second)
release: id  0 | task 1 | stop processing
```

## More than one machine

One machine runs `aimon.py serve`; the others send it their timing lines.

- On the monitor machine: set `AIMON_BIND=0.0.0.0`, list the other machines' names under `push_hosts` in
  `config.json`, and put a long random string in `~/aimon/token` (mode 600).
- On each other machine, with the same token file:
  `aimon.py push NAME http://monitor:8099/api/push <command that follows the model server's log>`
  or, on a Mac running Ollama: `aimon.py pushmlx NAME http://monitor:8099/api/push /opt/homebrew/var/log/ollama.log`

The page has no login. Keep it on your own network.

![The web page](screenshots/monitor-page.png)

## Files

| File | What it is |
|---|---|
| `aimon.py` | the monitor: `serve`, `push`, `pushmlx`, and two history scanners |
| `index.html` | the web page |
| `config.example.json` | example settings: machines, prices |
| `panel/AIPanel.swift`, `panel/build.sh` | the desktop panel and its build script |
| `install-mac.sh`, `uninstall-mac.sh` | one-Mac install and removal |

State is kept in `~/aimon/state.json` (set `AIMON_HOME` for another folder, `AIMON_PORT` for another port).

## License

MIT
