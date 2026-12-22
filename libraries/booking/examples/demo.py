"""Verify the installed Booking package with persistent resource reservations."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

from openverb_booking import load_manifest
from openverb_booking.booking import BookingSession


def at(hour):
    return f"2026-03-10T{hour:02d}:00:00Z"


def main():
    with TemporaryDirectory() as folder:
        database = Path(folder) / "booking.sqlite"
        session = BookingSession(database)
        contract = {verb["name"]: set(verb["returns"]) for verb in load_manifest()["verbs"]}

        def execute(verb, **params):
            result = session.execute({"verb": verb, "params": params})
            assert result["status"] == "success" and result["verb"] == verb, result
            assert set(result["data"]) == contract[verb]
            return result["data"]

        def error(verb, **params):
            result = session.execute({"verb": verb, "params": params})
            assert result["status"] == "error", result

        resource = {"resource_id": "room", "name": "Shared workspace", "capacity": 2}
        assert execute("resource.register", **resource)["created"]
        assert not execute("resource.register", **resource)["created"]
        error("resource.register", **{**resource, "capacity": 3})
        error("resource.register", resource_id="bad", name="Bad", capacity=True)
        execute("resource.register", resource_id="desk", name="Desk", capacity=1)
        assert execute("resource.list", limit=1)["truncated"]

        def book(reservation_id, start, end, units=1, resource_id="room"):
            return execute("reservation.book", reservation_id=reservation_id, resource_id=resource_id,
                           customer_id="customer", start=start, end=end, units=units)

        first = book("first", at(9), at(10))
        assert first["created"]
        assert not book("first", "2026-03-10T04:00:00-05:00", "2026-03-10T05:00:00-05:00")["created"]
        book("second", at(10), at(11))
        # Adjacent reservations overlap the query but never each other.
        free = execute("availability.check", resource_id="room", start=at(9), end=at(11))
        assert free["available_units"] == 1 and free["available"]
        assert not execute("availability.check", resource_id="room", start=at(9), end=at(11), units=2)["available"]
        book("third", at(9), at(11))
        assert execute("availability.check", resource_id="room", start=at(9), end=at(10))["available_units"] == 0
        error("reservation.book", reservation_id="excess", resource_id="room", customer_id="customer",
              start=at(9), end=at(10))
        error("reservation.book", reservation_id="first", resource_id="room", customer_id="different",
              start=at(9), end=at(10))
        for start, end in ((at(9), at(9)), (at(10), at(9)), ("2026-03-10T09:00:00", at(10)),
                           ("2026-03-10T09:00:00+00:60", at(10))):
            error("availability.check", resource_id="room", start=start, end=end)
        error("availability.check", resource_id="room", start=at(9), end=at(10), units=True)

        move = {"reservation_id": "first", "change_id": "move", "start": at(11), "end": at(12), "reason": "New time"}
        changed = execute("reservation.reschedule", **move)
        assert changed["created"] and changed["change"]["previous_start"] == first["reservation"]["start"]
        assert not execute("reservation.reschedule", **move)["created"]
        error("reservation.reschedule", **{**move, "reason": "Different"})
        assert execute("availability.check", resource_id="room", start=at(9), end=at(10))["available_units"] == 1
        book("full", at(12), at(13), units=2)
        error("reservation.reschedule", **{**move, "change_id": "blocked", "start": at(12), "end": at(13)})
        assert execute("reservation.get", reservation_id="first")["reservation"] == changed["reservation"]
        assert len(execute("reservation.history", reservation_id="first")["changes"]) == 1
        assert not book("first", at(9), at(10))["created"]
        assert len(execute("reservation.list", resource_id="room", start=at(9), end=at(10))["reservations"]) == 1
        assert execute("reservation.list", limit=1)["truncated"]

        def reserve(index):
            worker = BookingSession(database)
            return worker.execute({"verb": "reservation.book", "params": {
                "reservation_id": f"concurrent-{index}", "resource_id": "desk", "customer_id": "customer",
                "start": at(10), "end": at(11),
            }})

        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(reserve, range(2)))
        assert sum(outcome["status"] == "success" for outcome in outcomes) == 1
        session = BookingSession(database)
        assert execute("availability.check", resource_id="desk", start=at(10), end=at(11))["available_units"] == 0
        cancelled = execute("reservation.cancel", reservation_id="full", reason="Cancelled")
        assert cancelled["changed"] and cancelled["reservation"]["status"] == "cancelled"
        assert not execute("reservation.cancel", reservation_id="full", reason="Cancelled")["changed"]
        error("reservation.cancel", reservation_id="full", reason="Changed")
        error("reservation.reschedule", reservation_id="full", change_id="late", start=at(13), end=at(14), reason="Late")
        assert execute("availability.check", resource_id="room", start=at(12), end=at(13))["available_units"] == 2
        assert len(execute("reservation.list", status="cancelled")["reservations"]) == 1
        assert execute("reservation.get", reservation_id="first")["reservation"] == changed["reservation"]
        print("Booking installed-package demo passed.")


if __name__ == "__main__":
    main()
