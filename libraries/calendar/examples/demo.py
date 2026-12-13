"""Verify calendar actions, approval, and booking recovery using API fixtures."""

from io import BytesIO
import json
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit

from openverb_calendar import load_manifest
from openverb_calendar.google_calendar import CalendarSession


def main():
    calendar = "project@example.com"
    colleague = "reviewer@example.com"
    start, end = "2027-01-12T14:00:00Z", "2027-01-12T16:00:00Z"
    slot = {"start": "2027-01-12T14:30:00Z", "end": "2027-01-12T15:00:00Z"}
    event_path = "/calendar/v3/calendars/project%40example.com/events"
    events = {}
    requests = []
    unavailable = set()

    def respond(request, *, timeout):
        assert timeout == 15
        assert request.get_header("Authorization") == "Bearer fixture-token"
        url = urlsplit(request.full_url)
        assert (url.scheme, url.netloc) == ("https", "www.googleapis.com")
        method = request.get_method()
        requests.append((method, url.path))
        if (method, url.path) == ("POST", "/calendar/v3/freeBusy"):
            body = json.loads(request.data)
            assert body["items"] == [{"id": calendar}, {"id": colleague}]
            assert body["timeZone"] == "UTC"
            window = (body["timeMin"], body["timeMax"])
            assert window in ((start, end), (slot["start"], slot["end"]))
            busy = [{"start": "2027-01-12T14:00:00Z", "end": "2027-01-12T14:30:00Z"}]
            if window != (start, end):
                busy = [slot] if unavailable else []
            response = {"calendars": {
                calendar: {"busy": busy},
                colleague: {"busy": [{"start": "2027-01-12T15:00:00Z", "end": end}] if window == (start, end) else []},
            }}
        elif method == "GET" and url.path.startswith(event_path + "/"):
            event_id = url.path.rsplit("/", 1)[1]
            if event_id not in events:
                raise HTTPError(request.full_url, 404, "Not Found", {}, BytesIO(b""))
            response = events[event_id]
        elif (method, url.path) == ("POST", event_path):
            assert parse_qs(url.query) == {"sendUpdates": ["none"]}
            body = json.loads(request.data)
            assert body == {
                "id": body["id"], "summary": "Review", "start": {"dateTime": slot["start"]},
                "end": {"dateTime": slot["end"]},
            }
            events[body["id"]] = {**body, "htmlLink": "https://calendar.google.com/calendar/event?eid=fixture"}
            raise URLError("fixture connection dropped after insert")
        else:
            raise AssertionError(f"unexpected request: {method} {url.path}")
        return BytesIO(json.dumps(response).encode())

    session = CalendarSession("fixture-token", calendar_id=calendar, availability_calendars=[colleague])
    manifest = {verb["name"]: set(verb["returns"]) for verb in load_manifest()["verbs"]}
    covered = set()

    def run(verb, params, **approval):
        return session.execute({"verb": verb, "params": params}, **approval)

    def result(verb, response):
        assert response["status"] == "success" and response["verb"] == verb, response
        assert set(response["data"]) == manifest[verb]
        covered.add(verb)
        return response["data"]

    with patch("openverb_calendar.google_calendar._OPENER.open", side_effect=respond):
        find = "calendar.find_availability"
        assert result(find, run(find, {
            "start": "2027-01-12T09:00:00-05:00", "end": "2027-01-12T11:00:00-05:00", "duration_minutes": 30,
        })) == {"slots": [slot]}
        assert run(find, {"start": "2027-01-12T09:00:00", "end": end, "duration_minutes": 30})["status"] == "error"
        preview_verb = "event.preview_create"
        preview = result(preview_verb, run(preview_verb, {"title": "Review", **slot}))
        preview_id = preview["preview_id"]
        assert preview == {"preview_id": preview_id, "calendar_id": calendar, "title": "Review", **slot}
        params = {"preview_id": preview_id}
        booking = "event.create"
        assert run(booking, params, approved_preview_id="different") == {
            "verb": booking, "status": "needs_confirmation", "data": preview,
        }
        assert len(requests) == 1
        unavailable.add(calendar)
        conflict = run(booking, params, approved_preview_id=preview_id)
        assert conflict["status"] == "error" and "no longer available" in conflict["error_message"]
        unavailable.clear()
        uncertain = run(booking, params, approved_preview_id=preview_id)
        assert uncertain["status"] == "error" and "could not be completed" in uncertain["error_message"]
        assert result(booking, run(booking, params, approved_preview_id=preview_id)) == {
            "event_id": preview_id, "calendar_id": calendar,
            "event_url": "https://calendar.google.com/calendar/event?eid=fixture",
        }
        assert run(booking, params, approved_preview_id=preview_id)["status"] == "error"
        assert run("event.delete", {})["status"] == "error"
    assert covered == set(manifest)
    assert requests.count(("POST", event_path)) == 1
    print("Verified availability, exact approval, conflict detection, and recovery without duplicate booking.")


if __name__ == "__main__":
    main()
