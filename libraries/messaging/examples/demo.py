"""Verify Slack thread actions and the exact-draft approval gate."""

from io import BytesIO
import json
from unittest.mock import patch
from urllib.error import URLError
from urllib.parse import parse_qs, urlsplit

from openverb_messaging import load_manifest
from openverb_messaging.slack import SlackSession


def main():
    channel, parent, reply = "C123456", "1800000000.123456", "1800000001.654321"
    permalink = "https://example.slack.com/archives/C123456/p1800000000123456"
    posted = []
    requests = []

    def respond(request, *, timeout):
        assert timeout == 15
        assert request.get_header("Authorization") == "Bearer fixture-token"
        url = urlsplit(request.full_url)
        assert (url.scheme, url.netloc) == ("https", "slack.com")
        method = request.get_method()
        requests.append((method, url.path))
        query = parse_qs(url.query)
        if (method, url.path) == ("GET", "/api/search.messages"):
            assert query == {"query": ["in:project review"], "page": ["1"], "count": ["20"]}
            data = {"messages": {"matches": [{
                "channel": {"id": channel}, "ts": parent, "text": "Review the packet.", "permalink": permalink,
            }], "pagination": {"page_count": 2}}}
        elif (method, url.path) == ("GET", "/api/conversations.replies"):
            assert query == {"channel": [channel], "ts": [parent], "limit": ["15"], "cursor": ["prior"]}
            data = {"messages": [{"ts": parent, "user": "U111", "text": "Review the packet."}],
                    "response_metadata": {"next_cursor": "next"}}
        elif (method, url.path) == ("POST", "/api/chat.postMessage"):
            payload = json.loads(request.data)
            assert payload == {
                "channel": channel, "thread_ts": parent, "text": "Ready &amp; reviewed &lt;today&gt;",
                "mrkdwn": False, "parse": "none", "unfurl_links": False, "unfurl_media": False,
                "reply_broadcast": False,
            }
            posted.append(payload)
            if len(posted) == 2:
                raise URLError("fixture connection dropped after posting")
            data = {"channel": channel, "ts": reply}
        else:
            raise AssertionError(f"unexpected Slack request: {method} {url.path}")
        return BytesIO(json.dumps({"ok": True, **data}).encode())

    session = SlackSession("fixture-token")
    manifest = {verb["name"]: set(verb["returns"]) for verb in load_manifest()["verbs"]}
    covered = set()

    def run(verb, params, **approval):
        return session.execute({"verb": verb, "params": params}, **approval)

    def result(verb, response):
        assert response["status"] == "success" and response["verb"] == verb, response
        assert set(response["data"]) == manifest[verb]
        covered.add(verb)
        return response["data"]

    with patch("openverb_messaging.slack._OPENER.open", side_effect=respond):
        search = "channel.search"
        assert result(search, run(search, {"query": "in:project review"})) == {
            "matches": [{"channel_id": channel, "message_ts": parent, "thread_ts": "",
                         "text": "Review the packet.", "url": permalink}],
            "next_page": 2,
        }
        thread = {"channel_id": channel, "thread_ts": parent}
        read = "thread.read"
        assert result(read, run(read, {**thread, "cursor": "prior"})) == {
            "messages": [{"message_ts": parent, "author_id": "U111", "text": "Review the packet."}],
            "next_cursor": "next",
        }
        assert run(read, {**thread, "thread_ts": "../invalid"})["status"] == "error"
        assert run("message.delete", {})["status"] == "error"

        draft, post = "message.draft", "message.post"
        draft_input = {**thread, "text": "Ready & reviewed <today>"}
        preview = result(draft, run(draft, draft_input))
        draft_id = preview["draft_id"]
        assert preview == {"draft_id": draft_id, **draft_input}
        params = {"draft_id": draft_id}
        assert run(post, params, approved_draft_id="other") == {
            "verb": post, "status": "needs_confirmation", "data": preview,
        }
        assert run(post, {**params, "text": "changed"}, approved_draft_id=draft_id)["status"] == "error"
        assert len(requests) == 2
        assert result(post, run(post, params, approved_draft_id=draft_id)) == {**thread, "message_ts": reply}
        assert run(post, params, approved_draft_id=draft_id)["status"] == "error"

        new_id = result(draft, run(draft, draft_input))["draft_id"]
        uncertain = run(post, {"draft_id": new_id}, approved_draft_id=new_id)
        assert uncertain["status"] == "error" and "check the thread" in uncertain["error_message"]
        assert run(post, {"draft_id": new_id}, approved_draft_id=new_id)["status"] == "error"
    assert covered == set(manifest)
    assert len(posted) == 2
    print("Verified Slack search and pagination, exact-draft approval, and no replay after an uncertain post.")


if __name__ == "__main__":
    main()
