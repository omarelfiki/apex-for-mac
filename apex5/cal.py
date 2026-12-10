"""Upcoming events from macOS Calendar (every account added to Calendar.app).

Uses EventKit, which macOS only allows from an app whose Info.plist declares
NSCalendarsFullAccessUsageDescription.
"""

import logging
import threading
import time

from EventKit import (EKAuthorizationStatusFullAccess, EKEntityTypeEvent, EKEventStatusCanceled,
                      EKEventStore, EKParticipantStatusDeclined)
from Foundation import NSDate

log = logging.getLogger("apex5.calendar")

LOOKAHEAD = 2 * 24 * 3600


class Calendar:
    def __init__(self):
        self.store = EKEventStore.alloc().init()
        self.events = []      # sorted list of dicts, see _to_dict
        self.status = "unknown"

    def authorized(self):
        return (EKEventStore.authorizationStatusForEntityType_(EKEntityTypeEvent)
                == EKAuthorizationStatusFullAccess)

    def request_access(self):
        """Show the macOS permission dialog (once). Non-blocking."""
        def done(granted, error):
            log.info("calendar access granted=%s error=%s", granted, error)
            if granted:
                self.store = EKEventStore.alloc().init()  # fresh store sees the new grant
                self.refresh()
        self.store.requestFullAccessToEventsWithCompletion_(done)

    def refresh(self):
        if not self.authorized():
            self.status = "no access"
            self.events = []
            return
        now = time.time()
        start = NSDate.dateWithTimeIntervalSince1970_(now - 12 * 3600)
        end = NSDate.dateWithTimeIntervalSince1970_(now + LOOKAHEAD)
        pred = self.store.predicateForEventsWithStartDate_endDate_calendars_(start, end, None)
        found = []
        for ev in self.store.eventsMatchingPredicate_(pred) or []:
            if ev.status() == EKEventStatusCanceled or _declined(ev):
                continue
            found.append(_to_dict(ev))
        found.sort(key=lambda e: e["start"])
        if len(found) != len(self.events):
            log.info("calendar: %d events in the next 48h", len(found))
        self.events = found
        self.status = "ok"

    def start_polling(self, every=60):
        def loop():
            while True:
                try:
                    self.refresh()
                except Exception:
                    log.exception("calendar refresh failed")
                time.sleep(every)
        threading.Thread(target=loop, daemon=True).start()


def _declined(ev):
    for a in ev.attendees() or []:
        if a.isCurrentUser() and a.participantStatus() == EKParticipantStatusDeclined:
            return True
    return False


def _to_dict(ev):
    return {
        "title": ev.title() or "(no title)",
        "start": ev.startDate().timeIntervalSince1970(),
        "end": ev.endDate().timeIntervalSince1970(),
        "all_day": bool(ev.isAllDay()),
        "location": ev.location() or "",
        "calendar": ev.calendar().title() if ev.calendar() else "",
    }


# --- picking what to show (pure functions, easy to test) ----------------------

SOON = 15 * 60


def next_event(events, now):
    """What the 'Next event' screen shows: (event, 'upcoming'|'ongoing') or (None, None).

    A meeting starting within 15 min wins over one already running;
    otherwise the running one is shown until it ends. All-day events only
    show when there is nothing timed.
    """
    timed = [e for e in events if not e["all_day"]]
    upcoming = next((e for e in timed if e["start"] > now), None)
    ongoing = next((e for e in timed if e["start"] <= now < e["end"]), None)
    if upcoming and (upcoming["start"] - now <= SOON or not ongoing):
        return upcoming, "upcoming"
    if ongoing:
        return ongoing, "ongoing"
    all_day = next((e for e in events if e["all_day"] and e["end"] > now), None)
    return (all_day, "allday") if all_day else (None, None)


def alert_event(events, now, lead=5 * 60, after=60):
    """A timed event starting within `lead` seconds (or started < `after` ago)."""
    for e in events:
        if not e["all_day"] and -after <= e["start"] - now <= lead:
            return e
    return None


def event_key(e):
    return f'{e["title"]}@{int(e["start"])}'


def when_text(e, kind, now):
    if kind == "ongoing":
        return "now · until " + time.strftime("%H:%M", time.localtime(e["end"]))
    if kind == "allday":
        return "all day"
    secs = e["start"] - now
    if secs < 60:
        return "starting now"
    if secs < 3600:
        return f"in {int(-(-secs // 60))} min"
    start = time.localtime(e["start"])
    today = time.localtime(now)
    hm = time.strftime("%H:%M", start)
    if start.tm_yday == today.tm_yday and start.tm_year == today.tm_year:
        return f"at {hm}"
    if (e["start"] - now) < 2 * 24 * 3600 and (start.tm_yday - today.tm_yday) % 366 == 1:
        return f"tomorrow {hm}"
    return time.strftime("%a %H:%M", start)
