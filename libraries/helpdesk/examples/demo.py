"""Verify the installed Helpdesk package with durable ticket records."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

from openverb_helpdesk import load_manifest
from openverb_helpdesk.helpdesk import HelpdeskSession


def main():
    with TemporaryDirectory() as folder:
        database = Path(folder) / "helpdesk.sqlite"
        session = HelpdeskSession(database)
        contract = {verb["name"]: set(verb["returns"]) for verb in load_manifest()["verbs"]}

        def execute(verb, **params):
            result = session.execute({"verb": verb, "params": params})
            assert result["status"] == "success" and result["verb"] == verb, result
            assert set(result["data"]) == contract[verb]
            return result["data"]

        def error(verb, **params):
            result = session.execute({"verb": verb, "params": params})
            assert result["status"] == "error", result

        ticket = {"ticket_id": "ticket", "requester_id": "customer", "title": "Access problem",
                  "description": "Cannot open the workspace."}
        assert execute("ticket.create", **ticket)["created"]
        assert not execute("ticket.create", **ticket)["created"]
        error("ticket.create", **{**ticket, "title": "Changed"})
        execute("ticket.create", **{**ticket, "ticket_id": "other", "priority": "low"})
        assert execute("ticket.list", limit=1)["truncated"]
        assert execute("ticket.list", priority="low")["tickets"][0]["ticket_id"] == "other"

        def event(verb, event_id, **params):
            return execute(verb, ticket_id="ticket", event_id=event_id, actor_id="agent", **params)

        assigned = event("ticket.assign", "assign", assignee_id="agent")
        assert assigned["ticket"]["assignee_id"] == "agent"
        assert event("ticket.assign", "clear")["ticket"]["assignee_id"] is None
        assert event("ticket.assign", "reassign", assignee_id="agent")["ticket"]["assignee_id"] == "agent"
        assert event("ticket.prioritize", "priority", priority="high")["ticket"]["priority"] == "high"
        assert not execute("ticket.create", **ticket)["created"]
        assert execute("ticket.list", assignee_id="agent", priority="high")["tickets"][0]["ticket_id"] == "ticket"
        event("ticket.comment", "public", message="Please try again.")
        event("ticket.comment", "private", message="Private diagnostic note.", visibility="internal")
        assert not event("ticket.comment", "public", message="Please try again.")["created"]
        error("ticket.comment", ticket_id="other", event_id="public", actor_id="agent", message="Please try again.")
        error("ticket.comment", ticket_id="ticket", event_id="public", actor_id="agent", message="Different.")
        assert [row["event_type"] for row in execute("ticket.history", ticket_id="ticket")["events"]] == ["created", "comment"]
        assert execute("ticket.history", ticket_id="ticket", include_internal=True, limit=2)["truncated"]
        assert len(execute("ticket.history", ticket_id="ticket", include_internal=True)["events"]) == 7
        error("ticket.transition", ticket_id="ticket", event_id="invalid", actor_id="agent", status="closed", reason="Invalid")
        event("ticket.transition", "start", status="in_progress", reason="Assigned for analysis")
        event("ticket.transition", "wait", status="waiting", reason="Waiting for response")
        resolved = event("ticket.transition", "resolve", status="resolved", reason="Access restored")
        assert resolved["ticket"]["resolution"] == "Access restored"
        assert event("ticket.transition", "close", status="closed", reason="Confirmed")["ticket"]["status"] == "closed"
        assert not event("ticket.transition", "resolve", status="resolved", reason="Access restored")["created"]
        reopened = event("ticket.transition", "reopen", status="open", reason="Problem returned")
        assert reopened["ticket"]["resolution"] is None

        def transition(index):
            worker = HelpdeskSession(database)
            return worker.execute({"verb": "ticket.transition", "params": {
                "ticket_id": "ticket", "event_id": f"concurrent-{index}", "actor_id": "agent",
                "status": "resolved", "reason": "Concurrent resolution",
            }})

        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(transition, range(2)))
        assert sum(result["status"] == "success" for result in outcomes) == 1
        session = HelpdeskSession(database)
        assert execute("ticket.get", ticket_id="ticket")["ticket"]["status"] == "resolved"
        assert len(execute("ticket.history", ticket_id="ticket", include_internal=True)["events"]) == 13
        assert len(execute("ticket.history", ticket_id="ticket")["events"]) == 2
        error("ticket.history", ticket_id="unknown")
        print("Helpdesk installed-package demo passed.")


if __name__ == "__main__":
    main()
