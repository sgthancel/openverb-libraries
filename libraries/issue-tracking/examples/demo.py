"""Verify GitHub issue actions with local REST API fixtures."""

from io import BytesIO
import json
from unittest.mock import patch
from urllib.error import URLError
from urllib.parse import parse_qs, urlsplit

from openverb_issue_tracking import load_manifest
from openverb_issue_tracking.github import GitHubIssuesSession


def main():
    repo = "example/project"
    repository_url = f"https://api.github.com/repos/{repo}"
    release_url = f"https://github.com/{repo}/releases/tag/v1.2"
    issue = {"number": 3, "title": "Export looks blank", "state": "open", "body": "Steps to reproduce",
             "html_url": f"https://github.com/{repo}/issues/3", "repository_url": repository_url}
    requests = []
    accepted = []

    def respond(request, *, timeout):
        assert timeout == 15
        assert request.get_header("Authorization") == "Bearer fixture-token"
        assert request.get_header("X-github-api-version") == "2026-03-10"
        url = urlsplit(request.full_url)
        assert (url.scheme, url.netloc) == ("https", "api.github.com")
        method = request.get_method()
        requests.append((method, url.path))
        if (method, url.path) == ("GET", "/search/issues"):
            assert parse_qs(url.query) == {
                "q": [f'repo:{repo} is:issue in:title,body "blank export"'], "page": ["1"], "per_page": ["20"],
            }
            data = {"total_count": 21, "items": [
                issue, {**issue, "number": 4, "pull_request": {}},
                {**issue, "number": 5, "repository_url": "https://api.github.com/repos/example/other"},
            ]}
        elif (method, url.path) == ("GET", f"/repos/{repo}/issues/3"):
            data = issue
        elif (method, url.path) == ("GET", f"/repos/{repo}/issues/4"):
            data = {**issue, "number": 4, "pull_request": {}}
        elif (method, url.path) == ("GET", f"/repos/{repo}/releases/tags/v1.2"):
            data = {"tag_name": "v1.2", "html_url": release_url, "draft": False}
        elif (method, url.path) == ("POST", f"/repos/{repo}/issues"):
            payload = json.loads(request.data)
            accepted.append(payload)
            if len(accepted) == 2:
                raise URLError("fixture connection dropped after creation")
            data = {**issue, **payload, "number": 12, "html_url": f"https://github.com/{repo}/issues/12"}
        else:
            raise AssertionError(f"unexpected request: {method} {url.path}")
        return BytesIO(json.dumps(data).encode())

    session = GitHubIssuesSession("fixture-token", repository=repo)
    manifest = {verb["name"]: set(verb["returns"]) for verb in load_manifest()["verbs"]}
    covered = set()
    summary = {"number": 3, "title": issue["title"], "state": "open", "url": issue["html_url"]}

    def run(verb, params=None, **approval):
        return session.execute({"verb": verb, "params": params or {}}, **approval)

    def result(verb, response):
        assert response["status"] == "success" and response["verb"] == verb, response
        assert set(response["data"]) == manifest[verb]
        covered.add(verb)
        return response["data"]

    with patch("openverb_issue_tracking.github._OPENER.open", side_effect=respond):
        search = "issue.search"
        assert result(search, run(search, {"phrase": "blank export"})) == {"issues": [summary], "next_page": 2}
        read = "issue.read"
        assert result(read, run(read, {"number": 3})) == {"issue": {**summary, "body": issue["body"]}}
        assert run(read, {"number": 4})["status"] == "error"
        assert run(search, {"phrase": '" repo:example/other'})["status"] == "error"

        preview_verb, create = "issue.preview_create", "issue.create"
        proposal = {"title": " Blank PDF export ", "body": "Reopen the exported PDF.", "release_tag": "v1.2"}
        preview = result(preview_verb, run(preview_verb, proposal))
        expected_payload = {"title": "Blank PDF export",
                            "body": f"Reopen the exported PDF.\n\nAffected release: <{release_url}>"}
        preview_id = preview["preview_id"]
        assert preview == {"preview_id": preview_id, "repository": repo, **expected_payload}
        params = {"preview_id": preview_id}
        assert run(create, params, approved_preview_id="different") == {
            "verb": create, "status": "needs_confirmation", "data": preview,
        }
        assert run(create, {**params, "title": "Changed"}, approved_preview_id=preview_id)["status"] == "error"
        assert not accepted
        assert result(create, run(create, params, approved_preview_id=preview_id)) == {"issue": {
            "number": 12, "state": "open", "url": f"https://github.com/{repo}/issues/12", **expected_payload,
        }}
        assert accepted == [expected_payload]
        assert run(create, params, approved_preview_id=preview_id)["status"] == "error"

        second = result(preview_verb, run(preview_verb, {"title": "Second", "body": "Details."}))
        second_id = second["preview_id"]
        second_params = {"preview_id": second_id}
        uncertain = run(create, second_params, approved_preview_id=second_id)
        assert uncertain["status"] == "error" and "check the repository" in uncertain["error_message"]
        assert run(create, second_params, approved_preview_id=second_id)["status"] == "error"
        assert run("issue.delete")["status"] == "error"
    assert [path for method, path in requests if method == "POST"] == [f"/repos/{repo}/issues"] * 2
    assert covered == set(manifest)
    print("Verified repository-scoped search, release links, exact approval, and no replay after an uncertain POST.")


if __name__ == "__main__":
    main()
