# OpenVerb Messaging

OpenVerb actions for searching Slack messages and posting reviewed thread replies.

Use `SlackSession(access_token)` with a host-provided Slack user OAuth token. Request [`search:read`](https://docs.slack.dev/reference/scopes/search.read/), [`chat:write`](https://docs.slack.dev/reference/scopes/chat.write/), and the applicable conversation history scope for the channels or direct messages being read. The host obtains and refreshes credentials outside of action inputs.

| Verb | What it does |
| --- | --- |
| `channel.search` | Searches Slack messages with Slack query syntax and returns one page of matches. |
| `thread.read` | Reads a page of messages in a conversation thread, given the parent timestamp. |
| `message.draft` | Prepares a reply in memory and returns the exact text, channel, and parent timestamp for review. |
| `message.post` | Posts an approved draft as a thread reply and returns the Slack message timestamp. |

If a search match has no parent timestamp, confirm the parent in Slack before replying. To approve a draft, the host passes `approved_draft_id` to `execute` as a keyword argument outside the action parameters. The session consumes that approval when it attempts to post. If Slack's response is lost, inspect the thread before creating and approving another draft.

Run the fixture-based demo from the workspace root:

```sh
python -m pip install ./libraries/messaging
python libraries/messaging/examples/demo.py
```
