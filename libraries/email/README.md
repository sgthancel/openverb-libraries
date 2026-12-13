# OpenVerb Email

The Gmail adapter searches threads, reads inline plain-text messages, and creates single-recipient reply drafts. It uses the published Python OpenVerb executor.

| Verb | Inputs | Result |
| --- | --- | --- |
| `thread.search` | Gmail `query`, optional `limit` and `page_token` | Thread IDs, snippets, and a continuation token |
| `thread.read` | `thread_id` | Message IDs, sender, subject, date, inline plain text, and snippets |
| `draft.create_reply` | `thread_id`, `message_id`, and plain-text `body` | Draft ID, thread ID, and recipient |

Enable the Gmail API in your OAuth app and supply a user access token and the authenticated mailbox address to `GmailSession`. Request [Gmail read-only and compose scopes](https://developers.google.com/workspace/gmail/api/auth/scopes) for the full workflow. The host obtains and refreshes OAuth credentials and should keep them outside action inputs. Each draft uses the selected received message's Reply-To address when present, otherwise its From address. Open Gmail Drafts to review the result. After a timeout on draft creation, check Drafts before trying again.

```python
import os
from openverb_email.gmail import GmailSession

session = GmailSession(os.environ["GMAIL_ACCESS_TOKEN"], sender=os.environ["GMAIL_ADDRESS"])
result = session.execute({
    "verb": "thread.search",
    "params": {"query": "subject:project review", "limit": 5},
})
```

The pilot exposes plain text and a snippet for each message. HTML rendering, attachment fetching, and reply-all are outside this adapter's coverage. The demo exercises the real action dispatcher, request construction, and MIME reply serialization against local Gmail response fixtures.

```sh
python -m pip install ./libraries/email
python libraries/email/examples/demo.py
```
