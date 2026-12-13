"""Verify Drive actions and share approval against HTTP fixtures."""

from io import BytesIO
import json
from unittest.mock import patch
from urllib.error import URLError
from urllib.parse import parse_qs, urlsplit

from openverb_cloud_drive import load_manifest
from openverb_cloud_drive.google_drive import DriveSession


def main():
    recipient = "reviewer@example.com"
    file_url = "https://drive.google.com/file/d/file1/view"
    file = {"id": "file1", "name": "O'Brien report", "mimeType": "application/pdf",
            "version": "7", "modifiedTime": "2026-12-12T15:00:00Z", "webViewLink": file_url, "trashed": False}
    folder = {"id": "folder1", "name": "Reports", "mimeType": "application/vnd.google-apps.folder"}
    permission = {"id": "permission1", "type": "user", "role": "reader", "emailAddress": recipient}
    requests = []
    permissions = []

    def respond(request, *, timeout):
        assert timeout == 15
        assert request.get_header("Authorization") == "Bearer fixture-token"
        url = urlsplit(request.full_url)
        assert (url.scheme, url.netloc) == ("https", "www.googleapis.com")
        method = request.get_method()
        requests.append((method, url.path))
        query = parse_qs(url.query)
        if (method, url.path) == ("GET", "/drive/v3/files"):
            assert query["pageSize"] == ["50"]
            if query["q"] == ["trashed = false and 'folder1' in parents"]:
                response = {"files": [file]}
            else:
                assert query["q"] == ["trashed = false and name contains 'O\\'Brien'"]
                assert query["pageToken"] == ["prior"]
                response = {"files": [file], "nextPageToken": "next"}
        elif (method, url.path) == ("GET", "/drive/v3/files/root"):
            response = folder
        elif (method, url.path) == ("GET", "/drive/v3/files/file1"):
            response = file
        elif (method, url.path) == ("GET", "/drive/v3/files/file1/permissions"):
            if "pageToken" in query:
                assert query["pageToken"] == ["more"]
                response = {"permissions": permissions}
            else:
                response = {"permissions": [], "nextPageToken": "more"}
        elif (method, url.path) == ("POST", "/drive/v3/files/file1/permissions"):
            assert query["sendNotificationEmail"] == ["false"]
            assert json.loads(request.data) == {"type": "user", "role": "reader", "emailAddress": recipient}
            permissions.append(permission)
            file["version"] = "9"
            raise URLError("fixture connection dropped after grant")
        else:
            raise AssertionError(f"unexpected request: {method} {url.path}")
        return BytesIO(json.dumps(response).encode())

    session = DriveSession("fixture-token")
    manifest = {verb["name"]: set(verb["returns"]) for verb in load_manifest()["verbs"]}
    covered = set()
    metadata = {"file_id": "file1", "name": file["name"], "mime_type": "application/pdf",
                "version": "7", "modified_time": file["modifiedTime"], "url": file_url}

    def run(verb, params, **approval):
        return session.execute({"verb": verb, "params": params}, **approval)

    def result(verb, response):
        assert response["status"] == "success" and response["verb"] == verb, response
        assert set(response["data"]) == manifest[verb]
        covered.add(verb)
        return response["data"]

    preview_verb, share_verb = "share.preview_link", "share.create_link"
    with patch("openverb_cloud_drive.google_drive._OPENER.open", side_effect=respond):
        search = "file.search"
        assert result(search, run(search, {"name": "O'Brien", "page_token": "prior"})) == {
            "files": [metadata], "next_page_token": "next",
        }
        listing = "folder.list_items"
        assert result(listing, run(listing, {"folder_id": "root"})) == {
            "files": [metadata], "next_page_token": "",
        }
        version = "file.get_version"
        assert result(version, run(version, {"file_id": "file1"})) == {"file": metadata}
        assert run(version, {"file_id": "../files"})["status"] == "error"
        assert run(preview_verb, {"file_id": "root", "recipient": recipient})["status"] == "error"

        preview_params = {"file_id": "file1", "recipient": recipient}
        preview = result(preview_verb, run(preview_verb, preview_params))
        assert preview == {"preview_id": preview["preview_id"], "file": metadata,
                           "recipient": recipient, "role": "reader"}
        params = {"preview_id": preview["preview_id"]}
        assert run(share_verb, params, approved_preview_id="wrong") == {
            "verb": share_verb, "status": "needs_confirmation", "data": preview,
        }
        assert not any(method == "POST" for method, _ in requests)
        file["version"] = "8"
        stale = run(share_verb, params, approved_preview_id=preview["preview_id"])
        assert stale["status"] == "error" and "changed since preview" in stale["error_message"]
        assert not any(method == "POST" for method, _ in requests)

        new_preview = result(preview_verb, run(preview_verb, preview_params))
        new_id = new_preview["preview_id"]
        params = {"preview_id": new_id}
        permissions.append({**permission, "role": "writer"})
        existing = run(share_verb, params, approved_preview_id=new_id)
        assert existing["status"] == "error" and "different Drive permission" in existing["error_message"]
        assert not any(method == "POST" for method, _ in requests)
        permissions.clear()
        uncertain = run(share_verb, params, approved_preview_id=new_id)
        assert uncertain["status"] == "error" and "could not be completed" in uncertain["error_message"]
        assert result(share_verb, run(share_verb, params, approved_preview_id=new_id)) == {
            "file_id": "file1", "recipient": recipient, "permission_id": "permission1", "url": file_url,
        }
        assert run(share_verb, params, approved_preview_id=new_id)["status"] == "error"
    assert covered == set(manifest)
    assert [path for method, path in requests if method == "POST"] == ["/drive/v3/files/file1/permissions"]
    print("Verified Drive discovery, exact approval, stale previews, and reader-grant recovery.")


if __name__ == "__main__":
    main()
