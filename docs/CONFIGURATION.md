# Settings

The agent reads `/opt/aion/system_agent/config.json`, or else `config.json` beside the script, or the file you name with `--config`. Leave out anything you do not want to change.
An unknown name is ignored and a bad value gives way to the default. Both are said in the log. `--print-config` shows what is in force.

## Watching

| Setting | Default | Meaning |
|---|---|---|
| `monitor_interval` | 60 | seconds between looks, 10 or more |
| `log_level` | `INFO` | `DEBUG`, `INFO`, `WARNING` or `ERROR` |
| `log_file` | none | also write the log here; ten MB at a time, five kept |
| `cpu_threshold` | 85 | percent of the whole processor |
| `memory_threshold` | 90 | percent |
| `swap_threshold` | 75 | percent |
| `disk_threshold` | 85 | percent |
| `disk_path` | `/` | the disk to watch |
| `zombie_threshold` | 10 | finished processes their parents have not collected |
| `temp_alert_threshold` | 80 | °C |
| `network_check_enabled` | true | try a connection at each look |
| `network_connectivity_host` | `1.1.1.1` | where to |
| `network_connectivity_port` | 53 | |
| `network_connectivity_timeout` | 3 | seconds |

## Email

| Setting | Default | Meaning |
|---|---|---|
| `email_alerts_enabled` | false | needs a recipient |
| `email_recipient` | none | |
| `email_sender` | `system-agent@localhost` | |
| `smtp_host` | `localhost` | a mail server that takes mail without a password |
| `smtp_port` | 25 | |
| `alert_cooldown_minutes` | 60 | the same set of problems is mailed at most this often |

## A model's opinion

| Setting | Default | Meaning |
|---|---|---|
| `ollama_enabled` | false | ask a model when something is wrong |
| `ollama_model` | none | a model you already have; the agent never downloads one |
| `ollama_host` | `http://127.0.0.1:11434` | |
| `ollama_allow_remote` | false | allow a host that is not this computer. The readings are sent there, without the computer's name |
| `ollama_timeout_seconds` | 180 | |
| `ollama_cooldown_minutes` | 60 | |

## Repairs
Read [Repairs and their limits](SAFETY.md) first.

| Setting | Default | Meaning |
|---|---|---|
| `self_healing_enabled` | **false** | the main switch |
| `self_heal_dry_run` | **true** | only say what would be done |
| `self_heal_cooldown_minutes` | 30 | each repair at most this often |
| `self_heal_disk_enabled` | true | when the disk is above its threshold |
| `self_heal_disk_log_path` | `/var/log/aion` | where old logs are |
| `self_heal_disk_log_max_age_days` | 30 | |
| `self_heal_disk_tmp_path` | `/tmp` | |
| `self_heal_disk_tmp_max_age_days` | 7 | |
| `self_heal_processes_enabled` | true | remind parents to collect finished processes |
| `self_heal_cpu_enabled` | false | ask the busiest process to finish |
| `self_heal_cpu_threshold` | 95 | percent of **one** core |
| `self_heal_cpu_kill_limit` | 1 | how many at a time |
| `self_heal_cpu_min_age_seconds` | 600 | younger processes are left alone |
| `self_heal_cpu_exclude_procs` | system programs, shells, desktops, databases, Python, Ollama | beginnings of names that are never stopped. Your list replaces this one |
| `self_heal_memory_enabled` | false | drop the file cache |
| `self_heal_network_enabled` | false | restart the network service |
| `self_heal_network_service_names` | `NetworkManager`, `systemd-networkd`, `networking` | the first one that is running |

## Upkeep

| Setting | Default | Meaning |
|---|---|---|
| `mandb_enabled` | false | refresh the index of manual pages when the processor is quiet |
| `cpu_permit_man_update` | 50 | quiet means below this percent |
| `mandb_min_interval_hours` | 6 | |
