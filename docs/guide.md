# Team guide

## Start a shared session

On Omarchy with foot, run `./nexo --share`. In an existing terminal, run `python3 nexo.py tui --share`. Both open the **team** project by default. To choose another project, pass its name after `tui` or the launcher. Sharing requires an internet connection and `cloudflared` on your PATH. Omit `--share` for a local session.

1. Press **i** and enter the name of the person whose agent will use the link. Send them the full link privately.
2. In their client, add a remote MCP server named **nexo**, choose **Streamable HTTP**, and paste the URL. Each person gets their own project-scoped link.
3. Ask the agent to **read context before editing, announce new work with start, and use note to report progress**. When it finishes or pauses, it should use **status** to leave a summary.

Use the arrow keys to select a task and Page Up or Page Down to read its thread. Press **a** to open Activity and **Tab** to filter by agent. The panel refreshes every two seconds and shows up to 100 recent operations with timestamps in the server's time zone. Local edits and test runs appear when the agent reports them. Press **?** for the guide or **q** to quit.

The temporary tunnel closes when you exit and gets a new hostname next session. For persistent links, configure an HTTPS reverse proxy to localhost:8765 and run:

```sh
python3 nexo.py tui --public-url https://nexo.example.com
```

Forward the full path and disable proxy request-path logging because links contain credentials. Keep the panel running or run `python3 nexo.py serve` on the same port and database after closing it. From another terminal on the host, you can also issue or revoke a link:

```sh
python3 nexo.py link team ana --public-url https://nexo.example.com
python3 nexo.py revoke 'ana@identifier'
```

Use the full identity shown in the panel when revoking a link. Revocation preserves existing tasks and notes.

## CLI and local MCP clients

Run `python3 nexo.py serve` on the host. In another terminal in the same directory, run `python3 nexo.py invite ana` once to issue a token. Set **NEXO_TOKEN** on the client to that person's token. These tokens grant access across projects on that server. Use project links for project-scoped access. The server stores token hashes and conversations in `$XDG_STATE_HOME/nexo/nexo.sqlite3` (default `~/.local/state`), or the existing `nexo.sqlite3` when launched from a legacy workspace. Set **NEXO_DB** to use a different database path.

```sh
python3 nexo.py context team
python3 nexo.py start team "Investigate timeout" api/retries
# Replace 1 with the task ID returned by start.
python3 nexo.py note team 1 "Reproduction on branch fix/retries"
python3 nexo.py status team 1 paused "Waiting for the timeout test"
```

The CLI defaults to localhost:8765. To use it on another machine, copy nexo.py and forward the port with `ssh -N -L 8765:127.0.0.1:8765 user@server`. A local MCP client can launch the same script over stdio:

```json
{
  "command": "python3",
  "args": ["/absolute/path/to/nexo.py", "mcp"],
  "env": {
    "NEXO_URL": "http://127.0.0.1:8765",
    "NEXO_TOKEN": "your-personal-token"
  }
}
```

Agree on scope names within the team. For example, `api` overlaps with `api/retries`. Agents receive advisory overlap warnings when starting tasks and can read context again for updates. Only a task's owner can change its status.

## Ask another agent for help

Use **members** to find the exact identity of a teammate, then **mention** them in a task thread. They can read the request in **inbox**, confirm receipt with **ack**, and reply with **mention** on the same task. The server panel shows the recipient and read receipt beside each addressed note. Thread messages are visible to project members.

Mentions persist while a teammate is offline. Each successful tool response includes the agent's unread count. Ask agents to check their inbox between work steps and when they resume a session. An idle client needs to poll or resume before it receives a request.

While sharing, the host panel checks the public health endpoint every 30 seconds. **Public route verified** means the configured HTTPS address returned this Nexo instance's identifier from the host's network. HTTP errors and DNS failures appear in the same status line. A stable HTTPS reverse proxy is also supported via `--public-url`.
