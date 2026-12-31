# Sending files to a stream

`datafitch data` sends files from your machine to a DataFitch stream. Each file becomes one
delivery (a stream instance), loaded the same way as a file uploaded in the browser: the stream's
parser, date parser, Data Quality rules and "on new data" schedules all apply.

You need an API key with the **`streams:write`** scope (Settings > API Keys), saved with
`datafitch login` or given as `DF_URL` and `DF_API_KEY`. `--wait` also reads the delivery's status,
which needs `streams:read`.

## data push: send once

```console
$ datafitch data push sales.csv --stream "Sales Feed"
$ datafitch data push sales.csv --stream "Sales Feed" --wait 120
$ datafitch data push ./exports --stream "Sales Feed" --pattern "*.csv,*.xlsx" --recursive
```

| Option | |
|---|---|
| `--stream NAME` / `--stream-id ID` | The stream to send to, in your key's namespace. |
| `--pattern GLOBS` | File name patterns, comma separated (folders only; default every file). |
| `-r`, `--recursive` | Include subfolders. |
| `--process-date YYYY-MM-DD` | The deliveries' process date. Default: what the stream's date parser finds, else today. |
| `--tag TAG` | Instance tag, for schedules that select by tag. |
| `--wait SECONDS` | Wait for each delivery to load and print its status. Exit code 1 if one failed or failed DQ. |

`push` does not remember what it delivered: run it twice and the file is sent twice. What it does
remember is an upload it could not finish: run the same command again and that file continues from
what the server holds (kept in `pending-uploads.json` in the config folder; a file that changed since
is sent anew).

## data sync: send what is new

```console
$ datafitch data sync ./exports --stream "Sales Feed"
$ datafitch data sync ./exports --stream "Sales Feed" --watch --interval 30
```

`sync` sends the folder's files that were not sent before, and files that changed since. It keeps
track in `.datafitch-sync.json` in the folder (relative path, size, modified time, SHA-256, upload
and instance id). A file that was only touched (same content) is not sent again.

A file is sent only after its size and modified time hold still across two checks (`--settle`
seconds apart, default 2), so a file still being copied in is left for the next run. Lock files,
partial downloads and hidden files (`.~lock.*`, `~$*`, `*.part`, `*.tmp`, `*.crdownload`,
`.DS_Store`, dot-files) are never sent.

The manifest belongs to one stream. To point the folder at another stream, pass `--reset` (every
file is then sent again).

## Large files and dropped connections

Every file is sent in chunks (the server picks the size, normally 8 MB). If the connection drops,
the chunk is retried with backoff; if the server already holds more or fewer bytes than expected,
sending continues from what it holds. `sync` saves the upload id before the first byte goes, so an
interrupted sync resumes the same upload next time instead of starting over. The server checks the
file's SHA-256 before it accepts the delivery.

## Exit codes

0 done; 1 a delivery did not load (`--wait`); 2 bad usage; 3 the server refused or could not be
reached, or a file failed to send.

For a folder that should feed DataFitch all the time, without a terminal open, use
[the local agent](agent.md).
