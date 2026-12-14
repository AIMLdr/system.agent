# Keep it running

## With Supervisor
```bash
sudo useradd --system --create-home aion
sudo mkdir -p /opt/aion/system_agent /var/log/aion
sudo cp systemagent/systemagent.py systemagent/config.json /opt/aion/system_agent/
sudo python3 -m venv /opt/aion/venv && sudo /opt/aion/venv/bin/pip install -r requirements.txt
sudo cp supervisor/aion_system_agent.conf /etc/supervisor/conf.d/
sudo supervisorctl reread && sudo supervisorctl update
sudo supervisorctl status aion_system_agent
```
The files stay root's, so the agent cannot change itself. Its log is `/var/log/aion/system_agent.log`. Leave `log_file` empty, or everything is written twice. For old logs to be cleaned, the user `aion` must own them.

## With systemd
Save this as `/etc/systemd/system/system-agent.service`, then run `sudo systemctl enable --now system-agent`. The log is in `journalctl -u system-agent`.

```ini
[Unit]
Description=system.agent
After=network.target

[Service]
User=aion
ExecStart=/opt/aion/venv/bin/python /opt/aion/system_agent/systemagent.py
Restart=on-failure

[Install]
WantedBy=multi-user.target
```

## The shell version
`systemagent/systemagent.sh` is for places without Python. It watches the processor, memory, disk, network, one service and one port. Its only repair is restarting that service. It needs Bash 4 and the usual Linux tools; `mail` only for alerts.

```bash
systemagent/systemagent.sh --once      # 0: fine, 1: something is wrong
```

Settings are `KEY=value` lines in `/opt/aion/config/system_agent.conf`, or the file you name with `--config`:

| Setting | Default |
|---|---|
| `MONITOR_INTERVAL` | 60 seconds |
| `LOG_FILE` | none; the log goes to stderr |
| `CPU_ALERT_THRESHOLD`, `MEM_ALERT_THRESHOLD`, `DISK_ALERT_THRESHOLD` | 90, 90, 85 percent |
| `DISK_FILESYSTEM` | `/` |
| `NETWORK_CHECK_ENABLED`, `NETWORK_CHECK_HOST` | true, `1.1.1.1` |
| `SERVICE_NAME_TO_CHECK` | none, for example `ollama.service` |
| `PORT_TO_CHECK`, `PORT_EXPECTED_LISTEN_IP` | none, `127.0.0.1`. Warns when the port is open to other computers too; `any` allows that |
| `EMAIL_ALERTS_ENABLED`, `EMAIL_RECIPIENT`, `ALERT_COOLDOWN` | false, none, 3600 seconds |
| `SELF_HEAL_ENABLED` | false |

## In the AION chroot
`sudo systemagent/activate_aion_agent.sh [folder] [user]` copies the shell version into the chroot and checks once. The defaults are `/opt/aion_chroot` and `aion`. This script has been checked for mistakes but not run in a real chroot for this version.
