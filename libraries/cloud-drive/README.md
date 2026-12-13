# OpenVerb Cloud Drive

OpenVerb actions for finding and sharing Google Drive files.

The Google Drive adapter uses the published Python OpenVerb executor. Create a `DriveSession` with a host-provided Google OAuth access token. Enable the Drive API and choose a [Drive OAuth scope](https://developers.google.com/workspace/drive/api/guides/api-specific-auth) appropriate to the files the app can manage. The `drive.file` scope limits the full workflow to files the app can access. The host handles OAuth and keeps credentials outside verb inputs.

| Verb | What it does |
| --- | --- |
| `file.search` | Searches file-name prefixes and returns paginated metadata. |
| `folder.list_items` | Lists direct folder children, including folders. |
| `file.get_version` | Reads the current opaque Drive version and metadata. |
| `share.preview_link` | Shows the file version, destination email address, and proposed reader role. |
| `share.create_link` | Grants the reviewed recipient reader access and returns the file URL. |

Approve by passing `approved_preview_id` as a trusted host argument to `execute`. The session rechecks the file metadata and requests a user-specific reader permission with email notifications disabled. An existing reader permission can be reused, and a different permission for the same user is left as-is. The file check and grant are separate Drive API requests. This pilot targets My Drive, covers individual files for sharing, and leaves shared-drive and public-link management outside the adapter.

```sh
python -m pip install ./libraries/cloud-drive
python libraries/cloud-drive/examples/demo.py
```
