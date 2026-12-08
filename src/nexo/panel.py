import curses
import time
from concurrent.futures import ThreadPoolExecutor
from .tunnel import check_route
from contextlib import closing, suppress
from textwrap import wrap
from urllib.parse import urlsplit


def palette():
    plain = (0, curses.A_BOLD, curses.A_BOLD, curses.A_REVERSE)
    if not curses.has_colors() or curses.COLOR_PAIRS < 5:
        return plain
    # The terminal maps ANSI colors to the Omarchy theme.
    try:
        curses.use_default_colors()
        fg, bg = -1, -1
    except curses.error:
        fg, bg = curses.COLOR_WHITE, curses.COLOR_BLACK
    colors = [(fg, bg), (curses.COLOR_BLUE, bg), (curses.COLOR_CYAN, bg),
              (curses.COLOR_BLACK, curses.COLOR_CYAN)]
    for index, (fg, bg) in enumerate(colors, 1):
        curses.init_pair(index, fg, bg)
    return tuple(curses.color_pair(i) for i in range(1, 5))


def dashboard(app, project, base):
    def draw(screen):
        body, muted, bright, selection = palette()
        screen.bkgd(" ", body)
        with suppress(curses.error):
            curses.curs_set(0)
        selected = offset = 0
        guide = False
        activity = False
        actor = None
        scroll = 0
        events = []
        actors = []
        opened = time.monotonic()
        next_sync = 0
        tasks = members = []
        local = urlsplit(base).hostname in ("localhost", "127.0.0.1", "::1")

        probe = None
        next_probe = 0
        route_status = "Checking public route…"

        def put(y, x, text, attr=None):
            h, w = screen.getmaxyx()
            if 0 <= y < h and 0 <= x < w - 1:
                with suppress(curses.error):
                    screen.addnstr(y, x, text.replace("\n", " "), w-x-1, body if attr is None else attr)

        def invite():
            screen.timeout(-1)
            screen.erase()
            put(1, 2, "NEXO  /  New invitation", bright | curses.A_BOLD)
            put(3, 2, "Agent owner's name")
            put(6, 2, "Leave blank and press Enter to go back", muted)
            curses.echo()
            with suppress(curses.error):
                curses.curs_set(1)
            try:
                name = screen.getstr(4, 2, min(64, width-4)).decode(errors="replace").strip()
            finally:
                curses.noecho()
                with suppress(curses.error):
                    curses.curs_set(0)
            if not name:
                return
            try:
                url = app.new_link(project, name, base)
                lines = ["Personal link for " + name, url,
                         "Paste the link into your client as a remote MCP server (Streamable HTTP)."]
                if local:
                    lines.append("This link is local. Start the TUI with --share to invite someone on another machine.")
            except ValueError as exc:
                lines = [str(exc)]
            screen.erase()
            y = 1
            for index, paragraph in enumerate(lines):
                for row in wrap(paragraph, width-5, break_on_hyphens=False):
                    put(y, 2, row, bright if index == 1 else body)
                    y += 1
                y += 1
            put(height-1, 2, "Press Enter to go back", muted)
            screen.getch()

        while True:
            height, width = screen.getmaxyx()
            now = time.monotonic()
            if not local and now >= next_probe:
                if probe is None:
                    probe = pool.submit(check_route, base, app.INSTANCE)
                elif probe.done():
                    route_status = probe.result()
                    probe = None
                    next_probe = now + 30
            if now >= next_sync:
                with closing(app.connect()) as db:
                    tasks = app.run(db, "", "context", {"project": project}, monitor_read=True)["tasks"]
                    members = db.execute("SELECT identity FROM links WHERE project=? ORDER BY identity", (project,)).fetchall()
                    if activity:
                        actors = [r[0] for r in db.execute(
                            "SELECT DISTINCT actor FROM activity WHERE project=? ORDER BY actor", (project,))]
                        query = "SELECT actor, detail, datetime(created,'localtime') AS stamp FROM activity WHERE project=?"
                        params = [project]
                        if actor:
                            query += " AND actor=?"
                            params.append(actor)
                        events = db.execute(query + " ORDER BY id DESC LIMIT 100", params).fetchall()
                next_sync = now + 2
            screen.erase()
            screen.timeout(140)
            if width < 42 or height < 16:
                put(0, 0, "Resize to at least 42 × 16 to view Nexo.")
                put(1, 0, "q quit")
                if screen.getch() == ord("q"):
                    break
                continue

            if width >= 66:
                logo = ("╲  │ ┌── ╲ ╱ ┌─┐", "│╲ │ ├─   ╳  │ │", "│ ╲│ └── ╱ ╲ └─┘")
                for y, stroke in enumerate(logo):
                    put(y, 2, stroke, bright | curses.A_BOLD)
                put(1, 22, project[:width-46], body | curses.A_BOLD)
            else:
                put(1, 2, "N E X O", bright | curses.A_BOLD)
                put(2, 2, project[:width-26], body)
            x = width-22
            for y, trace in enumerate(("    ╱─────       ", "   ╱      ╲    ╱ ", "───        ────  ")):
                put(y, x, trace, muted)
            for i, (y, dx) in enumerate(((2, 0), (2, 3), (0, 5), (0, 10), (2, 11), (2, 15), (0, 17))):
                lit = int(now / .7) % 7 == i
                put(y, x+dx, "✦" if lit else "•", bright | (curses.A_BOLD if lit else 0))
            put(3, 2, "─" * (width-5), muted)
            # A comet crosses the divider every 12 seconds.
            phase = (now - opened) % 12
            if phase < 2.4:
                col = int(phase / 2.4 * (width-6))
                put(3, 2+col, "━✧" if col < width-6 else "✧", bright)
            # The pulse travels between stars.
            path = ((2,1),(2,2),(1,4),(0,6),(0,7),(0,8),(0,9),(1,10),(2,12),(2,13),(2,14),(1,16))
            py, px = path[int((now-opened)*5) % len(path)]
            put(py, x+px, "·", bright | curses.A_BOLD)
            if activity:
                put(4, 2, "Activity · " + (actor or "All agents"), bright | curses.A_BOLD)
                put(5, 2, "Tab filter by agent · ↑↓ history", muted)
                lines = []
                for event in events:
                    lines.append((event["stamp"] + "  " + event["actor"], bright))
                    lines.extend((row, body) for row in wrap(event["detail"], width-5))
                if not lines:
                    lines = [("Waiting for the first agent action…", body)]
                visible = height - 9
                scroll = min(scroll, max(0, len(lines)-visible))
                for j, (row, style) in enumerate(lines[scroll:scroll+visible]):
                    put(7+j, 2, row, style)
            elif guide or not tasks:
                y = 4
                paragraphs = [
                    ("Getting started", bright | curses.A_BOLD),
                    ("See who is working on what. Share findings so others can reuse your work.", body),
                    ("1  Press i to create a link for each agent.", bright),
                    ("2  Add the link to the agent's client as a remote MCP server (Streamable HTTP).", body),
                    ("3  Ask your agent to read context and announce its task. Its thread will appear here.", body),
                ]
                for text, style in paragraphs:
                    for row in wrap(text, width-5):
                        put(y, 2, row, style)
                        y += 1
                    if height >= 23:
                        y += 1
                if y < height-2:
                    put(y, 2, f"{len(members)} links created · " + ("Local session" if local else "Remote access"), muted)
            else:
                put(4, 2, f"{len(tasks)} tasks · Invited: " + (", ".join(m[0] for m in members) or "none"), muted)
                selected = min(selected,len(tasks)-1)
                rows = min(len(tasks),max(2,(height-10)//2))
                first = max(0,selected-rows+1)
                for i, task in enumerate(tasks[first:first+rows], first):
                    put(6+i-first, 2, f"#{task['id']} [{task['state']}] {task['title']} · {task['owner']}",
                        selection if i == selected else body)
                task = tasks[selected]
                top = rows+7
                put(top, 2, f"Thread #{task['id']} · {task['scope']}", bright)
                notes = []
                for note in task["notes"]:
                    byline = note["author"]
                    if note["recipient"]:
                        receipt = "read" if note["read_at"] else "unread"
                        byline += f" → {note['recipient']} [{receipt}]"
                    notes.extend(wrap(f"{byline} · {note['text']}", width-5))
                visible = max(1,height-top-3)
                offset = min(offset,max(0,len(notes)-visible))
                for j, entry in enumerate(notes[offset:offset+visible] or ["No notes yet."]):
                    put(top+1+j, 2, entry)
            footer = "a activity · i invite · ? guide · q quit"
            if activity:
                footer = "a back · i invite · q quit"
            elif tasks and not guide and width >= 78:
                footer = "↑↓ tasks · PgUp/PgDn thread · " + footer
            if not local:
                put(height-2, 2, route_status.ljust(width-4), muted)
            put(height-1, 2, footer, bright)
            key = screen.getch()
            if key == ord("q"):
                break
            if key == ord("a"):
                activity = not activity
                scroll = 0
                next_sync = 0
            if activity and key == ord("\t"):
                choices = [None, *actors]
                actor = choices[(choices.index(actor)+1) % len(choices)] if actor in choices else None
                scroll = next_sync = 0
            if activity and key in (curses.KEY_UP, curses.KEY_DOWN):
                scroll = max(0, scroll + (1 if key == curses.KEY_DOWN else -1))
                continue
            if key == ord("?"):
                activity = False
                guide = not guide
            if key in (curses.KEY_UP,curses.KEY_DOWN):
                selected = max(0,selected + (1 if key == curses.KEY_DOWN else -1))
                offset = 0
            if key in (curses.KEY_NPAGE,curses.KEY_PPAGE):
                offset = max(0,offset + (5 if key == curses.KEY_NPAGE else -5))
            if key == ord("i"):
                invite()
                next_sync = 0
    with ThreadPoolExecutor(max_workers=1) as pool:
        curses.wrapper(draw)
