# OpenVerb Calendar

OpenVerb actions for Google Calendar availability and event booking.

Create a `CalendarSession` with a host-provided Google OAuth access token, the actual ID of the calendar to book, and any additional calendar IDs whose availability should be checked. For the primary calendar, this is usually its email address. The host obtains and refreshes credentials outside verb inputs. Enable the Google Calendar API and grant [free/busy and event scopes](https://developers.google.com/workspace/calendar/api/auth), such as `calendar.events.freebusy` and `calendar.events`.

| Verb | What it does |
| --- | --- |
| `calendar.find_availability` | Returns up to 20 non-overlapping slots free on all selected calendars. |
| `event.preview_create` | Returns a preview of the selected calendar, title, and time. |
| `event.create` | Rechecks availability and books the exact preview after host approval. |

Pass RFC 3339 date-times with offsets. Results use UTC. The availability window can span up to 31 days. The host approves by passing `approved_preview_id` to `execute` outside the action parameters. The pilot creates single timed calendar blocks; attendee invitations, all-day events, and recurrence are outside its coverage. The availability recheck and the event write are separate Google API requests, so another client can change the calendar between them.

From the workspace root, run the fixture-based conformance demo:

```sh
python -m pip install ./libraries/calendar
python libraries/calendar/examples/demo.py
```
