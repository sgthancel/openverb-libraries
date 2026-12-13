"""OpenVerb actions for the Google Calendar API."""

from datetime import UTC, datetime, timedelta
import json
import re
from threading import Lock
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import uuid4

from openverb import create_executor, load_library

from . import load_manifest


API = "https://www.googleapis.com/calendar/v3"
CREATE = "event.create"
TIMESTAMP = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})")


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class _CalendarError(ValueError):
    def __init__(self, status):
        self.status = status
        super().__init__(f"Google Calendar API returned HTTP {status}")


_OPENER = build_opener(_NoRedirect())


def _time(value):
    if not isinstance(value, str) or not TIMESTAMP.fullmatch(value):
        raise ValueError("expected an RFC 3339 timestamp with a time zone offset")
    return datetime.fromisoformat(value).astimezone(UTC)


def _wire(value):
    return value.isoformat().replace("+00:00", "Z")


def _interval(start, end):
    start, end = _time(start), _time(end)
    if end <= start:
        raise ValueError("end must be after start")
    return start, end


class CalendarSession:
    """Use host-selected calendars and a host-provided OAuth access token."""

    def __init__(self, access_token, *, calendar_id, availability_calendars=()):
        if not isinstance(access_token, str) or not access_token or any(c.isspace() for c in access_token):
            raise ValueError("expected a Google Calendar OAuth access token")
        if isinstance(availability_calendars, str):
            raise ValueError("availability_calendars must be a collection of calendar IDs")
        calendars = (calendar_id, *availability_calendars)
        if not all(isinstance(item, str) and item.strip() for item in calendars):
            raise ValueError("expected nonempty calendar IDs")
        if "primary" in calendars:
            raise ValueError("use the primary calendar's actual ID for free/busy lookup")
        self._calendars = tuple(dict.fromkeys(calendars))
        if len(self._calendars) > 50:
            raise ValueError("at most 50 calendars can be queried")
        self._calendar = calendar_id
        self._events_path = f"/calendars/{quote(calendar_id, safe='')}/events"
        self._access_token = access_token
        self._previews = {}
        self._lock = Lock()
        self._executor = create_executor(load_library(load_manifest()))
        for name, handler in {
            "calendar.find_availability": self._find,
            "event.preview_create": self._preview,
            CREATE: self._create,
        }.items():
            self._executor.register(name, self._wrap(name, handler))

    @staticmethod
    def _wrap(name, handler):
        def run(params):
            return {"verb": name, "status": "success", "data": handler(**params)}
        return run

    def execute(self, action, *, approved_preview_id=None):
        if not isinstance(action, dict) or not isinstance(action.get("verb"), str):
            return {"status": "error", "error_message": "expected an action with a verb"}
        params = action.get("params", {})
        if not isinstance(params, dict):
            return {"status": "error", "error_message": "expected a parameter object"}
        with self._lock:
            if action["verb"] == CREATE:
                preview_id = params.get("preview_id")
                if set(params) != {"preview_id"} or not isinstance(preview_id, str) or preview_id not in self._previews:
                    return {"verb": CREATE, "status": "error", "error_message": "unknown event preview"}
                if preview_id != approved_preview_id:
                    return {"verb": CREATE, "status": "needs_confirmation", "data": {
                        "preview_id": preview_id, **self._previews[preview_id],
                    }}
            return self._executor.execute(action)

    def _request(self, path, payload=None):
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        request = Request(API + path, data=data, headers={
            "Authorization": f"Bearer {self._access_token}",
            "Accept": "application/json",
            "Content-Type": "application/json",
        })
        try:
            with _OPENER.open(request, timeout=15) as response:
                return json.load(response)
        except HTTPError as exc:
            exc.close()
            raise _CalendarError(exc.code) from None
        except (URLError, TimeoutError):
            raise ValueError("Google Calendar API request could not be completed") from None

    def _busy(self, start, end):
        response = self._request("/freeBusy", {
            "timeMin": _wire(start), "timeMax": _wire(end), "timeZone": "UTC",
            "items": [{"id": calendar} for calendar in self._calendars],
        })
        calendars = response.get("calendars", {})
        periods = []
        for calendar in self._calendars:
            entry = calendars.get(calendar, {})
            if entry.get("errors") or not isinstance(entry.get("busy"), list):
                raise ValueError("availability is unavailable for a selected calendar")
            for interval in entry["busy"]:
                left, right = _interval(interval["start"], interval["end"])
                if left < end and right > start:
                    periods.append((max(start, left), min(end, right)))
        return sorted(periods)

    def _find(self, start, end, duration_minutes):
        start, end = _interval(start, end)
        if end - start > timedelta(days=31):
            raise ValueError("availability window must be at most 31 days")
        if type(duration_minutes) is not int or not 1 <= duration_minutes <= 1440:
            raise ValueError("duration_minutes must be a whole number from 1 to 1440")
        length = timedelta(minutes=duration_minutes)
        cursor = start
        slots = []
        for left, right in [*self._busy(start, end), (end, end)]:
            while left - cursor >= length:
                slot_end = cursor + length
                slots.append({"start": _wire(cursor), "end": _wire(slot_end)})
                if len(slots) == 20:
                    return {"slots": slots}
                cursor = slot_end
            cursor = max(cursor, right)
        return {"slots": slots}

    def _preview(self, title, start, end):
        start, end = _interval(start, end)
        if not isinstance(title, str) or not title.strip():
            raise ValueError("expected a nonempty event title")
        preview_id = uuid4().hex
        preview = {"calendar_id": self._calendar, "title": title.strip(), "start": _wire(start), "end": _wire(end)}
        self._previews[preview_id] = preview
        return {"preview_id": preview_id, **preview}

    def _existing_event(self, event_id):
        try:
            return self._request(f"{self._events_path}/{event_id}")
        except _CalendarError as exc:
            if exc.status != 404:
                raise
            return None

    def _create(self, preview_id):
        preview = self._previews[preview_id]
        start, end = _interval(preview["start"], preview["end"])
        event = self._existing_event(preview_id)
        if event is None:
            if self._busy(start, end):
                raise ValueError("the approved time is no longer available")
            try:
                event = self._request(f"{self._events_path}?sendUpdates=none", {
                    "id": preview_id, "summary": preview["title"],
                    "start": {"dateTime": preview["start"]}, "end": {"dateTime": preview["end"]},
                })
            except _CalendarError as exc:
                if exc.status != 409:
                    raise
                event = self._existing_event(preview_id)
                if event is None:
                    raise
        if (
            event.get("id") != preview_id or event.get("status") == "cancelled"
            or event.get("summary") != preview["title"]
            or _time(event.get("start", {}).get("dateTime")) != start
            or _time(event.get("end", {}).get("dateTime")) != end
        ):
            raise ValueError("Google Calendar returned an event that differs from the approved preview")
        del self._previews[preview_id]
        return {"event_id": event["id"], "calendar_id": self._calendar, "event_url": event.get("htmlLink", "")}
