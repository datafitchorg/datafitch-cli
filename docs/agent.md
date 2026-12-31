# The local agent

The agent makes folders on a laptop or server into DataFitch sources. It runs in the background,
sends new and changed files from the folders you list to the streams you name, and DataFitch can see
it, ask it to sync now, and switch it off.

It is the same sync engine as [`datafitch data sync`](data-sync.md), plus a connection to DataFitch.

## Set up

```console
$ datafitch login                      # a key with streams:write, once
$ datafitch agent register --name finance-laptop \
      --folder "sales=~/Sales:Sales Feed:*.csv" \
      --folder "hr=~/HR exports:HR Feed"
$ datafitch agent install-service      # start now and at every login
```

A folder is `NAME=PATH:STREAM[:PATTERN]`:

- `NAME` is what DataFitch shows for the folder (letters, digits, `.`, `_`, `-`);
- `PATH` is the folder on this machine (`~` works; a Windows drive like `C:\Data` is fine);
- `STREAM` is the stream its files go to;
- `PATTERN` is optional file name globs, comma separated (`*.csv,*.xlsx`).

Subfolders are included unless you pass `--no-recursive`. The agent syncs every 60 seconds
(`--interval`).

## Commands

| Command | |
|---|---|
| `agent register --name N --folder SPEC ...` | Register this machine. Uses your login's key once; the agent gets its own key. |
| `agent run [--once]` | Run in the foreground (what the service runs). |
| `agent status` | The folders, what has been sent, whether the service is installed. |
| `agent folders add SPEC` / `agent folders remove NAME` | Change the folders. Restart the agent afterwards. |
| `agent install-service [--print]` | macOS: a launchd agent in `~/Library/LaunchAgents`. Linux: a systemd user unit. Windows: prints the Task Scheduler command. |

The config is `~/.datafitch/agent.json` (`DF_AGENT_HOME` moves the folder), readable by you alone.
What each folder has sent is kept in `~/.datafitch/manifests/`, not in the folder itself. The
service writes its log to `~/.datafitch/agent.log`.

## In DataFitch

The agent appears in DataFitch with its host, version and folders, online or offline, and the files
it sent. From there you can **Sync now**, **disable** it or **delete** it. A file the agent sends is
an ordinary delivery: an "on new data" schedule on the stream runs the pipeline when files arrive.

If the machine is off, nothing is lost: files that arrived meanwhile are sent when it is back.

## Security and privacy

- **Outbound only.** The agent opens every connection, over HTTPS, to the DataFitch address you
  registered with. Nothing has to be opened in a firewall or router, and DataFitch never connects
  to the machine.
- **Only the folders you list.** Which folders are exposed is decided in the agent's own config on
  this machine. DataFitch can ask the agent to sync or stop; it cannot name a path or ask for any
  other file. It is told folder names and counts, never paths.
- **Read-only.** The agent only reads the folders. Its bookkeeping lives in `~/.datafitch`.
- **Its own key.** At registration DataFitch issues the agent a key of its own (scopes
  `streams:write`, `streams:read`, `agents:connect`), acting as the user who registered it. Your
  login's key is not stored by the agent. Disabling or deleting the agent in DataFitch revokes its
  key, and the agent stops on its next call.
- **Every delivery is recorded** in DataFitch with the agent and folder it came from.
