"""Google Calendar and Tasks sync, cache and date logic for ycal.

Everything coming from Google is untrusted: the UI renders it with
set_text only, and links are opened only after safe_url().
"""

import datetime as dt
import html
import json
import os
import re
import subprocess
import tempfile
import time
from html.parser import HTMLParser
from urllib.parse import urlsplit

CONFIG_DIR = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "waybar-ycal")
CACHE_DIR = os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "waybar-ycal")
CREDENTIALS_FILE = os.path.join(CONFIG_DIR, "credentials.json")
TOKEN_FILE = os.path.join(CACHE_DIR, "token.json")
CACHE_FILE = os.path.join(CACHE_DIR, "cache-v2.json")

SCOPES = [
    "https://www.googleapis.com/auth/calendar.readonly",
    "https://www.googleapis.com/auth/tasks",
]
CACHE_VERSION = 2
PAST_DAYS = 60
FUTURE_DAYS = 365
MAX_PAGES = 200
MAX_SPAN_DAYS = 400


def short_path(path):
    return path.replace(os.path.expanduser("~"), "~", 1)


class SyncError(Exception):
    """kind: reauth, auth, network, api or other."""

    def __init__(self, kind, message):
        super().__init__(message)
        self.kind = kind
        self.message = message

    def as_dict(self):
        return {"kind": self.kind, "message": self.message}


def classify_error(exc):
    if isinstance(exc, SyncError):
        return exc
    name = type(exc).__name__
    if "invalid_grant" in str(exc):
        return SyncError("reauth", "Google access expired or was revoked.")
    status = getattr(getattr(exc, "resp", None), "status", None) or getattr(exc, "status_code", None)
    try:
        status = int(status) if status is not None else None
    except (TypeError, ValueError):
        status = None
    if status == 401:
        return SyncError("reauth", "Google rejected the token.")
    if status == 403:
        return SyncError("api", "Access denied. Check that Calendar and Tasks APIs are enabled.")
    if status is not None:
        return SyncError("api", f"Google API error {status}.")
    if name in ("TransportError", "ServerNotFoundError", "ConnectionError", "Timeout") or isinstance(exc, OSError):
        return SyncError("network", "Cannot reach Google.")
    return SyncError("other", f"{name}: {str(exc)[:160]}")


# files

def ensure_private_dirs():
    for d in (CONFIG_DIR, CACHE_DIR):
        os.makedirs(d, mode=0o700, exist_ok=True)
        os.chmod(d, 0o700)


def ensure_secret_perms():
    for path in (CREDENTIALS_FILE, TOKEN_FILE):
        if os.path.exists(path):
            os.chmod(path, 0o600)


def write_private(path, data):
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".tmp-")
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(data)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass
        raise


def empty_cache():
    return {"version": CACHE_VERSION, "synced_at": None, "events": [], "tasks": [], "error": None, "warnings": []}


def load_cache(path=None):
    try:
        with open(path or CACHE_FILE) as f:
            data = json.load(f)
    except (OSError, ValueError):
        return empty_cache()
    if not isinstance(data, dict) or data.get("version") != CACHE_VERSION:
        return empty_cache()
    cache = empty_cache()
    cache.update(data)
    return cache


def save_cache(cache, path=None):
    write_private(path or CACHE_FILE, json.dumps(cache, ensure_ascii=False))


# html and links

_BLOCK_TAGS = {"p", "div", "tr", "table", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6",
               "blockquote", "pre", "section", "article", "header", "footer"}
_SKIP_TAGS = {"script", "style", "head", "title"}
_HTML_HINT = re.compile(r"<\s*/?\s*(a|br|p|div|span|b|i|u|ul|ol|li|strong|em|html|body|table|tr|td|font|h[1-6])\b[^>]*>", re.I)
_URL_RE = re.compile(r"https?://[^\s<>\"'`]+", re.I)


class _TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out = []
        self.skip = 0
        self.links = []

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag in _SKIP_TAGS:
            self.skip += 1
        elif tag == "br":
            self.out.append("\n")
        elif tag == "li":
            self._newline()
            self.out.append("- ")
        elif tag in _BLOCK_TAGS:
            self._newline()
        elif tag == "td":
            self.out.append(" ")
        elif tag == "a":
            self.links.append(((dict(attrs).get("href") or "").strip(), len(self.out)))

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag.lower() == "a":
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag in _SKIP_TAGS:
            self.skip = max(0, self.skip - 1)
        elif tag in _BLOCK_TAGS:
            self._newline()
        elif tag == "a" and self.links:
            href, start = self.links.pop()
            if not href or href.lower().startswith(("javascript:", "data:", "vbscript:")):
                return
            text = "".join(self.out[start:]).strip()
            target = href[7:] if href.lower().startswith("mailto:") else href
            if not text:
                self.out.append(target)
            elif target.rstrip("/") not in text:
                self.out.append(f" ({target})")

    def _newline(self):
        if self.out and not self.out[-1].endswith("\n"):
            self.out.append("\n")

    def handle_data(self, data):
        if not self.skip:
            self.out.append(data)


def html_to_text(value):
    """Google descriptions are often HTML: strip tags, keep link targets."""
    if not value:
        return ""
    if _HTML_HINT.search(value):
        parser = _TextExtractor()
        parser.feed(value)
        parser.close()
        text = "".join(parser.out)
    elif re.search(r"&(#\d+|#x[0-9a-f]+|[a-z]+);", value, re.I):
        text = html.unescape(value)
    else:
        text = value
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\xa0", " ")
    text = "\n".join(re.sub(r"[ \t]+", " ", line).strip() for line in text.split("\n"))
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def find_urls(text, limit=8):
    urls = []
    for m in _URL_RE.finditer(text or ""):
        url = m.group(0).rstrip(".,;:!?)]}")
        if url not in urls and safe_url(url):
            urls.append(url)
            if len(urls) >= limit:
                break
    return urls


def safe_url(url):
    """Return url if it is a plain http(s) URL, else None."""
    if not isinstance(url, str):
        return None
    url = url.strip()
    if not url or len(url) > 4096 or any(ord(ch) < 33 or ord(ch) == 127 for ch in url):
        return None
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    if parts.scheme.lower() not in ("http", "https") or not parts.netloc:
        return None
    return url


def open_url(url):
    url = safe_url(url)
    if not url:
        return False
    subprocess.Popen(["xdg-open", url], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True)
    return True


# dates

MONTHS = ["January", "February", "March", "April", "May", "June",
          "July", "August", "September", "October", "November", "December"]
MONTHS_SHORT = [m[:3] for m in MONTHS]
WEEKDAYS = ["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"]
WEEKDAYS_SHORT = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
WEEKDAYS_FULL = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def parse_dt(value, tz=None):
    """RFC 3339 string to an aware datetime in tz (None means the local zone)."""
    d = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    if d.tzinfo is None:
        d = d.replace(tzinfo=tz) if tz else d.astimezone()
    return d.astimezone(tz)


def _is_midnight(d):
    return d.hour == 0 and d.minute == 0 and d.second == 0 and d.microsecond == 0


def event_span(ev, tz=None):
    """First and last local day of an event, both inclusive."""
    if ev.get("all_day"):
        first = dt.date.fromisoformat(ev["start"])
        last = dt.date.fromisoformat(ev["end"]) - dt.timedelta(days=1)  # Google end date is exclusive
    else:
        s, e = parse_dt(ev["start"], tz), parse_dt(ev["end"], tz)
        first, last = s.date(), e.date()
        if e > s and _is_midnight(e):
            last -= dt.timedelta(days=1)
    last = max(last, first)
    return first, min(last, first + dt.timedelta(days=MAX_SPAN_DAYS))


def event_days(ev, tz=None):
    first, last = event_span(ev, tz)
    return [first + dt.timedelta(days=i) for i in range((last - first).days + 1)]


def _end_text(s, e):
    return "24:00" if _is_midnight(e) and e.date() != s.date() else e.strftime("%H:%M")


def time_label(ev, day, tz=None):
    if ev.get("all_day"):
        return "all day"
    s, e = parse_dt(ev["start"], tz), parse_dt(ev["end"], tz)
    first, last = event_span(ev, tz)
    if first == last == day:
        return s.strftime("%H:%M") if e <= s else f"{s:%H:%M}-{_end_text(s, e)}"
    if day == first:
        return f"from {s:%H:%M}"
    if day == last:
        return f"until {_end_text(s, e)}"
    return "all day"


def day_sort_key(item, day, tz=None):
    """Tasks first, then all-day events, then timed events by start."""
    data = item["data"]
    title = data.get("title", "")
    if item["kind"] == "task":
        return (0, int(bool(data.get("done"))), "", title)
    if data.get("all_day"):
        return (1, 0, "", title)
    first, last = event_span(data, tz)
    if day == first:
        return (2, 0, parse_dt(data["start"], tz).strftime("%H:%M"), title)
    if day == last:
        return (2, 0, "00:00", title)
    return (1, 0, "", title)


def index_by_day(cache, tz=None):
    days = {}
    for ev in cache.get("events", []):
        try:
            for d in event_days(ev, tz):
                days.setdefault(d, []).append({"kind": "event", "data": ev})
        except (KeyError, ValueError, TypeError):
            continue
    for task in cache.get("tasks", []):
        try:
            d = dt.date.fromisoformat(task["due"])
        except (KeyError, ValueError, TypeError):
            continue
        days.setdefault(d, []).append({"kind": "task", "data": task})
    for d, items in days.items():
        items.sort(key=lambda it, d=d: day_sort_key(it, d, tz))
    return days


def fmt_date(d, year=True):
    s = f"{WEEKDAYS_SHORT[d.weekday()]} {d.day} {MONTHS_SHORT[d.month - 1]}"
    return f"{s} {d.year}" if year else s


def format_when(ev, tz=None):
    first, last = event_span(ev, tz)
    if ev.get("all_day"):
        if first == last:
            return f"{fmt_date(first)}, all day"
        return f"{fmt_date(first, year=first.year != last.year)} - {fmt_date(last)}, all day"
    s, e = parse_dt(ev["start"], tz), parse_dt(ev["end"], tz)
    zone = s.strftime("%Z") or s.strftime("%z")
    if first == last:
        return f"{fmt_date(first)}, {s:%H:%M} - {_end_text(s, e)} ({zone})"
    return f"{fmt_date(s.date())} {s:%H:%M} - {fmt_date(e.date())} {e:%H:%M} ({zone})"


# google objects

_RSVP = {"accepted": "accepted", "declined": "declined", "tentative": "maybe", "needsAction": "no reply"}


def _str(v, limit=20000):
    return v[:limit] if isinstance(v, str) else ""


def normalize_event(item, cal):
    start, end = item.get("start") or {}, item.get("end") or {}
    s = start.get("dateTime") or start.get("date")
    if not s:
        return None
    meet = item.get("hangoutLink") or ""
    for ep in (item.get("conferenceData") or {}).get("entryPoints") or []:
        if ep.get("entryPointType") == "video" and ep.get("uri"):
            meet = meet or ep["uri"]
    attendees = [{
        "name": _str(a.get("displayName"), 200),
        "email": _str(a.get("email"), 200),
        "status": _RSVP.get(a.get("responseStatus"), ""),
        "organizer": bool(a.get("organizer")),
        "optional": bool(a.get("optional")),
    } for a in item.get("attendees") or [] if not a.get("resource")]
    org = item.get("organizer") or {}
    return {
        "id": _str(item.get("id"), 300),
        "calendar_id": _str(cal.get("id"), 300),
        "calendar": _str(cal.get("summaryOverride") or cal.get("summary"), 200),
        "title": _str(item.get("summary"), 500) or "(no title)",
        "all_day": "dateTime" not in start,
        "start": s,
        "end": end.get("dateTime") or end.get("date") or s,
        "location": _str(item.get("location"), 1000),
        "description": html_to_text(_str(item.get("description"))),
        "attendees": attendees,
        "organizer": _str(org.get("displayName") or org.get("email"), 200),
        "meet_url": safe_url(meet) or "",
        "html_link": safe_url(item.get("htmlLink")) or "",
        "status": _str(item.get("status"), 30),
    }


def normalize_task(task, tasklist):
    due = task.get("due")
    if not due or task.get("deleted"):
        return None
    return {
        "id": _str(task.get("id"), 300),
        "list_id": _str(tasklist.get("id"), 300),
        "list": _str(tasklist.get("title"), 200),
        "title": _str(task.get("title"), 500) or "(no title)",
        "notes": _str(task.get("notes")),
        "due": due[:10],  # Tasks API stores a date only; the time part is always 00:00Z
        "done": task.get("status") == "completed",
        "completed": _str(task.get("completed"), 40),
        "link": safe_url(task.get("webViewLink")) or "",
    }


# google api

def fetch_all(method, **kwargs):
    items, token = [], None
    for _ in range(MAX_PAGES):
        params = dict(kwargs, pageToken=token) if token else kwargs
        resp = method(**params).execute()
        items.extend(resp.get("items") or [])
        token = resp.get("nextPageToken")
        if not token:
            return items
    raise SyncError("api", "Too many result pages.")


def get_credentials():
    """Load and refresh the stored token. Never opens a browser."""
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials

    if not os.path.exists(CREDENTIALS_FILE):
        raise SyncError("auth", f"Missing {short_path(CREDENTIALS_FILE)}")
    if not os.path.exists(TOKEN_FILE):
        raise SyncError("auth", "Not signed in.")
    try:
        creds = Credentials.from_authorized_user_file(TOKEN_FILE, SCOPES)
    except (ValueError, KeyError, OSError):
        raise SyncError("reauth", "Stored token is unreadable.")
    if not creds.valid:
        if not creds.refresh_token:
            raise SyncError("reauth", "Stored token cannot be refreshed.")
        try:
            creds.refresh(Request())
        except Exception as exc:
            raise classify_error(exc)
        write_private(TOKEN_FILE, creds.to_json())
    return creds


def login(timeout=300):
    from google_auth_oauthlib.flow import InstalledAppFlow

    if not os.path.exists(CREDENTIALS_FILE):
        raise SyncError("auth", f"Missing {short_path(CREDENTIALS_FILE)}")
    flow = InstalledAppFlow.from_client_secrets_file(CREDENTIALS_FILE, SCOPES)
    creds = flow.run_local_server(port=0, open_browser=True, timeout_seconds=timeout)
    if creds is None:
        raise SyncError("auth", "Sign-in timed out.")
    write_private(TOKEN_FILE, creds.to_json())
    return creds


def build_services(creds):
    from googleapiclient.discovery import build
    return (build("calendar", "v3", credentials=creds, cache_discovery=False),
            build("tasks", "v1", credentials=creds, cache_discovery=False))


def _fetch_each(parents, list_items, label, warnings):
    """Run list_items(parent) for every parent; per-parent API errors become warnings."""
    for parent in parents:
        try:
            yield parent, list_items(parent)
        except Exception as exc:
            err = classify_error(exc)
            if err.kind in ("reauth", "network"):
                raise err
            warnings.append(f"{label} {_str(parent.get('summary') or parent.get('title'), 80)}: {err.message}")


def fetch(cal_service, tasks_service, today=None):
    today = today or dt.date.today()
    time_min = dt.datetime.combine(today - dt.timedelta(days=PAST_DAYS), dt.time()).astimezone().isoformat()
    time_max = dt.datetime.combine(today + dt.timedelta(days=FUTURE_DAYS), dt.time()).astimezone().isoformat()
    warnings, events, tasks = [], [], []

    calendars = [c for c in fetch_all(cal_service.calendarList().list, maxResults=250)
                 if not c.get("hidden") and not c.get("deleted")]
    list_events = lambda cal: fetch_all(cal_service.events().list, calendarId=cal["id"],  # noqa: E731
                                        timeMin=time_min, timeMax=time_max, singleEvents=True, maxResults=2500)
    for cal, items in _fetch_each(calendars, list_events, "Calendar", warnings):
        events.extend(ev for item in items if item.get("status") != "cancelled"
                      if (ev := normalize_event(item, cal)))

    tasklists = fetch_all(tasks_service.tasklists().list, maxResults=100)
    list_tasks = lambda tl: fetch_all(tasks_service.tasks().list, tasklist=tl["id"],  # noqa: E731
                                      showCompleted=True, showHidden=True, maxResults=100)
    for tl, items in _fetch_each(tasklists, list_tasks, "Task list", warnings):
        tasks.extend(t for item in items if (t := normalize_task(item, tl)))

    cache = empty_cache()
    cache.update(events=events, tasks=tasks, warnings=warnings,
                 synced_at=dt.datetime.now().astimezone().isoformat(timespec="seconds"))
    return cache


def run_sync(services_factory=None, cache_path=None):
    """Sync and write the cache. On failure keep the previous data and record the error."""
    try:
        cal, tasks = services_factory() if services_factory else build_services(get_credentials())
        cache = fetch(cal, tasks)
    except Exception as exc:
        cache = load_cache(cache_path)
        cache["error"] = classify_error(exc).as_dict()
        cache["error"]["at"] = time.strftime("%H:%M")
    try:
        save_cache(cache, cache_path)
    except OSError as exc:
        cache["error"] = {"kind": "other", "message": f"Cannot write cache: {exc.strerror}"}
    return cache


def set_task_done(task, done, services_factory=None):
    _, tasks = services_factory() if services_factory else build_services(get_credentials())
    body = {"status": "completed" if done else "needsAction"}
    if not done:
        body["completed"] = None
    tasks.tasks().patch(tasklist=task["list_id"], task=task["id"], body=body).execute()
