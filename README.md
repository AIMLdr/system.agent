# system.agent

Watches a Linux computer, tells you what is wrong, and can repair a few things if you allow it.

```
$ python3 systemagent/systemagent.py --once
CRITICAL  workshop, 2026-12-13T18:22:21-07:00

  CRITICAL disk / at 98%, 4.6 GB free

  processor 8% of 4 cores, load 1.33
  memory    61%, 2.2 GB available, swap 74%
  disk      / 98%, 4.6 GB free
  processes 288, 0 zombies
  network   reachable
```

**It only reports until you say otherwise.** Repairs are off. When you turn them on, it first only describes what it would do.

## Start
You need Linux, Python 3.9 or newer, and `psutil`.

```bash
git clone https://github.com/AIMLdr/system.agent
cd system.agent
python3 -m venv venv && venv/bin/pip install -r requirements.txt
venv/bin/python systemagent/systemagent.py --once     # check once
venv/bin/python systemagent/systemagent.py            # keep watching; Ctrl+C stops it
```

`--once` ends with 0 (nominal), 1 (warning), 2 (critical) or 3 (something could not be read), so other programs can use it. Add `--json` for all the readings.

## What it does

| | |
|---|---|
| **Watches** | processor and load, memory and swap, disk, finished processes left behind, network, temperature |
| **Tells you** | on screen, in a log, and by email if you set it up |
| **Repairs**, if allowed | deletes old logs and your old temporary files, stops a runaway process, restarts the network, drops the file cache |
| **Explains**, if you want | a local [Ollama](https://ollama.com) model gives its opinion of a problem. It is never acted on |

## Read more
- [Settings](docs/CONFIGURATION.md)
- [Repairs and their limits](docs/SAFETY.md). Read this before you turn repairs on.
- [Keep it running](docs/RUNNING.md): Supervisor, systemd, the AION chroot, and the smaller shell version
- [Changes](CHANGELOG.md)

`old/` holds the first prototypes, kept for reference. **Do not run them:** they were written to delete files and stop programs without asking.

## Test
```bash
venv/bin/python -m unittest discover -s tests
```

## Licence
BANKON License: see [LICENSE](LICENSE). This software is under [MIT](LICENSE.MIT).

Part of [AIMLdr](https://github.com/AIMLdr).
