import argparse
import os
import re
import subprocess
import sys
import unicodedata
from pathlib import Path


STAMP = re.compile(r"screenshot-(\d{4}-\d\d-\d\d)-(\d\d)(\d\d)(\d\d)")


def normalize(text):
    return " ".join(unicodedata.normalize("NFC", text).replace("\x00", " ").split())


def load_docs(root):
    docs = []
    for txt in sorted(root.rglob("screenshot-*.txt"), reverse=True):
        png = txt.with_suffix(".png")
        if not png.is_file():
            continue
        try:
            body = normalize(txt.read_text(encoding="utf-8", errors="replace"))
        except (FileNotFoundError, PermissionError, IsADirectoryError):
            continue
        stamp = STAMP.match(png.stem)
        date = stamp.expand(r"\1 \2:\3:\4") if stamp else png.stem
        docs.append((png, date, body))
    return docs


def matches(docs, query):
    query = normalize(query)
    if not query:
        return
    pattern = re.compile(re.escape(query), re.IGNORECASE)
    for png, date, body in docs:
        if match := pattern.search(body):
            start, end = match.span()
            before = ("…" if start > 34 else "") + body[max(0, start - 34):start]
            after = body[end:end + 55] + ("…" if end + 55 < len(body) else "")
            yield png, date, (before, match[0], after)


def open_result(png):
    if not png.is_file():
        return
    try:
        with png.with_suffix(".txt").open("rb") as text:
            subprocess.run(["wl-copy"], stdin=text, check=False)
    except OSError as exc:
        print(f"recall: clipboard: {exc}", file=sys.stderr)
    subprocess.run(["xdg-open", str(png)], check=False)


def popup(docs):
    import gi

    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    gi.require_version("GtkLayerShell", "0.1")
    from gi.repository import Gdk, GLib, Gtk, GtkLayerShell as Layer, Pango

    win = Gtk.Window(title="recall", decorated=False, resizable=False)
    win.set_name("recall")
    screen = win.get_screen()
    if visual := screen.get_rgba_visual():
        win.set_visual(visual)
    css = Gtk.CssProvider()
    css.load_from_path(str(Path(__file__).with_suffix(".css")))
    Gtk.StyleContext.add_provider_for_screen(screen, css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    display = win.get_display()
    area = (display.get_primary_monitor() or display.get_monitor(0)).get_workarea()
    if Layer.is_supported():
        Layer.init_for_window(win)
        Layer.set_namespace(win, "ssearch")
        Layer.set_layer(win, Layer.Layer.OVERLAY)
        Layer.set_keyboard_mode(win, Layer.KeyboardMode.EXCLUSIVE)
        Layer.set_anchor(win, Layer.Edge.TOP, True)
        Layer.set_margin(win, Layer.Edge.TOP, 48)

    panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, margin=4)
    panel.set_name("recall-panel")
    panel.set_size_request(min(760, area.width - 32), -1)
    win.add(panel)
    entry = Gtk.Entry(placeholder_text="search screenshots", has_frame=False)
    panel.add(entry)

    store = Gtk.ListStore(str, str, str)
    view = Gtk.TreeView(model=store, headers_visible=False, enable_search=False)
    snippet = Gtk.CellRendererText(xpad=10, ypad=7, ellipsize=Pango.EllipsizeMode.END)
    column = Gtk.TreeViewColumn("", snippet, markup=1)
    column.set_sizing(Gtk.TreeViewColumnSizing.FIXED)
    column.set_expand(True)
    view.append_column(column)
    stamp = Gtk.CellRendererText(xpad=10, scale=0.9, foreground="#d4be98")
    view.append_column(Gtk.TreeViewColumn("", stamp, text=2))

    scroll = Gtk.ScrolledWindow()
    scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
    scroll.set_propagate_natural_height(True)
    scroll.set_max_content_height(min(256, area.height // 2))
    scroll.add(view)
    panel.add(scroll)
    message = Gtk.Label(xalign=0)
    panel.add(message)
    sel = view.get_selection()
    searchable = any(body for _, _, body in docs)
    chosen = None

    def update(*_):
        query = normalize(entry.get_text())
        store.clear()
        for png, date, parts in matches(docs, query):
            before, hit, after = map(GLib.markup_escape_text, parts)
            store.append([str(png), f'{before}<span foreground="#fabd2f">{hit}</span>{after}', date])
        size = len(store)
        scroll.set_visible(bool(size))
        message.set_visible(not size and (bool(query) or not searchable))
        if size:
            sel.select_path(0)
            view.scroll_to_cell(0)
        else:
            message.set_text("no matches" if searchable else "no indexed text")

    def choose(*_):
        nonlocal chosen
        _, it = sel.get_selected()
        if it is not None:
            chosen = Path(store[it][0])
            win.destroy()

    def key(_, event):
        if event.keyval == Gdk.KEY_Escape:
            win.destroy()
        elif event.keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            choose()
        elif entry.has_focus() and event.keyval in (Gdk.KEY_Up, Gdk.KEY_Down) and len(store):
            _, it = sel.get_selected()
            pos = store.get_path(it).get_indices()[0] if it is not None else 0
            pos = max(0, min(len(store) - 1, pos + (1 if event.keyval == Gdk.KEY_Down else -1)))
            sel.select_path(pos)
            view.scroll_to_cell(pos)
        else:
            return False
        return True

    def activate_row(_view, path, _column):
        sel.select_path(path)
        choose()

    entry.connect("changed", update)
    view.connect("row-activated", activate_row)
    win.connect("key-press-event", key)
    win.connect("destroy", lambda *_: Gtk.main_quit())
    win.show_all()
    update()
    entry.grab_focus()
    Gtk.main()
    if chosen:
        open_result(chosen)


def main():
    parser = argparse.ArgumentParser(description="search screenshot text")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--search", metavar="phrase")
    mode.add_argument("--list", action="store_true", help="list text previews")
    args = parser.parse_args()
    docs = load_docs(Path(os.environ["SCREENSHOT_DIR"]))
    if args.list:
        for png, date, body in docs:
            print(png, date, body[:120], sep="\t")
    elif args.search is not None:
        for png, date, parts in matches(docs, args.search):
            print(png, date, "".join(parts), sep="\t")
    else:
        popup(docs)


if __name__ == "__main__":
    main()
