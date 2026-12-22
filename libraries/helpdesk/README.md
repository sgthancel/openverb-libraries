# OpenVerb Helpdesk

Manage support tickets, assignments, conversations, and resolution history with a host-owned SQLite database.

```sh
pip install openverb-helpdesk
```

```python
from openverb_helpdesk.helpdesk import HelpdeskSession

session = HelpdeskSession("helpdesk.sqlite")

def execute(verb, **params):
    return session.execute({"verb": verb, "params": params})

execute("ticket.create", ticket_id="ticket-001", requester_id="customer",
        title="Access problem", description="Cannot open the workspace.")
execute("ticket.assign", ticket_id="ticket-001", event_id="assign-001",
        actor_id="manager", assignee_id="agent")
execute("ticket.transition", ticket_id="ticket-001", event_id="resolve-001",
        actor_id="agent", status="resolved", reason="Access restored")
print(execute("ticket.get", ticket_id="ticket-001"))
```

| Verb | Behavior |
| --- | --- |
| `ticket.create` | Create a ticket with description, requester, and initial priority. |
| `ticket.get`, `ticket.list` | Inspect or filter support tickets. |
| `ticket.assign` | Assign an agent or clear an assignment by omitting the assignee. |
| `ticket.prioritize` | Set low, normal, high, or urgent priority. |
| `ticket.comment` | Add a public comment or internal note. |
| `ticket.transition` | Move through the ticket lifecycle with a recorded reason. |
| `ticket.history` | List events in recorded order, including internal history when requested. |

Tickets start open and can move to in progress, waiting, or resolved. In-progress and waiting tickets can return to open or progress to resolution. Resolved tickets may close or reopen; closed tickets may reopen. Resolution reasons are stored with resolved tickets and retained in the event history after reopening.

The original submission fields are immutable. Every subsequent action uses a stable event ID. Repeating the identical action returns the existing event and current ticket; conflicts are rejected. Changes and history entries commit in one transaction, and competing state changes are checked against the current state.

History defaults to creation and public comments. The explicit `include_internal=True` option includes internal notes, assignments, priority changes, and transitions. Hosts must enforce access to each ticket, identify actors, authorize internal history and state changes, and manage storage and backups. These operations track ticket records and can be integrated into a host's support channels.

Requires Python 3.11 or newer and the published OpenVerb Python package. The example verifies persisted records, chronological history, filtering, duplicate requests, and concurrent transitions.
