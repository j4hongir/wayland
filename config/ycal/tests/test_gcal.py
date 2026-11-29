import datetime as dt
import os
import sys
import tempfile
import unittest
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import gcal  # noqa: E402

TASHKENT = ZoneInfo("Asia/Tashkent")
BERLIN = ZoneInfo("Europe/Berlin")
D = dt.date


def ev(start, end, all_day=False, title="x"):
    return {"title": title, "all_day": all_day, "start": start, "end": end}


class EventDays(unittest.TestCase):
    def test_all_day_end_is_exclusive(self):
        e = ev("2026-12-01", "2026-12-04", all_day=True)
        self.assertEqual(gcal.event_days(e), [D(2026, 12, 1), D(2026, 12, 2), D(2026, 12, 3)])

    def test_single_all_day(self):
        self.assertEqual(gcal.event_days(ev("2026-12-01", "2026-12-02", all_day=True)), [D(2026, 12, 1)])

    def test_timed_uses_local_zone(self):
        e = ev("2026-12-01T22:00:00Z", "2026-12-02T20:00:00Z")
        self.assertEqual(gcal.event_days(e, TASHKENT), [D(2026, 12, 2), D(2026, 12, 3)])
        self.assertEqual(gcal.event_days(e, BERLIN), [D(2026, 12, 1), D(2026, 12, 2)])

    def test_source_offset(self):
        e = ev("2026-12-01T23:30:00-05:00", "2026-12-02T00:30:00-05:00")
        self.assertEqual(gcal.event_days(e, TASHKENT), [D(2026, 12, 2)])

    def test_midnight_end_does_not_spill(self):
        e = ev("2026-12-01T22:00:00+05:00", "2026-12-02T00:00:00+05:00")
        self.assertEqual(gcal.event_days(e, TASHKENT), [D(2026, 12, 1)])

    def test_multi_day_timed(self):
        e = ev("2026-12-01T18:00:00+05:00", "2026-12-04T09:00:00+05:00")
        self.assertEqual(len(gcal.event_days(e, TASHKENT)), 4)

    def test_zero_length_and_inverted(self):
        e = ev("2026-12-01T10:00:00+05:00", "2026-12-01T10:00:00+05:00")
        self.assertEqual(gcal.event_days(e, TASHKENT), [D(2026, 12, 1)])
        self.assertEqual(gcal.event_days(ev("2026-12-05", "2026-12-05", all_day=True)), [D(2026, 12, 5)])

    def test_span_is_capped(self):
        e = ev("2020-01-01", "2030-01-01", all_day=True)
        self.assertEqual(len(gcal.event_days(e)), gcal.MAX_SPAN_DAYS + 1)


class Labels(unittest.TestCase):
    def test_multi_day_labels(self):
        e = ev("2026-12-01T22:00:00+05:00", "2026-12-03T02:00:00+05:00")
        self.assertEqual(gcal.time_label(e, D(2026, 12, 1), TASHKENT), "from 22:00")
        self.assertEqual(gcal.time_label(e, D(2026, 12, 2), TASHKENT), "all day")
        self.assertEqual(gcal.time_label(e, D(2026, 12, 3), TASHKENT), "until 02:00")

    def test_same_day_and_midnight(self):
        e = ev("2026-12-01T10:00:00+05:00", "2026-12-01T11:30:00+05:00")
        self.assertEqual(gcal.time_label(e, D(2026, 12, 1), TASHKENT), "10:00-11:30")
        e = ev("2026-12-01T22:00:00+05:00", "2026-12-02T00:00:00+05:00")
        self.assertEqual(gcal.time_label(e, D(2026, 12, 1), TASHKENT), "22:00-24:00")

    def test_format_when(self):
        self.assertEqual(gcal.format_when(ev("2026-12-01", "2026-12-04", all_day=True)),
                         "Tue 1 Dec - Thu 3 Dec 2026, all day")
        s = gcal.format_when(ev("2026-12-01T05:00:00Z", "2026-12-01T06:00:00Z"), TASHKENT)
        self.assertTrue(s.startswith("Tue 1 Dec 2026, 10:00 - 11:00"), s)


class Index(unittest.TestCase):
    def test_order_and_multi_day(self):
        cache = {
            "events": [
                ev("2026-12-01T15:00:00+05:00", "2026-12-01T16:00:00+05:00", title="late"),
                ev("2026-12-01T09:00:00+05:00", "2026-12-01T10:00:00+05:00", title="early"),
                ev("2026-11-30", "2026-12-03", all_day=True, title="conf"),
                ev("2026-11-30T23:00:00+05:00", "2026-12-01T01:00:00+05:00", title="night"),
                {"title": "broken", "all_day": False, "start": "garbage", "end": "x"},
            ],
            "tasks": [
                {"title": "done", "due": "2026-12-01", "done": True},
                {"title": "todo", "due": "2026-12-01", "done": False},
                {"title": "nodate", "due": None},
            ],
        }
        days = gcal.index_by_day(cache, TASHKENT)
        self.assertEqual([it["data"]["title"] for it in days[D(2026, 12, 1)]],
                         ["todo", "done", "conf", "night", "early", "late"])
        self.assertIn("conf", [it["data"]["title"] for it in days[D(2026, 12, 2)]])
        self.assertNotIn(D(2026, 12, 3), days)


class Html(unittest.TestCase):
    def test_tags_removed_links_kept(self):
        src = ('<p>Hello &amp; <b>bye</b></p><ul><li>one</li><li>two</li></ul>'
               '<a href="https://ex.com/doc">doc</a><br>'
               '<a href="https://ex.com/raw">https://ex.com/raw</a>'
               '<a href="javascript:alert(1)">evil</a><script>bad()</script>'
               '<a href="mailto:a@b.c">mail</a>')
        out = gcal.html_to_text(src)
        self.assertNotIn("<", out)
        self.assertNotIn("bad()", out)
        self.assertNotIn("javascript", out)
        self.assertIn("Hello & bye", out)
        self.assertIn("- one\n- two", out)
        self.assertIn("doc (https://ex.com/doc)", out)
        self.assertEqual(out.count("https://ex.com/raw"), 1)
        self.assertIn("mail (a@b.c)", out)

    def test_plain_text(self):
        self.assertEqual(gcal.html_to_text("a < b\n\n\n\nc"), "a < b\n\nc")
        self.assertEqual(gcal.html_to_text(None), "")

    def test_find_urls(self):
        text = "see https://a.com/x, and (https://b.com/y). javascript:alert(1) http://a.com/x"
        self.assertEqual(gcal.find_urls(text), ["https://a.com/x", "https://b.com/y", "http://a.com/x"])


class Urls(unittest.TestCase):
    def test_safe_url(self):
        self.assertEqual(gcal.safe_url("https://meet.google.com/abc"), "https://meet.google.com/abc")
        for bad in ("javascript:alert(1)", "file:///etc/passwd", "data:text/html,x", "https://",
                    "-oProxyCommand=x", "https://a.com/\nx", "https://a b.com", "", None, 42, "ftp://x.com"):
            self.assertIsNone(gcal.safe_url(bad), bad)


class FakeRequest:
    def __init__(self, result=None, exc=None):
        self.result, self.exc = result, exc

    def execute(self):
        if self.exc:
            raise self.exc
        return self.result


class FakeCollection:
    def __init__(self, pages, calls):
        self.pages, self.calls = pages, calls

    def list(self, **kw):
        self.calls.append(kw)
        key = kw.get("calendarId") or kw.get("tasklist")
        pages = self.pages[key] if isinstance(self.pages, dict) else self.pages
        if isinstance(pages, Exception):
            return FakeRequest(exc=pages)
        idx = int(kw.get("pageToken") or 0)
        resp = {"items": pages[idx]}
        if idx + 1 < len(pages):
            resp["nextPageToken"] = str(idx + 1)
        return FakeRequest(resp)


class FakeService:
    def __init__(self, **collections):
        self.calls = []
        for name, pages in collections.items():
            setattr(self, name, lambda p=pages: FakeCollection(p, self.calls))


class HttpErrorLike(Exception):
    def __init__(self, status):
        super().__init__(f"HttpError {status}")
        self.resp = type("R", (), {"status": status})()


def g_event(i, day, **extra):
    e = {"id": f"e{i}", "summary": f"event {i}",
         "start": {"dateTime": f"{day}T10:00:00+05:00"}, "end": {"dateTime": f"{day}T11:00:00+05:00"}}
    e.update(extra)
    return e


class Sync(unittest.TestCase):
    def services(self, events=None):
        cal = FakeService(
            calendarList=[[{"id": "c1", "summary": "Work"}], [{"id": "c2", "summary": "Home"}],
                          [{"id": "hid", "summary": "Hidden", "hidden": True}]],
            events=events or {
                "c1": [[g_event(1, "2026-12-01")], [g_event(2, "2026-12-02", status="cancelled")],
                       [g_event(3, "2026-12-03", description="<b>Note</b> <a href='https://x.io'>here</a>",
                                hangoutLink="https://meet.google.com/a", htmlLink="https://calendar.google.com/e",
                                location="Office",
                                attendees=[{"email": "a@x", "displayName": "A", "responseStatus": "accepted"},
                                           {"email": "room@x", "resource": True}])]],
                "c2": [[g_event(4, "2026-12-04")]],
            })
        tasks = FakeService(
            tasklists=[[{"id": "l1", "title": "Mine"}], [{"id": "l2", "title": "Other"}]],
            tasks={"l1": [[{"id": "t1", "title": "A", "due": "2026-12-01T00:00:00.000Z", "notes": "n"}],
                          [{"id": "t2", "title": "B", "due": "2026-12-02T00:00:00.000Z", "status": "completed"},
                           {"id": "t3", "title": "no due"}]],
                   "l2": [[{"id": "t4", "title": "C", "due": "2026-12-05T00:00:00.000Z", "deleted": True}]]})
        return cal, tasks

    def test_pagination_and_full_objects(self):
        cal, tasks = self.services()
        cache = gcal.fetch(cal, tasks, today=D(2026, 12, 1))
        self.assertEqual(sorted(e["id"] for e in cache["events"]), ["e1", "e3", "e4"])
        self.assertEqual([t["id"] for t in cache["tasks"]], ["t1", "t2"])
        self.assertTrue(cache["tasks"][1]["done"])
        self.assertEqual(cache["tasks"][0]["due"], "2026-12-01")
        e3 = next(e for e in cache["events"] if e["id"] == "e3")
        self.assertEqual(e3["description"], "Note here (https://x.io)")
        self.assertEqual(e3["meet_url"], "https://meet.google.com/a")
        self.assertEqual(e3["calendar"], "Work")
        self.assertEqual(e3["location"], "Office")
        self.assertEqual(len(e3["attendees"]), 1)
        self.assertEqual(e3["attendees"][0]["status"], "accepted")
        self.assertFalse(any(c.get("calendarId") == "hid" for c in cal.calls))
        self.assertTrue(any(c.get("pageToken") == "2" for c in cal.calls))
        self.assertTrue(any(c.get("pageToken") == "1" and c.get("tasklist") == "l1" for c in tasks.calls))
        self.assertEqual(cache["warnings"], [])

    def test_failing_calendar_is_a_warning(self):
        cal, tasks = self.services({"c1": HttpErrorLike(404), "c2": [[g_event(4, "2026-12-04")]]})
        cache = gcal.fetch(cal, tasks, today=D(2026, 12, 1))
        self.assertEqual([e["id"] for e in cache["events"]], ["e4"])
        self.assertEqual(len(cache["warnings"]), 1)
        self.assertIn("Work", cache["warnings"][0])

    def test_unsafe_links_dropped(self):
        e = gcal.normalize_event(g_event(9, "2026-12-01", hangoutLink="javascript:x", htmlLink="file:///x"),
                                 {"id": "c"})
        self.assertEqual((e["meet_url"], e["html_link"]), ("", ""))

    def test_run_sync_keeps_data_on_error(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "cache.json")
            ok = gcal.run_sync(self.services, cache_path=path)
            self.assertIsNone(ok["error"])
            self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)

            class RefreshError(Exception):
                pass

            def expired():
                raise RefreshError("invalid_grant: Token has been expired or revoked.")
            bad = gcal.run_sync(expired, cache_path=path)
            self.assertEqual(bad["error"]["kind"], "reauth")
            self.assertEqual(len(bad["events"]), len(ok["events"]))
            self.assertEqual(gcal.load_cache(path)["error"]["kind"], "reauth")

    def test_classify(self):
        self.assertEqual(gcal.classify_error(HttpErrorLike(401)).kind, "reauth")
        self.assertEqual(gcal.classify_error(HttpErrorLike(403)).kind, "api")
        self.assertEqual(gcal.classify_error(ConnectionRefusedError()).kind, "network")
        self.assertEqual(gcal.classify_error(ValueError("x")).kind, "other")

    def test_old_cache_format_ignored(self):
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            f.write('{"2026-12-01": ["old string event"]}')
        try:
            self.assertEqual(gcal.load_cache(f.name)["events"], [])
        finally:
            os.unlink(f.name)


if __name__ == "__main__":
    unittest.main()
