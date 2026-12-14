# Repairs and their limits

A repair treats a symptom. A service that keeps failing still needs a person to find out why.

## Turn repairs on in two steps
1. Set `self_healing_enabled` to `true` and leave `self_heal_dry_run` at `true`. Watch the log for a few days. Each line marked `repair` says what would have been done.
2. If you agree with every line, set `self_heal_dry_run` to `false`.

## What each repair does

| Repair | It does | It does not |
|---|---|---|
| Disk | deletes logs already put away (`.gz`, `.1`, `.old` and the like), and temporary files not read or changed for days | touch files of another user, follow links, or work outside `/tmp`, `/var/tmp` and `/var/log` |
| Processes | reminds a parent to collect its finished children | stop the parent |
| Processor | asks the busiest process to finish, politely | force it, or touch system users, young processes, the excluded names, the agent, or what started the agent |
| Memory | drops the kernel's file cache | free memory that a program holds. It makes the reading look better and the disk busier, so leave it off unless you know why you want it |
| Network | restarts the network service in use | check first whether someone is connected. **You can lose a remote session** |

Run as root, "this user's files" means root's. Run the agent as a user of its own.

## sudo
Three actions need root. The agent calls `sudo -n`, which fails instead of asking for a password. Allow only the commands you use, with `sudo visudo -f /etc/sudoers.d/system-agent`:

```
aion ALL=(root) NOPASSWD: /usr/sbin/sysctl -q vm.drop_caches=1
aion ALL=(root) NOPASSWD: /usr/bin/systemctl restart NetworkManager
aion ALL=(root) NOPASSWD: /usr/bin/mandb -q
```

The shell version needs `/usr/bin/systemctl restart -- ollama.service`, or whichever service you name. Check each path with `command -v`. Never give it `ALL`. The user must not be able to change the agent's own files:
whoever can edit the script can use its rights.

## The model
A model's opinion is written to the log and marked as not checked. Nothing is done because of it. With `ollama_allow_remote`, your readings leave the computer.

## What it cannot see
- It watches one disk and one network address.
- Inside a chroot or container it may see the host's processor and memory, and not the host's services or firewall.
- Many virtual machines have no temperature sensors. The agent then says nothing about temperature.
- A short peak between two looks is missed.
