"""Drive Cleaner for Fenn: the tile cleans C: or D: in one click."""
import ctypes
import json
import os
import shutil
import sys
import threading
import time

import cleaner

DATA = os.environ.get("FENN_DATA_DIR") or "."
SETTINGS = os.path.join(DATA, "settings.json")
out_lock, busy = threading.Lock(), threading.Lock()
size = "wide"
drives = [d for d in ("C:", "D:") if ctypes.windll.kernel32.GetDriveTypeW(d + "\\") == 3]
state = {d: {"status": "Not checked yet", "found": None, "cats": [], "working": False}
         for d in drives}
scanned = 0.0
update_note = ""

try:
    with open(SETTINGS, encoding="utf-8") as f:
        empty_bin = json.load(f).get("empty_bin") is True
except (OSError, ValueError, AttributeError):
    empty_bin = False


def send(msg):
    with out_lock:
        sys.stdout.write(json.dumps(msg) + "\n")
        sys.stdout.flush()


def human(n):
    for unit, div in (("GB", 1 << 30), ("MB", 1 << 20)):
        if n >= div:
            return f"{n / div:.1f} {unit}" if unit == "GB" else f"{n / div:.0f} {unit}"
    return "0 MB" if n < 1 << 10 else "<1 MB"


def text(t, **kw):
    return {"type": "text", "text": t, **kw}


def col(children, **kw):
    return {"type": "column", "children": children, **kw}


def row(children, **kw):
    return {"type": "row", "align": "center", "children": children, **kw}


def free(d):
    try:
        return shutil.disk_usage(d + "\\").free
    except OSError:
        return 0


def draw():
    working = next((d for d in drives if state[d]["working"]), None)
    if size == "small":
        tile = {"type": "icon", "icon": "broom", "size": 24,
                "color": "accent" if working else "text", "tooltip": "Drive Cleaner"}
    elif working:
        tile = row([{"type": "icon", "icon": "broom", "size": 20, "color": "accent"},
                    text(f"{working} {state[working]['status']}", size="small")], gap=6)
    else:
        buttons = row([{"type": "button", "id": "clean:" + d, "label": d,
                        "tooltip": f"Clean {d} now. {state[d]['status']}"} for d in drives], gap=4)
        tile = row([{"type": "icon", "icon": "broom", "size": 16}, buttons], gap=4) \
            if size == "wide" else col(
            [text("Clean", size="title")] +
            [text(f"{d} {human(free(d))} free", size="small", color="dim") for d in drives] +
            [buttons], gap=4)
    send({"type": "tile", "view": tile})
    send({"type": "active", "active": bool(working)})

    cards = []
    for d in drives:
        s = state[d]
        lines = [row([text(d, size="title"), text(human(free(d)) + " free", color="dim")], gap=8),
                 text(s["status"], size="small", color="accent", wrap=True)]
        lines += [row([text(n, size="small"), {"type": "spacer"},
                       text(human(b), size="small", color="dim")]) for n, b in s["cats"]]
        lines.append({"type": "button", "id": "clean:" + d, "icon": "broom",
                      "label": "Working…" if s["working"] else f"Clean {d}",
                      "primary": True, "width": 0})
        cards.append({"type": "card", "padding": 12, "gap": 6, "children": lines})
    extra = [{"type": "toggle", "id": "bin", "value": empty_bin,
              "label": "Also empty the drive's Recycle Bin (can't be undone)"}]
    if "C:" in drives:
        extra.append(row([{"type": "button", "id": "update", "icon": "shield-check",
                           "label": "Clear Windows Update downloads"},
                          text(update_note or "Asks for administrator permission",
                               size="small", color="dim")], gap=8))
    send({"type": "page", "view": col(
        [{"type": "grid", "columns": max(1, len(cards)), "gap": 10, "children": cards}] + extra,
        gap=10, scroll=True),
        "actions": [{"id": "rescan", "icon": "arrows-clockwise", "tooltip": "Check again"}]})


def scan(d):
    s = state[d]
    s["status"] = "Checking…"
    draw()
    cats = [(n, sum(b for _, b in items)) for n, items in cleaner.categories(d)]
    if empty_bin:
        cats.append(("Recycle Bin", cleaner.bin_size(d)))
    s["cats"] = [(n, b) for n, b in cats if b]
    s["found"] = sum(b for _, b in cats)
    s["status"] = f"{human(s['found'])} can be cleaned" if s["found"] else "Nothing to clean"


def do_scan():
    global scanned
    for d in drives:
        scan(d)
    scanned = time.time()


def do_clean(d):
    s = state[d]
    s["working"], s["status"] = True, "Cleaning…"
    with_bin = empty_bin
    draw()
    try:
        freed = skipped = 0
        for _, items in cleaner.categories(d):  # looked up afresh, never from an old scan
            for path, _size in items:
                b, skip = cleaner.remove(path)
                freed += b
                skipped += skip
        if with_bin:
            freed += cleaner.empty_bin(d)
        scan(d)
        s["status"] = f"Freed {human(freed)}" + (f", {skipped} in use" if skipped else "")
        send({"type": "log", "level": "info", "message": f"{d} {s['status']}"})
    finally:
        s["working"] = False


def do_update():
    global update_note
    update_note = "Waiting for permission…"
    draw()
    before = free("C:")
    result = cleaner.clear_windows_update()
    update_note = {"ok": f"Done, freed {human(max(0, free('C:') - before))}",
                   "busy": "An update is installing. Try later.",
                   "cancelled": "Cancelled"}[result]


def start(job, *args):
    """One job at a time; clicks during a job are ignored."""
    if not busy.acquire(blocking=False):
        return

    def work():
        try:
            job(*args)
        except Exception as e:  # keep the plugin alive and say what happened
            for s in state.values():
                if s["status"].endswith("…"):
                    s["status"] = "Failed, see Fenn's log"
            print(f"{job.__name__}: {e!r}", file=sys.stderr, flush=True)
        finally:
            busy.release()
            draw()
    threading.Thread(target=work, daemon=True).start()


def on_event(m):
    global empty_bin
    i, kind = m.get("id", ""), m.get("kind")
    if i == "bin" and kind == "change":
        empty_bin = m.get("value") is True
        os.makedirs(DATA, exist_ok=True)
        with open(SETTINGS, "w", encoding="utf-8") as f:
            json.dump({"empty_bin": empty_bin}, f)
        draw()
        start(do_scan)
    elif kind != "click":
        return
    elif i == "rescan":
        start(do_scan)
    elif i == "update":
        start(do_update)
    elif i.startswith("clean:") and i[6:] in drives:
        start(do_clean, i[6:])


def main():
    global size
    draw()
    for line in sys.stdin:
        try:
            m = json.loads(line)
        except ValueError:
            continue
        t = m.get("type")
        if t == "event":
            on_event(m)
        elif t == "layout" and m.get("target") == "tile":
            size = m.get("size", size)
            draw()
        elif t == "page_open" and time.time() - scanned > 600:
            start(do_scan)
        elif t == "shutdown":
            break


if __name__ == "__main__":
    main()
