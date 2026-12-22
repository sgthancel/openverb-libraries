# OpenVerb Booking

Manage resource availability, capacity-limited reservations, rescheduling, and cancellation with a persistent SQLite database.

```sh
pip install openverb-booking
```

```python
from openverb_booking.booking import BookingSession

session = BookingSession("booking.sqlite")

def execute(verb, **params):
    return session.execute({"verb": verb, "params": params})

execute("resource.register", resource_id="room", name="Meeting room", capacity=1)
execute("availability.check", resource_id="room",
        start="2026-03-10T09:00:00-04:00", end="2026-03-10T10:00:00-04:00")
execute("reservation.book", reservation_id="booking-001", resource_id="room",
        customer_id="customer", start="2026-03-10T09:00:00-04:00",
        end="2026-03-10T10:00:00-04:00")
```

| Verb | Behavior |
| --- | --- |
| `resource.register`, `resource.list` | Register and browse reservable resources. |
| `availability.check` | Calculate the minimum free capacity over an interval. |
| `reservation.book` | Create a capacity-checked reservation. |
| `reservation.get`, `reservation.list` | Inspect and filter bookings. |
| `reservation.reschedule` | Atomically change the interval while preserving history. |
| `reservation.history` | List rescheduling records. |
| `reservation.cancel` | Cancel a reservation and release its capacity. |

A resource has fixed integer capacity. Bookings reserve positive whole units, defaulting to one. Start and end timestamps require an explicit UTC offset or Z and include seconds, with optional fractional seconds. Times are normalized to UTC. Intervals include their start and exclude their end, allowing adjacent reservations. Availability measures peak overlapping usage within the requested interval. Booking and rescheduling repeat the capacity check inside a write transaction, preventing concurrent overbooking.

Resource and reservation IDs are stable. Repeating an identical original booking returns its current record even after rescheduling or cancellation. Rescheduling uses a separate stable change ID, records the old and new times, and preserves the resource and units. Cancelling retains the reservation and frees capacity. Conflicting identifier reuse is rejected.

The host supplies authenticated customer identities, resource access, business hours, booking policies, and storage. The capacity calculation covers registered reservations, and the host is responsible for any other availability restrictions.

Requires Python 3.11 or newer and the published OpenVerb Python package. The installed-package demo verifies offsets, adjacent reservations, capacity limits, concurrent booking, rescheduling rollback, cancellations, and persistent state.
