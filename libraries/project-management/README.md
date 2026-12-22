# OpenVerb Project Management

Manage projects, milestones, assignments, dependency-aware tasks, and progress with a persistent SQLite database.

```sh
pip install openverb-project-management
```

```python
from openverb_project_management.project_management import ProjectSession

session = ProjectSession("projects.sqlite")

def execute(verb, **params):
    return session.execute({"verb": verb, "params": params})

execute("project.create", project_id="release", name="Release", description="Prepare a release")
execute("milestone.create", milestone_id="launch", project_id="release",
        name="Launch", due_date="2026-04-01")
execute("task.create", task_id="design", project_id="release", milestone_id="launch",
        title="Design", description="Prepare the design")
execute("task.create", task_id="build", project_id="release", milestone_id="launch",
        title="Build", description="Implement the design")
execute("task.depend", task_id="build", change_id="dependency-001", actor_id="manager",
        predecessor_id="design")
print(execute("project.summary", project_id="release"))
```

| Verb | Behavior |
| --- | --- |
| `project.create`, `project.list` | Create and browse projects. |
| `project.summary` | Retrieve task status counts, ready tasks, and milestone count. |
| `milestone.create`, `milestone.list` | Register milestones and inspect their completion counts. |
| `task.create`, `task.get`, `task.list` | Create, inspect, and filter tasks. |
| `task.assign` | Assign an agent or clear the assignment by omitting the assignee. |
| `task.depend` | Add or remove a prerequisite; set remove=true to remove it. |
| `task.transition` | Move tasks between todo, in progress, and done, with a reason. |
| `task.history` | Browse the task's recorded changes. |

Projects, milestones, and original task records use stable IDs. Each task belongs to one project and optionally one milestone within that project. A task may have several prerequisites; cross-project dependencies, self-dependencies, and cycles are rejected. Todo tasks are ready when every prerequisite is done. Starting or completing a task requires completed prerequisites. Reopening a completed prerequisite requires its active or completed dependent tasks to be reopened first.

Milestone progress is calculated from its task statuses, and an empty milestone is incomplete. Task changes use stable change IDs and retain actor, previous state, requested values, and time. Identical retries return the existing change and current task; competing changes are serialized in SQLite. The host manages authenticated actor identities, project access, authorization, due dates, and storage.

Requires Python 3.11 or newer and the published OpenVerb Python package. The demo verifies progress, assignment, dependency and cycle checking, concurrent dependency changes, duplicate IDs, and persistence.
