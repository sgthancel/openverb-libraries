"""Dispatch OpenVerb actions against the Gmail API."""

from base64 import urlsafe_b64decode, urlsafe_b64encode
from email import policy
from email.message import EmailMessage
import json
import re
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

from openverb import create_executor, load_library

from . import load_manifest


API = "https://gmail.googleapis.com/gmail/v1/users/me"
GMAIL_ID = re.compile(r"[A-Za-z0-9_-]+")
MESSAGE_ID = re.compile(r"<[^<>@\s]+@[^<>@\s]+>")


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OPENER = build_opener(_NoRedirect())


def _thread_path(thread_id):
    if not isinstance(thread_id, str) or not GMAIL_ID.fullmatch(thread_id):
        raise ValueError("expected a Gmail thread ID")
    return f"/threads/{thread_id}"


def _headers(part):
    return {header["name"].lower(): header["value"] for header in part.get("headers", ())}


def _plain_text(part):
    if part.get("filename") or _headers(part).get("content-disposition", "").lower().startswith("attachment"):
        return
    if part.get("mimeType", "").startswith("multipart/"):
        for child in part.get("parts", ()):
            yield from _plain_text(child)
    elif part.get("mimeType") == "text/plain":
        encoded = part.get("body", {}).get("data")
        if encoded:
            raw = urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4))
            metadata = EmailMessage()
            metadata["Content-Type"] = _headers(part).get("content-type", "text/plain")
            encoding = metadata.get_content_charset() or "utf-8"
            try:
                yield raw.decode(encoding, errors="replace")
            except LookupError:
                yield raw.decode("utf-8", errors="replace")


def _message_result(message):
    part = message.get("payload", {})
    headers = _headers(part)
    return {
        "message_id": message["id"],
        "from": headers.get("from", ""),
        "subject": headers.get("subject", ""),
        "date": headers.get("date", ""),
        "text": "\n".join(_plain_text(part)),
        "snippet": message.get("snippet", ""),
    }


def _single_address(value, field):
    message = EmailMessage()
    message["To"] = value
    address = message["To"]
    if address.defects or len(address.addresses) != 1 or not address.addresses[0].domain:
        raise ValueError(f"{field} must contain one valid email address")
    return address.addresses[0].addr_spec


def _reply_message(headers, body, sender):
    message_id = headers.get("message-id", "").strip()
    if not MESSAGE_ID.fullmatch(message_id):
        raise ValueError("selected message has no valid Message-ID header")
    subject = headers.get("subject")
    if subject is None:
        raise ValueError("selected message has no Subject header")

    recipient = _single_address(headers.get("reply-to") or headers.get("from", ""), "reply address")
    references = MESSAGE_ID.findall(headers.get("references") or headers.get("in-reply-to", ""))
    if not references or references[-1] != message_id:
        references.append(message_id)

    reply = EmailMessage(policy=policy.SMTP)
    reply["From"] = sender
    reply["To"] = recipient
    reply["Subject"] = subject
    reply["In-Reply-To"] = message_id
    reply["References"] = " ".join(references)
    reply.set_content(body)
    return reply, recipient


class GmailSession:
    """Use a host-provided Gmail OAuth access token for one mailbox."""

    def __init__(self, access_token, *, sender):
        if not isinstance(access_token, str) or not access_token or any(c.isspace() for c in access_token):
            raise ValueError("expected a Gmail OAuth access token")
        self._access_token = access_token
        if not isinstance(sender, str):
            raise ValueError("sender must be a Gmail mailbox address")
        self._sender = _single_address(sender, "sender")
        self._executor = create_executor(load_library(load_manifest()))
        for name, handler in {
            "thread.search": self._search,
            "thread.read": self._read,
            "draft.create_reply": self._create_reply,
        }.items():
            self._executor.register(name, self._wrap(name, handler))

    @staticmethod
    def _wrap(name, handler):
        def run(params):
            return {"verb": name, "status": "success", "data": handler(**params)}
        return run

    def execute(self, action):
        if not isinstance(action, dict) or not isinstance(action.get("verb"), str):
            return {"status": "error", "error_message": "expected an action with a verb"}
        if not isinstance(action.get("params", {}), dict):
            return {"status": "error", "error_message": "expected a parameter object"}
        return self._executor.execute(action)

    def _request(self, path, *, query=None, payload=None):
        url = API + path
        if query:
            url += "?" + urlencode(query)
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        request = Request(url, data=data, headers={
            "Authorization": f"Bearer {self._access_token}",
            "Accept": "application/json",
            "Content-Type": "application/json",
        })
        try:
            with _OPENER.open(request, timeout=15) as response:
                return json.load(response)
        except HTTPError as exc:
            exc.close()
            raise ValueError(f"Gmail API returned HTTP {exc.code}") from None
        except (URLError, TimeoutError):
            raise ValueError("Gmail API request could not be completed") from None

    def _search(self, query, limit=20, page_token=""):
        if not isinstance(query, str) or not query.strip():
            raise ValueError("expected a nonempty Gmail search query")
        if type(limit) is not int or not 1 <= limit <= 100 or not isinstance(page_token, str):
            raise ValueError("expected an integer limit from 1 to 100 and a text page token")
        filters = {"q": query, "maxResults": limit}
        if page_token:
            filters["pageToken"] = page_token
        response = self._request("/threads", query=filters)
        return {
            "threads": [{"thread_id": thread["id"], "snippet": thread.get("snippet", "")}
                        for thread in response.get("threads", ())],
            "next_page_token": response.get("nextPageToken", ""),
        }

    def _read(self, thread_id):
        thread = self._request(_thread_path(thread_id), query={"format": "full"})
        return {"thread_id": thread["id"], "messages": [_message_result(m) for m in thread["messages"]]}

    def _create_reply(self, thread_id, message_id, body):
        if not isinstance(message_id, str) or not GMAIL_ID.fullmatch(message_id):
            raise ValueError("expected a Gmail message ID")
        if not isinstance(body, str) or not body.strip():
            raise ValueError("expected a nonempty plain-text reply")

        thread = self._request(_thread_path(thread_id), query={"format": "metadata"})
        message = next((m for m in thread["messages"] if m["id"] == message_id), None)
        if message is None:
            raise ValueError("selected message does not belong to the thread")
        if {"SENT", "DRAFT"} & set(message.get("labelIds", ())):
            raise ValueError("select a received message to reply to")
        reply, recipient = _reply_message(_headers(message["payload"]), body, self._sender)
        raw = urlsafe_b64encode(reply.as_bytes()).decode("ascii")
        draft = self._request("/drafts", payload={"message": {"threadId": thread_id, "raw": raw}})
        return {"draft_id": draft["id"], "thread_id": draft["message"]["threadId"], "recipient": recipient}
