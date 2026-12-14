# The first prototypes
Kept for reference, unchanged and not maintained. **Do not run them.** Use `systemagent/systemagent.py`.

- `system.agent.py` stops Python programs that have run for an hour, and deletes everything in `/var/log/aion`.
- `diagnostic_agent.py` deletes old files in `/var/log` and `/tmp` without asking. It also stops at a missing import and a missing reading.
- `ollama_agent.py` and `ollama_system.py` need readings or imports they do not have.
- `system.agent.md` describes `system.agent.py`; `config.json` belongs to `diagnostic_agent.py`.
