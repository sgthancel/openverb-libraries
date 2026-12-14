# OpenVerb Workspace Patches

Preview, apply, and undo a batch of local file moves or renames in a host-selected workspace. This Node.js pilot uses the published OpenVerb runtime for policy decisions and receipts.

| Verb | Behavior |
| --- | --- |
| `patch.preview` | Validate up to 100 moves and return the exact paths and preview ID for review. |
| `patch.apply` | Recheck the paths and source fingerprints before writes. Return completed moves, any failure, and the undo manifest. |
| `patch.undo` | Reverse the latest applied moves. Return completed reversals and any remaining moves. |

Create a session with `createWorkspacePatchRuntime({ root, policy, onReceipt })`. Call `execute(request)` to preview. Display `result.moves` to the user, then pass the approved preview ID separately via `execute(request, { approvedId })` for apply. Use the same approval pattern with the returned undo ID and reverse moves. The host supplies `approvedId` after a user review and keeps it outside tool arguments.

The pilot supports regular files, distinct paths, and existing destination directories on one filesystem with hard-link support. The host must control the workspace and coordinate access with other writers. Paths are workspace-relative and use forward slashes. Directories, path aliases, symlinks, swaps, and case-only renames are outside the pilot. Existing destinations are preserved. Preview and undo state live in the session, with undo available for the latest applied patch.

A batch may stop partway on an I/O error. Inspect `failure` and `completed` in the result and offer the returned undo for completed moves. If `recoveryRequired` is true, inspect the reported source and destination before retrying. Session state is in memory and does not survive process termination.
