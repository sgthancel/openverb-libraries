"""OpenVerb issue actions backed by the GitHub REST API."""

import json
import re
from threading import Lock
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import uuid4

from openverb import create_executor, load_library

from . import load_manifest


API = "https://api.github.com"
API_VERSION = "2026-03-10"
REPOSITORY = re.compile(r"[A-Za-z0-9-]+/[A-Za-z0-9_.-]+")
CREATE = "issue.create"


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OPENER = build_opener(_NoRedirect())


def _summary(issue):
    return {field: issue[key] for field, key in (
        ("number", "number"), ("title", "title"), ("state", "state"), ("url", "html_url"),
    )}


class GitHubIssuesSession:
    """Use one host-selected repository and its GitHub access token."""

    def __init__(self, access_token, *, repository):
        if not isinstance(access_token, str) or not access_token or any(c.isspace() for c in access_token):
            raise ValueError("expected a GitHub access token")
        if (
            not isinstance(repository, str) or not REPOSITORY.fullmatch(repository)
            or repository.split("/")[1] in (".", "..")
        ):
            raise ValueError("expected a GitHub repository as owner/name")
        self._access_token = access_token
        self._repository = repository
        self._repo_path = f"/repos/{repository}"
        self._previews = {}
        self._lock = Lock()
        self._executor = create_executor(load_library(load_manifest()))
        for name, handler in {
            "issue.search": self._search,
            "issue.read": self._read,
            "issue.preview_create": self._preview,
            CREATE: self._create,
        }.items():
            self._executor.register(name, self._wrap(name, handler))

    @staticmethod
    def _wrap(name, handler):
        def run(params):
            return {"verb": name, "status": "success", "data": handler(**params)}
        return run

    def execute(self, action, *, approved_preview_id=None):
        if not isinstance(action, dict) or not isinstance(action.get("verb"), str):
            return {"status": "error", "error_message": "expected an action with a verb"}
        params = action.get("params", {})
        if not isinstance(params, dict):
            return {"status": "error", "error_message": "expected a parameter object"}
        with self._lock:
            if action["verb"] == CREATE:
                preview_id = params.get("preview_id")
                if set(params) != {"preview_id"} or not isinstance(preview_id, str) or preview_id not in self._previews:
                    return {"verb": CREATE, "status": "error", "error_message": "unknown issue preview"}
                if preview_id != approved_preview_id:
                    return {"verb": CREATE, "status": "needs_confirmation", "data": {
                        "preview_id": preview_id, "repository": self._repository, **self._previews[preview_id],
                    }}
            return self._executor.execute(action)

    def _request(self, path, *, query=None, payload=None):
        url = API + path
        if query:
            url += "?" + urlencode(query)
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        request = Request(url, data=data, headers={
            "Authorization": f"Bearer {self._access_token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": API_VERSION,
            "User-Agent": "openverb-issue-tracking",
            "Content-Type": "application/json",
        })
        try:
            with _OPENER.open(request, timeout=15) as response:
                return json.load(response)
        except HTTPError as exc:
            exc.close()
            raise ValueError(f"GitHub API returned HTTP {exc.code}") from None
        except (URLError, TimeoutError, ValueError):
            raise ValueError("GitHub API request could not be confirmed") from None

    def _belongs(self, issue):
        return (
            "pull_request" not in issue
            and issue.get("repository_url", "").casefold() == (API + self._repo_path).casefold()
        )

    def _search(self, phrase, page=1):
        if (
            not isinstance(phrase, str) or not phrase.strip() or len(phrase) > 80
            or not phrase.isprintable() or '"' in phrase or "\\" in phrase
        ):
            raise ValueError("expected a printable search phrase up to 80 characters without quotes or backslashes")
        if type(page) is not int or not 1 <= page <= 50:
            raise ValueError("page must be a whole number from 1 to 50")
        response = self._request("/search/issues", query={
            "q": f'repo:{self._repository} is:issue in:title,body "{phrase.strip()}"',
            "page": page, "per_page": 20,
        })
        return {
            "issues": [_summary(issue) for issue in response["items"] if self._belongs(issue)],
            "next_page": page + 1 if page * 20 < min(1000, response["total_count"]) else 0,
        }

    def _issue(self, response):
        if not self._belongs(response):
            raise ValueError("GitHub did not return an issue in the selected repository")
        return {**_summary(response), "body": response.get("body") or ""}

    def _read(self, number):
        if type(number) is not int or number <= 0:
            raise ValueError("issue number must be a positive integer")
        return {"issue": self._issue(self._request(f"{self._repo_path}/issues/{number}"))}

    def _preview(self, title, body, release_tag=""):
        if not isinstance(title, str) or not title.strip() or not title.isprintable() or len(title) > 256:
            raise ValueError("expected a nonempty single-line title of at most 256 characters")
        if not isinstance(body, str) or not body.strip() or len(body) > 60000:
            raise ValueError("expected a nonempty Markdown report of at most 60000 characters")
        if not isinstance(release_tag, str) or (release_tag and (
            not release_tag.isprintable() or len(release_tag) > 240 or release_tag in (".", "..")
        )):
            raise ValueError("expected a GitHub release tag of at most 240 characters")
        if release_tag:
            release = self._request(f"{self._repo_path}/releases/tags/{quote(release_tag, safe='')}")
            url = release.get("html_url", "")
            target = urlsplit(url)
            expected = f"/{self._repository}/releases/tag/"
            if (
                release.get("draft") or release.get("tag_name") != release_tag
                or target.scheme != "https" or target.netloc != "github.com"
                or not target.path.casefold().startswith(expected.casefold())
                or any(character.isspace() or character in "<>" for character in url)
            ):
                raise ValueError("GitHub did not confirm a published release in the selected repository")
            body = f"{body.rstrip()}\n\nAffected release: <{url}>"
        preview_id = uuid4().hex
        preview = {"title": title.strip(), "body": body}
        self._previews[preview_id] = preview
        return {"preview_id": preview_id, "repository": self._repository, **preview}

    def _create(self, preview_id):
        # Consume the approval before POST. The issue can exist even if the response is lost.
        preview = self._previews.pop(preview_id)
        try:
            return {"issue": self._issue(self._request(f"{self._repo_path}/issues", payload=preview))}
        except (ValueError, KeyError) as exc:
            raise ValueError(f"{exc}; check the repository before creating another preview") from None
