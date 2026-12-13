"""Verify Gmail action contracts with local HTTP response fixtures."""

from base64 import urlsafe_b64decode, urlsafe_b64encode
from email import policy
from email.parser import BytesParser
from io import BytesIO
import json
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

from openverb_email import load_manifest
from openverb_email.gmail import GmailSession


def main():
    headers = {
        "From": "Project team <updates@example.com>",
        "Reply-To": "reviews@example.com",
        "Subject": "Project review",
        "Message-ID": "<review@example.com>",
        "References": "<initial@example.com>",
        "Date": "Tue, 1 Dec 2026 12:00:00 +0000",
    }
    message = {"id": "message1", "labelIds": ["INBOX"], "snippet": "Review the packet.", "payload": {
        "headers": [{"name": name, "value": value} for name, value in headers.items()],
        "mimeType": "multipart/mixed",
        "parts": [
            {"mimeType": "text/plain", "body": {
                "data": urlsafe_b64encode(b"Review the packet.").decode().rstrip("="),
            }},
            {"mimeType": "text/plain", "filename": "notes.txt", "body": {"data": "c2VjcmV0"}},
        ],
    }}
    requests = []

    def respond(request, *, timeout):
        assert timeout == 15
        assert request.get_header("Authorization") == "Bearer fixture-token"
        url = urlsplit(request.full_url)
        assert (url.scheme, url.netloc) == ("https", "gmail.googleapis.com")
        method = request.get_method()
        requests.append((method, url.path))
        query = parse_qs(url.query)
        if (method, url.path) == ("GET", "/gmail/v1/users/me/threads"):
            assert query == {"q": ["subject:project review"], "maxResults": ["2"], "pageToken": ["prior"]}
            result = {"threads": [{"id": "thread1", "snippet": "Review the packet."}], "nextPageToken": "next"}
        elif (method, url.path) == ("GET", "/gmail/v1/users/me/threads/thread1"):
            assert query in ({"format": ["full"]}, {"format": ["metadata"]})
            result = {"id": "thread1", "messages": [message]}
        elif (method, url.path) == ("POST", "/gmail/v1/users/me/drafts"):
            draft = json.loads(request.data)["message"]
            assert draft["threadId"] == "thread1"
            reply = BytesParser(policy=policy.default).parsebytes(urlsafe_b64decode(draft["raw"]))
            assert reply["From"] == "mailbox@example.com"
            assert reply["To"] == "reviews@example.com"
            assert reply["Subject"] == headers["Subject"]
            assert reply["In-Reply-To"] == "<review@example.com>"
            assert str(reply["References"]) == "<initial@example.com> <review@example.com>"
            assert reply["Cc"] is None and reply["Bcc"] is None
            assert reply.get_content().strip() == "Thanks, I'll review it."
            result = {"id": "draft1", "message": {"id": "draft-message1", "threadId": "thread1"}}
        elif (method, url.path) == ("GET", "/gmail/v1/users/me/threads/unavailable"):
            raise HTTPError(request.full_url, 403, "Forbidden", {}, BytesIO(b"private provider details"))
        else:
            raise AssertionError(f"unexpected Gmail request: {method} {url.path}")
        return BytesIO(json.dumps(result).encode())

    session = GmailSession("fixture-token", sender="mailbox@example.com")
    manifest = {verb["name"]: set(verb["returns"]) for verb in load_manifest()["verbs"]}
    covered = set()

    def check(verb, expected, **params):
        result = session.execute({"verb": verb, "params": params})
        assert result == {"verb": verb, "status": "success", "data": expected}, result
        assert set(expected) == manifest[verb]
        covered.add(verb)

    with patch("openverb_email.gmail._OPENER.open", side_effect=respond):
        check("thread.search", {
            "threads": [{"thread_id": "thread1", "snippet": "Review the packet."}], "next_page_token": "next",
        }, query="subject:project review", limit=2, page_token="prior")
        check("thread.read", {"thread_id": "thread1", "messages": [{
            "message_id": "message1", "from": headers["From"], "subject": headers["Subject"],
            "date": headers["Date"], "text": "Review the packet.", "snippet": "Review the packet.",
        }]}, thread_id="thread1")
        check("draft.create_reply", {"draft_id": "draft1", "thread_id": "thread1", "recipient": "reviews@example.com"},
              thread_id="thread1", message_id="message1", body="Thanks, I'll review it.")
        for verb, params, error in (
            ("draft.send", {}, "Unknown verb"),
            ("thread.read", {"thread_id": "../drafts"}, "expected a Gmail thread ID"),
            ("thread.read", {"thread_id": "unavailable"}, "Gmail API returned HTTP 403"),
            ("draft.create_reply", {"thread_id": "thread1", "message_id": "message2", "body": "Hello"},
             "selected message does not belong to the thread"),
        ):
            result = session.execute({"verb": verb, "params": params})
            assert result["status"] == "error" and error in result["error_message"], result

    assert covered == set(manifest)
    assert [path for method, path in requests if method == "POST"] == ["/gmail/v1/users/me/drafts"]
    print("Verified Gmail search, thread text, reply MIME, draft creation, and error handling.")


if __name__ == "__main__":
    main()
