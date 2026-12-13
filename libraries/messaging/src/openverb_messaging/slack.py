"""OpenVerb message actions backed by the Slack Web API."""

from html import escape
import json
import re
from threading import Lock
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import uuid4

from openverb import create_executor, load_library

from . import load_manifest


API = "https://slack.com/api/"
POST = "message.post"
CHANNEL = re.compile(r"[CDG][A-Z0-9]+")
TIMESTAMP = re.compile(r"[0-9]+\.[0-9]{6}")
ERROR_CODE = re.compile(r"[a-z][a-z0-9_]{0,63}")


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OPENER = build_opener(_NoRedirect())


def _thread(channel_id, thread_ts):
    if not isinstance(channel_id, str) or not CHANNEL.fullmatch(channel_id):
        raise ValueError("expected a Slack conversation ID")
    if not isinstance(thread_ts, str) or not TIMESTAMP.fullmatch(thread_ts):
        raise ValueError("expected a Slack parent message timestamp")


class SlackSession:
    """Use the host's Slack token and hold session-local reply drafts."""

    def __init__(self, access_token):
        if not isinstance(access_token, str) or not access_token or any(c.isspace() for c in access_token):
            raise ValueError("expected a Slack OAuth access token")
        self._access_token = access_token
        self._drafts = {}
        self._lock = Lock()
        self._executor = create_executor(load_library(load_manifest()))
        for name, handler in {
            "channel.search": self._search,
            "thread.read": self._read,
            "message.draft": self._draft,
            POST: self._post,
        }.items():
            self._executor.register(name, self._wrap(name, handler))

    @staticmethod
    def _wrap(name, handler):
        def run(params):
            return {"verb": name, "status": "success", "data": handler(**params)}
        return run

    def execute(self, action, *, approved_draft_id=None):
        if not isinstance(action, dict) or not isinstance(action.get("verb"), str):
            return {"status": "error", "error_message": "expected an action with a verb"}
        params = action.get("params", {})
        if not isinstance(params, dict):
            return {"status": "error", "error_message": "expected a parameter object"}
        with self._lock:
            if action["verb"] == POST:
                draft_id = params.get("draft_id")
                if set(params) != {"draft_id"} or not isinstance(draft_id, str) or draft_id not in self._drafts:
                    return {"verb": POST, "status": "error", "error_message": "unknown reply draft"}
                if draft_id != approved_draft_id:
                    return {"verb": POST, "status": "needs_confirmation", "data": {
                        "draft_id": draft_id, **self._drafts[draft_id],
                    }}
            return self._executor.execute(action)

    def _request(self, method, *, query=None, payload=None):
        url = API + method
        if query:
            url += "?" + urlencode(query)
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        request = Request(url, data=data, headers={
            "Authorization": f"Bearer {self._access_token}",
            "Accept": "application/json",
            "Content-Type": "application/json; charset=utf-8",
        })
        try:
            with _OPENER.open(request, timeout=15) as response:
                result = json.load(response)
        except HTTPError as exc:
            exc.close()
            raise ValueError(f"Slack API returned HTTP {exc.code}") from None
        except (URLError, TimeoutError, ValueError):
            raise ValueError("Slack API request could not be confirmed") from None
        if result.get("ok") is not True:
            code = result.get("error", "")
            code = code if isinstance(code, str) and ERROR_CODE.fullmatch(code) else "unknown_error"
            raise ValueError(f"Slack API returned {code}")
        return result

    def _search(self, query, page=1):
        if not isinstance(query, str) or not query.strip():
            raise ValueError("expected a nonempty Slack search query")
        if type(page) is not int or not 1 <= page <= 100:
            raise ValueError("page must be a whole number from 1 to 100")
        messages = self._request("search.messages", query={"query": query, "page": page, "count": 20})["messages"]
        page_count = messages.get("pagination", {}).get("page_count", messages.get("paging", {}).get("pages", page))
        return {
            "matches": [{
                "channel_id": match["channel"]["id"], "message_ts": match["ts"],
                "thread_ts": match.get("thread_ts", ""), "text": match.get("text", ""),
                "url": match.get("permalink", ""),
            } for match in messages.get("matches", ())],
            "next_page": page + 1 if page < min(page_count, 100) else 0,
        }

    def _read(self, channel_id, thread_ts, cursor=""):
        _thread(channel_id, thread_ts)
        if not isinstance(cursor, str):
            raise ValueError("cursor must be a string")
        query = {"channel": channel_id, "ts": thread_ts, "limit": 15}
        if cursor:
            query["cursor"] = cursor
        result = self._request("conversations.replies", query=query)
        return {
            "messages": [{
                "message_ts": message["ts"], "author_id": message.get("user") or message.get("bot_id", ""),
                "text": message.get("text", ""),
            } for message in result.get("messages", ())],
            "next_cursor": result.get("response_metadata", {}).get("next_cursor", ""),
        }

    def _draft(self, channel_id, thread_ts, text):
        _thread(channel_id, thread_ts)
        if not isinstance(text, str) or not text.strip() or len(text) > 4000:
            raise ValueError("expected nonempty reply text of at most 4000 characters")
        draft_id = uuid4().hex
        draft = {"channel_id": channel_id, "thread_ts": thread_ts, "text": text}
        self._drafts[draft_id] = draft
        return {"draft_id": draft_id, **draft}

    def _post(self, draft_id):
        # Consume approval before attempting the request. Slack may post even
        # when the response is lost, so replaying the same draft is unsafe.
        draft = self._drafts.pop(draft_id)
        try:
            response = self._request("chat.postMessage", payload={
                "channel": draft["channel_id"], "thread_ts": draft["thread_ts"],
                "text": escape(draft["text"], quote=False), "mrkdwn": False,
                "parse": "none", "unfurl_links": False, "unfurl_media": False,
                "reply_broadcast": False,
            })
        except ValueError as exc:
            raise ValueError(f"{exc}; check the thread before creating a new draft") from None
        timestamp = response.get("ts")
        if response.get("channel") != draft["channel_id"] or not isinstance(timestamp, str) or not TIMESTAMP.fullmatch(timestamp):
            raise ValueError("Slack did not confirm the posted reply; check the thread before creating a new draft")
        return {"channel_id": draft["channel_id"], "thread_ts": draft["thread_ts"], "message_ts": timestamp}
