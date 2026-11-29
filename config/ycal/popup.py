#!/usr/bin/env python3
"""ycal: Google Calendar and Tasks popup for Sway and Waybar.

Runs as a daemon (ycal.service). toggle.sh sends SIGUSR1 to show or hide it.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

import argparse  # noqa: E402
import calendar  # noqa: E402
import datetime as dt  # noqa: E402
import signal  # noqa: E402
import threading  # noqa: E402
from ctypes import CDLL  # noqa: E402

# gtk4-layer-shell must be loaded before libwayland-client, i.e. before Gtk.
for _lib in ("libgtk4-layer-shell.so.0", "libgtk4-layer-shell.so"):
    try:
        CDLL(_lib)
        break
    except OSError:
        pass

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Gtk4LayerShell", "1.0")
from gi.repository import Gdk, GLib, Gtk, Gtk4LayerShell, Pango  # noqa: E402

try:
    gi.require_version("GLibUnix", "2.0")
    from gi.repository import GLibUnix  # noqa: E402
    _signal_add = GLibUnix.signal_add
except (ValueError, ImportError):
    _signal_add = GLib.unix_signal_add

import gcal  # noqa: E402
import theme  # noqa: E402

SYNC_INTERVAL_SEC = 15 * 60
PANEL_W, PANEL_H = 300, 330
PID_FILE = os.path.join(gcal.CACHE_DIR, "ycal.pid")

ICON_PREV, ICON_NEXT = "\uf053", "\uf054"
ICON_TODAY, ICON_SYNC, ICON_CHECK = "\uf133", "\uf021", "\uf00c"


def label(text="", *classes, xalign=0.0, wrap=False, ellipsize=False, selectable=False, hexpand=False):
    """Plain-text label. Never uses Pango markup."""
    lbl = Gtk.Label()
    lbl.set_use_markup(False)
    lbl.set_text(text)
    lbl.set_xalign(xalign)
    lbl.set_hexpand(hexpand)
    if wrap:
        lbl.set_wrap(True)
        lbl.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
        lbl.set_max_width_chars(34)
    if ellipsize:
        lbl.set_ellipsize(Pango.EllipsizeMode.END)
        lbl.set_max_width_chars(1)
    lbl.set_selectable(selectable)
    for c in classes:
        lbl.add_css_class(c)
    return lbl


def button(text, *classes, tooltip=None, on_click=None):
    btn = Gtk.Button()
    btn.set_child(label(text, xalign=0.5))
    btn.set_focus_on_click(False)
    for c in classes:
        btn.add_css_class(c)
    if tooltip:
        btn.set_tooltip_text(tooltip)
    if on_click:
        btn.connect("clicked", lambda *_: on_click())
    return btn


def swatch(*classes, w=6, h=6):
    box = Gtk.Box(valign=Gtk.Align.CENTER)
    box.set_size_request(w, h)
    for c in classes:
        box.add_css_class(c)
    return box


def clear(box):
    while (child := box.get_first_child()) is not None:
        box.remove(child)


def init_layer(win, cls, layer, keyboard):
    # GTK adds .background to every window and user themes paint it opaque.
    win.remove_css_class("background")
    win.add_css_class(cls)
    win.set_decorated(False)
    Gtk4LayerShell.init_for_window(win)
    Gtk4LayerShell.set_namespace(win, cls)
    Gtk4LayerShell.set_layer(win, layer)
    # 0 keeps the window out of Waybar's exclusive zone, so the bar stays clickable.
    Gtk4LayerShell.set_exclusive_zone(win, 0)
    Gtk4LayerShell.set_keyboard_mode(win, keyboard)


class Shield(Gtk.Window):
    """Transparent full-screen layer that closes the popup on an outside click."""

    def __init__(self, app, on_click):
        super().__init__(application=app)
        init_layer(self, "ycal-shield", Gtk4LayerShell.Layer.TOP, Gtk4LayerShell.KeyboardMode.NONE)
        for edge in (Gtk4LayerShell.Edge.TOP, Gtk4LayerShell.Edge.BOTTOM,
                     Gtk4LayerShell.Edge.LEFT, Gtk4LayerShell.Edge.RIGHT):
            Gtk4LayerShell.set_anchor(self, edge, True)
        area = Gtk.Box(hexpand=True, vexpand=True)
        click = Gtk.GestureClick(button=0)
        click.connect("pressed", lambda *_: on_click())
        area.add_controller(click)
        self.set_child(area)


class Popup(Gtk.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app)
        self.today = dt.date.today()
        self.year, self.month = self.today.year, self.today.month
        self.selected = self.today
        self.cache = gcal.empty_cache()
        self.by_day = {}
        self._sync_lock = threading.Lock()
        self._day_buttons = {}
        self._detail_item = None
        self.shield = Shield(app, self.hide_popup)

        # Exclusive keyboard so Esc works without clicking first; released when hidden.
        init_layer(self, "ycal-popup", Gtk4LayerShell.Layer.OVERLAY, Gtk4LayerShell.KeyboardMode.EXCLUSIVE)
        Gtk4LayerShell.set_anchor(self, Gtk4LayerShell.Edge.TOP, True)
        Gtk4LayerShell.set_margin(self, Gtk4LayerShell.Edge.TOP, 4)
        self.set_resizable(False)
        self.connect("close-request", lambda *_: self.hide_popup() or True)

        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self._on_key)
        self.add_controller(keys)

        self._build()
        self.load()

    # data

    def load(self):
        self.cache = gcal.load_cache()
        self.by_day = gcal.index_by_day(self.cache)

    def sync(self):
        if not self._sync_lock.acquire(blocking=False):
            return
        self._set_busy(True)

        def work():
            try:
                cache = gcal.run_sync()
            finally:
                self._sync_lock.release()
            GLib.idle_add(self._after_sync, cache)

        threading.Thread(target=work, daemon=True).start()

    def _after_sync(self, cache):
        self.cache = cache
        self.by_day = gcal.index_by_day(cache)
        self._set_busy(False)
        if self.get_visible():
            self.render()
        return False

    def _in_background(self, job, done):
        """Run job() in a thread, then done(error_or_None) on the main loop."""
        def work():
            try:
                job()
                err = None
            except Exception as exc:
                err = gcal.classify_error(exc)
            GLib.idle_add(lambda: done(err) and False)
        threading.Thread(target=work, daemon=True).start()

    # visibility

    def toggle(self):
        if self.get_visible():
            self.hide_popup()
        else:
            self.show_popup()
        return True

    def show_popup(self):
        self.today = dt.date.today()
        self.year, self.month = self.today.year, self.today.month
        self.selected = self.today
        self.load()
        self.stack.set_visible_child_name("day")
        self.render()
        self.shield.present()
        self.present()

    def hide_popup(self):
        self.shield.set_visible(False)
        self.set_visible(False)

    def _on_key(self, _ctrl, keyval, _code, _state):
        if keyval == Gdk.KEY_Escape:
            self.hide_popup()
            return True
        return False

    def open_link(self, url):
        if gcal.open_url(url):
            self.hide_popup()

    # layout

    def _build(self):
        card = Gtk.Box()
        card.add_css_class("ycal-card")
        self.set_child(card)

        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        left.set_size_request(224, -1)
        card.append(left)

        head = Gtk.Box(spacing=2)
        head.append(button(ICON_PREV, "ycal-icon", tooltip="Previous month", on_click=lambda: self.navigate(-1)))
        self.month_label = label("", "ycal-month", xalign=0.5, hexpand=True)
        head.append(self.month_label)
        head.append(button(ICON_NEXT, "ycal-icon", tooltip="Next month", on_click=lambda: self.navigate(1)))
        head.append(button(ICON_TODAY, "ycal-icon", tooltip="Today", on_click=self.go_today))
        self.sync_btn = button(ICON_SYNC, "ycal-icon", tooltip="Sync", on_click=self.sync)
        head.append(self.sync_btn)
        left.append(head)

        self.grid = Gtk.Grid(row_spacing=2, column_homogeneous=True)
        left.append(self.grid)
        left.append(Gtk.Box(vexpand=True))

        self.status_label = label("", "ycal-status", wrap=True)
        self.status_label.set_max_width_chars(28)
        left.append(self.status_label)
        self.action_btn = button("", "ycal-btn", "ycal-warn", on_click=self._on_action)
        self.action_btn.set_halign(Gtk.Align.START)
        left.append(self.action_btn)

        sep = Gtk.Separator(orientation=Gtk.Orientation.VERTICAL)
        sep.add_css_class("ycal-sep")
        card.append(sep)

        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, transition_duration=100,
                               hhomogeneous=True, vhomogeneous=True)
        self.stack.set_size_request(PANEL_W, PANEL_H)
        card.append(self.stack)

        day = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.day_heading = label("", "ycal-heading")
        day.append(self.day_heading)
        self.day_scroll, self.day_list = self._scroll_box(spacing=1)
        day.append(self.day_scroll)
        foot = Gtk.Box(spacing=6)
        foot.append(button("New event", "ycal-btn", on_click=self._add_event))
        foot.append(button("Open day", "ycal-btn", on_click=self._open_day))
        day.append(foot)
        self.stack.add_named(day, "day")

        det = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        top = Gtk.Box()
        top.append(button("Back", "ycal-btn", on_click=self.show_day_page))
        det.append(top)
        self.detail_scroll, self.detail_box = self._scroll_box(spacing=2)
        det.append(self.detail_scroll)
        self.stack.add_named(det, "detail")

        provider = Gtk.CssProvider()
        provider.load_from_string(theme.build_css())
        # Above USER priority so ~/.config/gtk-4.0/gtk.css cannot override ycal.
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_USER + 1)

    def _scroll_box(self, spacing):
        scroll = Gtk.ScrolledWindow(vexpand=True)
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=spacing)
        box.set_margin_end(6)
        scroll.set_child(box)
        return scroll, box

    # month

    def render(self):
        self.month_label.set_text(f"{gcal.MONTHS[self.month - 1]} {self.year}")
        self._build_grid()
        self._render_day()
        self._render_status()

    def _build_grid(self):
        clear(self.grid)
        self._day_buttons = {}
        for col, name in enumerate(gcal.WEEKDAYS):
            lbl = label(name, "ycal-weekday", xalign=0.5)
            if col >= 5:
                lbl.add_css_class("ycal-weekend")
            self.grid.attach(lbl, col, 0, 1, 1)

        first = dt.date(self.year, self.month, 1)
        start = first - dt.timedelta(days=first.weekday())
        weeks = -(-(first.weekday() + calendar.monthrange(self.year, self.month)[1]) // 7)
        for i in range(weeks * 7):
            date = start + dt.timedelta(days=i)
            items = self.by_day.get(date, [])
            has_event = any(it["kind"] == "event" for it in items)
            has_task = any(it["kind"] == "task" and not it["data"].get("done") for it in items)

            overlay = Gtk.Overlay()
            overlay.set_child(label(str(date.day), xalign=0.5))
            if has_event or has_task:
                marks = Gtk.Box(spacing=2, halign=Gtk.Align.CENTER, valign=Gtk.Align.END)
                marks.set_margin_bottom(2)
                w = 7 if has_event and has_task else 16
                if has_task:
                    marks.append(swatch("ycal-mark", "ycal-task", w=w, h=2))
                if has_event:
                    marks.append(swatch("ycal-mark", "ycal-event", w=w, h=2))
                overlay.add_overlay(marks)

            btn = Gtk.Button(child=overlay, focus_on_click=False)
            btn.add_css_class("ycal-day")
            for cond, cls in ((date.month != self.month, "ycal-other"), (date.weekday() >= 5, "ycal-weekend"),
                              (date == self.today, "ycal-today"), (date == self.selected, "ycal-selected")):
                if cond:
                    btn.add_css_class(cls)
            btn.connect("clicked", lambda _b, d=date: self.select_day(d))
            self._day_buttons[date] = btn
            self.grid.attach(btn, i % 7, i // 7 + 1, 1, 1)

    def select_day(self, date):
        if old := self._day_buttons.get(self.selected):
            old.remove_css_class("ycal-selected")
        self.selected = date
        if new := self._day_buttons.get(date):
            new.add_css_class("ycal-selected")
        if date.month != self.month:
            self.year, self.month = date.year, date.month
            self.render()
        else:
            self._render_day()
        self.show_day_page()

    def navigate(self, delta):
        m = self.month - 1 + delta
        self.year, self.month = self.year + m // 12, m % 12 + 1
        self.month_label.set_text(f"{gcal.MONTHS[self.month - 1]} {self.year}")
        self._build_grid()

    def go_today(self):
        self.today = dt.date.today()
        self.year, self.month = self.today.year, self.today.month
        self.selected = self.today
        self.render()
        self.show_day_page()

    # day list

    def show_day_page(self):
        self._detail_item = None
        self.stack.set_visible_child_name("day")

    def _render_day(self):
        d = self.selected
        name = "Today" if d == self.today else gcal.WEEKDAYS_FULL[d.weekday()]
        self.day_heading.set_text(f"{name}, {d.day} {gcal.MONTHS_SHORT[d.month - 1]} {d.year}")
        clear(self.day_list)
        items = self.by_day.get(d, [])
        if not items:
            self.day_list.append(label("No events", "ycal-dim"))
        for it in items:
            self.day_list.append(self._event_row(it["data"], d) if it["kind"] == "event"
                                 else self._task_row(it["data"]))
        self.day_scroll.get_vadjustment().set_value(0)

    def _row_button(self, kind, time_text, title, dim=False):
        box = Gtk.Box(spacing=8)
        box.append(swatch("ycal-dot", kind))
        t = label(time_text, "ycal-time")
        t.set_width_chars(11)
        box.append(t)
        box.append(label(title, *(["ycal-done-title"] if dim else []), ellipsize=True, hexpand=True))
        btn = Gtk.Button(child=box, focus_on_click=False, hexpand=True, tooltip_text=title)
        btn.add_css_class("ycal-row")
        return btn

    def _event_row(self, ev, day):
        btn = self._row_button("ycal-event", gcal.time_label(ev, day), ev["title"])
        btn.connect("clicked", lambda *_: self.show_event(ev))
        return btn

    def _task_row(self, task):
        done = task.get("done")
        btn = self._row_button("ycal-done" if done else "ycal-task", "task", task["title"], dim=done)
        btn.connect("clicked", lambda *_: self.show_task(task))
        row = Gtk.Box(spacing=4)
        row.append(btn)
        row.append(self._check_button(task))
        return row

    def _check_button(self, task):
        done = task.get("done")
        chk = button(ICON_CHECK, "ycal-check", tooltip="Mark as not done" if done else "Mark as done")
        chk.set_valign(Gtk.Align.CENTER)
        if done:
            chk.add_css_class("ycal-checked")
        chk.connect("clicked", lambda b: self.toggle_task(task, b))
        return chk

    # details

    def _field(self, key, value, selectable=False):
        if value:
            self.detail_box.append(label(key, "ycal-key"))
            self.detail_box.append(label(value, wrap=True, selectable=selectable))

    def _link(self, text, url):
        if not (url := gcal.safe_url(url)):
            return
        btn = button(text, "ycal-link", tooltip=url, on_click=lambda: self.open_link(url))
        btn.get_child().set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        btn.get_child().set_xalign(0)
        self.detail_box.append(btn)

    def _start_detail(self, item):
        self._detail_item = item
        clear(self.detail_box)
        self.stack.set_visible_child_name("detail")
        self.detail_scroll.get_vadjustment().set_value(0)
        self.detail_box.append(label(item["title"], "ycal-title", wrap=True, selectable=True))

    def _footer_button(self, text, on_click):
        btn = button(text, "ycal-btn", on_click=on_click)
        btn.set_margin_top(8)
        btn.set_halign(Gtk.Align.START)
        self.detail_box.append(btn)

    def show_event(self, ev):
        self._start_detail(ev)
        self._field("Time", gcal.format_when(ev))
        self._field("Calendar", ev.get("calendar"))
        self._field("Location", ev.get("location"), selectable=True)
        if ev.get("meet_url"):
            self.detail_box.append(label("Meeting", "ycal-key"))
            self._link(ev["meet_url"], ev["meet_url"])
        self._field("Description", ev.get("description"), selectable=True)
        urls = [u for u in gcal.find_urls(ev.get("description")) if u != ev.get("meet_url")]
        if urls:
            self.detail_box.append(label("Links", "ycal-key"))
            for u in urls:
                self._link(u, u)
        guests = ev.get("attendees") or []
        if guests:
            lines = []
            for a in guests:
                who = f"{a['name']} <{a['email']}>" if a["name"] and a["email"] else (a["name"] or a["email"])
                notes = [n for n in ("organizer" if a.get("organizer") else "",
                                     "optional" if a.get("optional") else "", a.get("status")) if n]
                lines.append(", ".join([who] + notes))
            self._field(f"Guests ({len(guests)})", "\n".join(lines), selectable=True)
        else:
            self._field("Organizer", ev.get("organizer"))
        if ev.get("html_link"):
            self._footer_button("Open in Google Calendar", lambda: self.open_link(ev["html_link"]))

    def show_task(self, task):
        self._start_detail(task)
        try:
            due = gcal.fmt_date(dt.date.fromisoformat(task["due"]))
        except (KeyError, ValueError):
            due = task.get("due", "")
        self._field("Due", due)
        self._field("List", task.get("list"))
        self._field("Notes", task.get("notes") or "None", selectable=True)
        for u in gcal.find_urls(task.get("notes")):
            self._link(u, u)
        row = Gtk.Box(spacing=8)
        row.set_margin_top(8)
        row.append(self._check_button(task))
        row.append(label("Done" if task.get("done") else "Not done", "ycal-small"))
        self.detail_box.append(row)
        if task.get("link"):
            self._footer_button("Open in Google Tasks", lambda: self.open_link(task["link"]))

    # actions

    def toggle_task(self, task, btn):
        new_done = not task.get("done")
        btn.set_sensitive(False)
        btn.add_css_class("ycal-busy")

        def done(err):
            if err:
                btn.remove_css_class("ycal-busy")
                btn.set_sensitive(True)
                self.cache["error"] = err.as_dict()
                self._render_status()
                return
            task["done"] = new_done
            self.by_day = gcal.index_by_day(self.cache)
            self._build_grid()
            self._render_day()
            if self._detail_item is task:
                self.show_task(task)
            self.sync()

        self._in_background(lambda: gcal.set_task_done(task, new_done), done)

    def _render_status(self):
        lbl = self.status_label
        lbl.remove_css_class("ycal-error")
        self.action_btn.set_visible(False)
        err = self.cache.get("error")
        if not os.path.exists(gcal.CREDENTIALS_FILE):
            lbl.add_css_class("ycal-error")
            lbl.set_text(f"Missing {gcal.short_path(gcal.CREDENTIALS_FILE)}")
            self._action("Google Cloud Console", "console")
        elif not os.path.exists(gcal.TOKEN_FILE):
            lbl.set_text("Not signed in.")
            self._action("Sign in", "login")
        elif err:
            lbl.add_css_class("ycal-error")
            lbl.set_text(err.get("message", "Sync failed.") + (f" ({err['at']})" if err.get("at") else ""))
            if err.get("kind") == "reauth":
                self._action("Sign in again", "login")
        else:
            synced = self.cache.get("synced_at")
            text = f"Synced {gcal.parse_dt(synced):%H:%M}" if synced else "Not synced yet"
            if warnings := self.cache.get("warnings"):
                lbl.add_css_class("ycal-error")
                text = "\n".join([text, *warnings[:3]])
            lbl.set_text(text)

    def _action(self, text, kind):
        self.action_btn.get_child().set_text(text)
        self.action_btn.set_sensitive(True)
        self.action_btn.set_visible(True)
        self._action_kind = kind

    def _on_action(self):
        if self._action_kind == "console":
            gcal.ensure_private_dirs()
            self.open_link("https://console.cloud.google.com/apis/credentials")
            return
        self.action_btn.set_sensitive(False)
        self.action_btn.get_child().set_text("Waiting for browser")

        def done(err):
            self.cache["error"] = err.as_dict() if err else None
            if err:
                self._render_status()
            else:
                self.sync()

        self._in_background(gcal.login, done)

    def _set_busy(self, busy):
        self.sync_btn.set_sensitive(not busy)
        (self.sync_btn.add_css_class if busy else self.sync_btn.remove_css_class)("ycal-busy")

    def _add_event(self):
        d = self.selected
        self.open_link("https://calendar.google.com/calendar/r/eventedit?dates="
                       f"{d:%Y%m%d}/{d + dt.timedelta(days=1):%Y%m%d}")

    def _open_day(self):
        d = self.selected
        self.open_link(f"https://calendar.google.com/calendar/r/day/{d.year}/{d.month}/{d.day}")


def main():
    parser = argparse.ArgumentParser(description="Google Calendar popup for Sway and Waybar")
    parser.add_argument("--show", action="store_true", help="show the popup on start")
    args = parser.parse_args()

    gcal.ensure_private_dirs()
    gcal.ensure_secret_perms()
    app = Gtk.Application(application_id="io.github.ycal")
    state = {}

    def on_activate(app):
        if "win" in state:
            return
        win = state["win"] = Popup(app)
        app.hold()
        gcal.write_private(PID_FILE, str(os.getpid()))
        _signal_add(GLib.PRIORITY_DEFAULT, signal.SIGUSR1, win.toggle)
        for sig in (signal.SIGTERM, signal.SIGINT):
            _signal_add(GLib.PRIORITY_DEFAULT, sig, lambda: app.quit() or False)
        win.sync()
        GLib.timeout_add_seconds(SYNC_INTERVAL_SEC, lambda: win.sync() or True)
        if args.show:
            win.show_popup()

    app.connect("activate", on_activate)
    try:
        return app.run(None)
    finally:
        try:
            with open(PID_FILE) as f:
                if f.read().strip() == str(os.getpid()):
                    os.remove(PID_FILE)
        except OSError:
            pass


if __name__ == "__main__":
    sys.exit(main())
