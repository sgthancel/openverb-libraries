"""OpenVerb actions for the Google Drive API."""

from email.message import EmailMessage
import json
import re
from threading import Lock
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import uuid4

from openverb import create_executor, load_library

from . import load_manifest


API = "https://www.googleapis.com/drive/v3"
DRIVE_ID = re.compile(r"[A-Za-z0-9_-]+")
FILE_FIELDS = "id,name,mimeType,version,modifiedTime,webViewLink,trashed"
PERMISSION_FIELDS = "id,type,role,emailAddress,deleted"
SHARE = "share.create_link"
FOLDER = "application/vnd.google-apps.folder"
SHORTCUT = "application/vnd.google-apps.shortcut"


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OPENER = build_opener(_NoRedirect())


def _file_path(file_id):
    if not isinstance(file_id, str) or not DRIVE_ID.fullmatch(file_id):
        raise ValueError("expected a Google Drive file or folder ID")
    return f"/files/{file_id}"


def _literal(value):
    return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"


def _metadata(file):
    return {
        "file_id": file["id"], "name": file["name"], "mime_type": file["mimeType"],
        "version": file.get("version", ""), "modified_time": file.get("modifiedTime", ""),
        "url": file.get("webViewLink", ""),
    }


def _recipient(value):
    if not isinstance(value, str):
        raise ValueError("expected a single recipient email address")
    message = EmailMessage()
    message["To"] = value
    addresses = message["To"]
    if addresses.defects or len(addresses.addresses) != 1 or not addresses.addresses[0].domain:
        raise ValueError("expected a single recipient email address")
    return addresses.addresses[0].addr_spec


class DriveSession:
    """Use a Google Drive access token supplied by the host."""

    def __init__(self, access_token):
        if not isinstance(access_token, str) or not access_token or any(c.isspace() for c in access_token):
            raise ValueError("expected a Google Drive OAuth access token")
        self._access_token = access_token
        self._previews = {}
        self._attempted = set()
        self._lock = Lock()
        self._executor = create_executor(load_library(load_manifest()))
        for name, handler in {
            "file.search": self._search,
            "folder.list_items": self._list_folder,
            "file.get_version": self._version,
            "share.preview_link": self._preview,
            SHARE: self._share,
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
            if action["verb"] == SHARE:
                preview_id = params.get("preview_id")
                if set(params) != {"preview_id"} or not isinstance(preview_id, str) or preview_id not in self._previews:
                    return {"verb": SHARE, "status": "error", "error_message": "unknown share preview"}
                if preview_id != approved_preview_id:
                    return {"verb": SHARE, "status": "needs_confirmation", "data": {
                        "preview_id": preview_id, **self._preview_data(preview_id),
                    }}
            return self._executor.execute(action)

    def _request(self, path, *, query, payload=None):
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        request = Request(API + path + "?" + urlencode(query), data=data, headers={
            "Authorization": f"Bearer {self._access_token}",
            "Accept": "application/json",
            "Content-Type": "application/json",
        })
        try:
            with _OPENER.open(request, timeout=15) as response:
                return json.load(response)
        except HTTPError as exc:
            exc.close()
            raise ValueError(f"Google Drive API returned HTTP {exc.code}") from None
        except (URLError, TimeoutError):
            raise ValueError("Google Drive API request could not be completed") from None

    def _list(self, condition, page_token):
        if not isinstance(page_token, str):
            raise ValueError("page_token must be a string")
        query = {
            "q": f"trashed = false and {condition}", "pageSize": 50, "orderBy": "modifiedTime desc",
            "fields": f"nextPageToken,files({FILE_FIELDS})",
        }
        if page_token:
            query["pageToken"] = page_token
        response = self._request("/files", query=query)
        return {"files": [_metadata(file) for file in response.get("files", ())],
                "next_page_token": response.get("nextPageToken", "")}

    def _search(self, name, page_token=""):
        if not isinstance(name, str) or not name.strip():
            raise ValueError("expected a nonempty file name prefix")
        return self._list(f"name contains {_literal(name)}", page_token)

    def _list_folder(self, folder_id, page_token=""):
        folder = self._get_file(folder_id)
        if folder["mimeType"] != FOLDER:
            raise ValueError("selected item is not a folder")
        return self._list(f"{_literal(folder['id'])} in parents", page_token)

    def _get_file(self, file_id):
        file = self._request(_file_path(file_id), query={"fields": FILE_FIELDS})
        if file.get("trashed"):
            raise ValueError("selected item is in the trash")
        return file

    def _version(self, file_id):
        return {"file": _metadata(self._get_file(file_id))}

    def _preview_data(self, preview_id):
        file, recipient = self._previews[preview_id]
        return {"file": dict(file), "recipient": recipient, "role": "reader"}

    def _preview(self, file_id, recipient):
        recipient = _recipient(recipient)
        file = _metadata(self._get_file(file_id))
        if file["mime_type"] in (FOLDER, SHORTCUT) or not file["version"] or not file["url"]:
            raise ValueError("share previews require a file with a current version and a web link")
        preview_id = uuid4().hex
        self._previews[preview_id] = (file, recipient)
        return {"preview_id": preview_id, **self._preview_data(preview_id)}

    def _reader_permission(self, path, recipient):
        query = {"fields": f"nextPageToken,permissions({PERMISSION_FIELDS})", "pageSize": 100}
        seen = set()
        while True:
            response = self._request(path, query=query)
            for permission in response.get("permissions", ()):
                if (
                    permission.get("type") == "user" and not permission.get("deleted")
                    and permission.get("emailAddress", "").casefold() == recipient.casefold()
                ):
                    if permission.get("role") != "reader":
                        raise ValueError("recipient already has a different Drive permission")
                    return permission
            token = response.get("nextPageToken")
            if not token:
                return None
            if token in seen:
                raise ValueError("Drive returned a repeated permissions page token")
            seen.add(token)
            query["pageToken"] = token

    def _share(self, preview_id):
        reviewed, recipient = self._previews[preview_id]
        file = _metadata(self._get_file(reviewed["file_id"]))
        path = _file_path(reviewed["file_id"]) + "/permissions"
        if file != reviewed and preview_id not in self._attempted:
            raise ValueError("file metadata changed since preview; create a new preview")
        permission = self._reader_permission(path, recipient)
        if permission is None:
            if file != reviewed:
                raise ValueError("file metadata changed since preview; create a new preview")
            self._attempted.add(preview_id)
            permission = self._request(
                path, query={"fields": PERMISSION_FIELDS, "sendNotificationEmail": "false"},
                payload={"type": "user", "role": "reader", "emailAddress": recipient},
            )
            if (
                permission.get("type") != "user" or permission.get("role") != "reader"
                or permission.get("emailAddress", "").casefold() != recipient.casefold()
            ):
                raise ValueError("Drive did not confirm the approved reader permission")
        permission_id = permission["id"]
        del self._previews[preview_id]
        self._attempted.discard(preview_id)
        return {"file_id": file["file_id"], "recipient": recipient, "permission_id": permission_id, "url": file["url"]}
