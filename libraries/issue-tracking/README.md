# OpenVerb Issue Tracking

OpenVerb actions for GitHub issue search and reviewed bug reports.

Use `GitHubIssuesSession(access_token, repository="owner/repo")` with the repository and credentials selected by the host. Use a [fine-grained GitHub token](https://docs.github.com/en/rest/issues/issues#create-an-issue) scoped to that repository. Issue creation needs Issues write permission, and [release lookup](https://docs.github.com/en/rest/releases/releases#get-a-release-by-tag-name) may require Contents read permission. The host obtains credentials outside action inputs.

| Verb | What it does |
| --- | --- |
| `issue.search` | Searches issue titles and bodies in the selected repository. |
| `issue.read` | Reads one issue, including its Markdown body. |
| `issue.preview_create` | Prepares the exact title and body, with an optional link to a published release. |
| `issue.create` | Creates the issue once the host approves that exact preview. |

The host passes `approved_preview_id` outside the action parameters. Review the final Markdown before approval, including any mentions or release link. If the creation response is lost, check the repository before making another preview. The adapter also rejects pull requests and issues from other repositories.

```sh
python -m pip install ./libraries/issue-tracking
python libraries/issue-tracking/examples/demo.py
```
