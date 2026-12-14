# Changes

## 0.0.3 (2026-12-13)
The first version that runs as described. The scripts inside called themselves 1.7.0 and 1.4.0; all now carry the repository's version.

- **Fixed: neither main script could start.** `systemagent.py` had statements Python does not accept, and `systemagent.sh` had a broken test.
- **It only reports until you allow more.** Repairs were on by default. They are now off, and start as a dry run.
- **Safer repairs.** Cleaning keeps to old files of its own user in three folders. A process is asked to finish, never forced. Each repair has a cooldown.
- **Repairs that never worked now do:** the processor repair looked for a name that was never used, and the memory repair ran an empty command.
- **Shell version:** the network check and the email alerts never ran, and the cooldown was forgotten after each look. Settings can no longer change other variables. Alerts no longer have a default recipient.
- **Ollama:** no extra library, no automatic download of a model, and only on this computer unless you allow another. It is asked when something is wrong, not at every look.
- New: `--once`, `--json`, `--print-config`, exit codes, tests, and documentation.
- The four first prototypes moved to `old/`.

Settings from before still work, except `self_heal_memory_clear_caches`, `self_heal_processes_cleanup_zombies` and `ollama_init_timeout_seconds`, which are gone. The shell version's settings were reduced; see [docs/RUNNING.md](docs/RUNNING.md).
