"""Track projects, milestones, dependency-aware tasks and change history."""

from contextlib import contextmanager
from datetime import date, datetime, timezone
import json
from pathlib import Path
import sqlite3

from openverb import create_executor, load_library

from . import load_manifest


STATUSES = ("todo", "in_progress", "done")


def require_text(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Expected nonempty {field}.")
    return value


def optional_date(value):
    if value is not None and (not isinstance(value, str) or date.fromisoformat(value).isoformat() != value):
        raise ValueError("Expected a date in YYYY-MM-DD format.")
    return value


def page_arguments(limit, offset):
    if type(limit) is not int or not 1 <= limit <= 1000 or type(offset) is not int or not 0 <= offset <= 9_007_199_254_740_991:
        raise ValueError("Expected limit from 1 to 1000 and nonnegative offset.")
    return limit + 1, offset


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


class ProjectSession:
    """Manage a host-owned SQLite project database through OpenVerb."""

    def __init__(self, database):
        if not str(database) or str(database) == ":memory:":
            raise ValueError("Choose a persistent SQLite database file.")
        self._database = Path(database).absolute()
        with self._connect(write=True) as connection:
            connection.execute("""
                CREATE TABLE IF NOT EXISTS pm_projects (
                    project_id TEXT PRIMARY KEY NOT NULL, name TEXT NOT NULL,
                    description TEXT NOT NULL, created_at TEXT NOT NULL
                )
            """)
            connection.execute("""
                CREATE TABLE IF NOT EXISTS pm_milestones (
                    milestone_id TEXT PRIMARY KEY NOT NULL, project_id TEXT NOT NULL REFERENCES pm_projects(project_id),
                    name TEXT NOT NULL, due_date TEXT, created_at TEXT NOT NULL
                )
            """)
            connection.execute("""
                CREATE TABLE IF NOT EXISTS pm_tasks (
                    sequence INTEGER PRIMARY KEY, task_id TEXT UNIQUE NOT NULL,
                    project_id TEXT NOT NULL REFERENCES pm_projects(project_id),
                    milestone_id TEXT REFERENCES pm_milestones(milestone_id),
                    title TEXT NOT NULL, description TEXT NOT NULL, due_date TEXT,
                    initial_assignee_id TEXT, assignee_id TEXT,
                    status TEXT NOT NULL CHECK(status IN ('todo','in_progress','done')),
                    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
                )
            """)
            connection.execute("""
                CREATE TABLE IF NOT EXISTS pm_dependencies (
                    task_id TEXT NOT NULL REFERENCES pm_tasks(task_id),
                    predecessor_id TEXT NOT NULL REFERENCES pm_tasks(task_id),
                    PRIMARY KEY(task_id,predecessor_id), CHECK(task_id<>predecessor_id)
                )
            """)
            connection.execute("""
                CREATE TABLE IF NOT EXISTS pm_changes (
                    sequence INTEGER PRIMARY KEY, change_id TEXT UNIQUE NOT NULL,
                    task_id TEXT NOT NULL REFERENCES pm_tasks(task_id), actor_id TEXT NOT NULL,
                    kind TEXT NOT NULL, payload_json TEXT NOT NULL, previous_json TEXT NOT NULL,
                    recorded_at TEXT NOT NULL
                )
            """)
            connection.execute("CREATE INDEX IF NOT EXISTS pm_tasks_project ON pm_tasks(project_id,status)")
            connection.execute("CREATE INDEX IF NOT EXISTS pm_tasks_milestone ON pm_tasks(milestone_id,status)")
            connection.execute("CREATE INDEX IF NOT EXISTS pm_dependencies_predecessor ON pm_dependencies(predecessor_id)")
            connection.execute("CREATE INDEX IF NOT EXISTS pm_changes_task ON pm_changes(task_id,sequence)")
        self._executor = create_executor(load_library(load_manifest()))
        for verb, handler in {
            "project.create": self._create_project, "project.list": self._list_projects,
            "project.summary": self._summary, "milestone.create": self._create_milestone,
            "milestone.list": self._list_milestones, "task.create": self._create_task,
            "task.get": self._get_task, "task.list": self._list_tasks, "task.assign": self._assign,
            "task.depend": self._depend, "task.transition": self._transition, "task.history": self._history,
        }.items():
            self._executor.register(verb, self._wrap(verb, handler))

    @contextmanager
    def _connect(self, *, write=False):
        connection = sqlite3.connect(self._database, timeout=10)
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            with connection:
                yield connection
        finally:
            connection.close()

    @staticmethod
    def _wrap(verb, handler):
        def run(params):
            return {"verb": verb, "status": "success", "data": handler(**params)}
        return run

    def execute(self, action):
        if not isinstance(action, dict) or not isinstance(action.get("verb"), str):
            return {"status": "error", "error_message": "expected an action with a verb"}
        if not isinstance(action.get("params", {}), dict):
            return {"status": "error", "error_message": "expected a parameter object"}
        return self._executor.execute(action)

    @staticmethod
    def _now():
        return datetime.now(timezone.utc).isoformat(timespec="milliseconds")

    @staticmethod
    def _project(connection, project_id):
        require_text(project_id, "project ID")
        row = connection.execute("SELECT * FROM pm_projects WHERE project_id=?", (project_id,)).fetchone()
        if row is None:
            raise ValueError("Unknown project.")
        return dict(row)

    @staticmethod
    def _milestone(connection, milestone_id, project_id):
        require_text(milestone_id, "milestone ID")
        row = connection.execute("SELECT * FROM pm_milestones WHERE milestone_id=? AND project_id=?",
                                 (milestone_id, project_id)).fetchone()
        if row is None:
            raise ValueError("Unknown milestone in this project.")
        return dict(row)

    @staticmethod
    def _task(connection, task_id):
        require_text(task_id, "task ID")
        row = connection.execute("SELECT * FROM pm_tasks WHERE task_id=?", (task_id,)).fetchone()
        if row is None:
            raise ValueError("Unknown task.")
        dependencies = connection.execute("""
            SELECT d.predecessor_id,t.status FROM pm_dependencies d JOIN pm_tasks t ON t.task_id=d.predecessor_id
            WHERE d.task_id=? ORDER BY d.predecessor_id
        """, (task_id,)).fetchall()
        pending = [dependency["predecessor_id"] for dependency in dependencies if dependency["status"] != "done"]
        return {**dict(row), "dependencies": [dependency["predecessor_id"] for dependency in dependencies],
                "incomplete_dependencies": pending, "ready": row["status"] == "todo" and not pending}

    def _create_project(self, project_id, name, description):
        fields = {"project_id": require_text(project_id, "project ID"), "name": require_text(name, "project name"),
                  "description": require_text(description, "description")}
        with self._connect(write=True) as connection:
            inserted = connection.execute("""
                INSERT INTO pm_projects(project_id,name,description,created_at)
                VALUES(?,?,?,?) ON CONFLICT(project_id) DO NOTHING
            """, (*fields.values(), self._now()))
            project = self._project(connection, project_id)
            if any(project[key] != value for key, value in fields.items()):
                raise ValueError("Project ID already belongs to a different project.")
            return {"project": project, "created": inserted.rowcount == 1}

    def _list_projects(self, limit=50, offset=0):
        with self._connect() as connection:
            rows = connection.execute("SELECT * FROM pm_projects ORDER BY project_id LIMIT ? OFFSET ?",
                                      page_arguments(limit, offset)).fetchall()
        return {"projects": [dict(row) for row in rows[:limit]], "truncated": len(rows) > limit}

    def _summary(self, project_id):
        with self._connect() as connection:
            project = self._project(connection, project_id)
            counts = dict.fromkeys(STATUSES, 0)
            for row in connection.execute("SELECT status,COUNT(*) AS count FROM pm_tasks WHERE project_id=? GROUP BY status", (project_id,)):
                counts[row["status"]] = row["count"]
            ready = connection.execute("""
                SELECT COUNT(*) FROM pm_tasks t WHERE t.project_id=? AND t.status='todo'
                AND NOT EXISTS (
                    SELECT 1 FROM pm_dependencies d JOIN pm_tasks p ON p.task_id=d.predecessor_id
                    WHERE d.task_id=t.task_id AND p.status<>'done'
                )
            """, (project_id,)).fetchone()[0]
            milestones = connection.execute("SELECT COUNT(*) FROM pm_milestones WHERE project_id=?", (project_id,)).fetchone()[0]
        return {"project": project, "task_counts": counts, "ready_count": ready, "milestone_count": milestones}

    def _create_milestone(self, milestone_id, project_id, name, due_date=None):
        fields = {"milestone_id": require_text(milestone_id, "milestone ID"), "project_id": project_id,
                  "name": require_text(name, "milestone name"), "due_date": optional_date(due_date)}
        with self._connect(write=True) as connection:
            self._project(connection, project_id)
            inserted = connection.execute("""
                INSERT INTO pm_milestones(milestone_id,project_id,name,due_date,created_at)
                VALUES(?,?,?,?,?) ON CONFLICT(milestone_id) DO NOTHING
            """, (*fields.values(), self._now()))
            milestone = self._milestone(connection, milestone_id, project_id)
            if any(milestone[key] != value for key, value in fields.items()):
                raise ValueError("Milestone ID already belongs to a different milestone.")
            return {"milestone": milestone, "created": inserted.rowcount == 1}

    def _list_milestones(self, project_id, limit=50, offset=0):
        with self._connect() as connection:
            self._project(connection, project_id)
            rows = connection.execute("""
                SELECT m.*, COUNT(t.task_id) AS task_count,
                    COUNT(CASE WHEN t.status='done' THEN 1 END) AS done_count
                FROM pm_milestones m LEFT JOIN pm_tasks t ON t.milestone_id=m.milestone_id
                WHERE m.project_id=? GROUP BY m.milestone_id ORDER BY m.milestone_id LIMIT ? OFFSET ?
            """, (project_id, *page_arguments(limit, offset))).fetchall()
        milestones = [{**dict(row), "complete": row["task_count"] > 0 and row["task_count"] == row["done_count"]}
                      for row in rows[:limit]]
        return {"milestones": milestones, "truncated": len(rows) > limit}

    def _create_task(self, task_id, project_id, title, description, milestone_id=None, assignee_id=None, due_date=None):
        if assignee_id is not None:
            require_text(assignee_id, "assignee ID")
        fields = {"task_id": require_text(task_id, "task ID"), "project_id": project_id,
                  "milestone_id": milestone_id, "title": require_text(title, "task title"),
                  "description": require_text(description, "description"), "due_date": optional_date(due_date),
                  "initial_assignee_id": assignee_id}
        now = self._now()
        with self._connect(write=True) as connection:
            self._project(connection, project_id)
            if milestone_id is not None:
                self._milestone(connection, milestone_id, project_id)
            inserted = connection.execute("""
                INSERT INTO pm_tasks(task_id,project_id,milestone_id,title,description,due_date,
                                     initial_assignee_id,assignee_id,status,created_at,updated_at)
                VALUES(?,?,?,?,?,?,?,?,'todo',?,?) ON CONFLICT(task_id) DO NOTHING
            """, (*fields.values(), assignee_id, now, now))
            task = self._task(connection, task_id)
            if any(task[key] != value for key, value in fields.items()):
                raise ValueError("Task ID already belongs to a different task.")
            return {"task": task, "created": inserted.rowcount == 1}

    def _get_task(self, task_id):
        with self._connect() as connection:
            return {"task": self._task(connection, task_id)}

    def _list_tasks(self, project_id, status=None, milestone_id=None, assignee_id=None, limit=50, offset=0):
        if status is not None and status not in STATUSES:
            raise ValueError("Unknown task status.")
        if assignee_id is not None:
            require_text(assignee_id, "assignee ID")
        with self._connect() as connection:
            self._project(connection, project_id)
            if milestone_id is not None:
                self._milestone(connection, milestone_id, project_id)
            rows = connection.execute("""
                SELECT task_id FROM pm_tasks WHERE project_id=? AND (? IS NULL OR status=?)
                  AND (? IS NULL OR milestone_id=?) AND (? IS NULL OR assignee_id=?)
                ORDER BY sequence LIMIT ? OFFSET ?
            """, (project_id, status, status, milestone_id, milestone_id, assignee_id, assignee_id,
                  *page_arguments(limit, offset))).fetchall()
            tasks = [self._task(connection, row["task_id"]) for row in rows[:limit]]
        return {"tasks": tasks, "truncated": len(rows) > limit}

    @staticmethod
    def _decode_change(row):
        change = dict(row)
        change["payload"] = json.loads(change.pop("payload_json"))
        change["previous"] = json.loads(change.pop("previous_json"))
        return change

    def _record_change(self, task_id, change_id, actor_id, kind, payload, update):
        require_text(change_id, "change ID")
        require_text(actor_id, "actor ID")
        encoded = encode(payload)
        with self._connect(write=True) as connection:
            task = self._task(connection, task_id)
            existing = connection.execute("SELECT * FROM pm_changes WHERE change_id=?", (change_id,)).fetchone()
            if existing is not None:
                if (existing["task_id"], existing["actor_id"], existing["kind"], existing["payload_json"]) != (
                    task_id, actor_id, kind, encoded
                ):
                    raise ValueError("Change ID already belongs to a different task change.")
                return {"task": task, "change": self._decode_change(existing), "created": False}
            previous = update(connection, task)
            now = self._now()
            connection.execute("UPDATE pm_tasks SET updated_at=? WHERE task_id=?", (now, task_id))
            connection.execute("""
                INSERT INTO pm_changes(change_id,task_id,actor_id,kind,payload_json,previous_json,recorded_at)
                VALUES(?,?,?,?,?,?,?)
            """, (change_id, task_id, actor_id, kind, encoded, encode(previous), now))
            change = connection.execute("SELECT * FROM pm_changes WHERE change_id=?", (change_id,)).fetchone()
            return {"task": self._task(connection, task_id), "change": self._decode_change(change), "created": True}

    def _assign(self, task_id, change_id, actor_id, assignee_id=None):
        if assignee_id is not None:
            require_text(assignee_id, "assignee ID")

        def update(connection, task):
            connection.execute("UPDATE pm_tasks SET assignee_id=? WHERE task_id=?", (assignee_id, task_id))
            return {"assignee_id": task["assignee_id"]}

        return self._record_change(task_id, change_id, actor_id, "assignment", {"assignee_id": assignee_id}, update)

    def _depend(self, task_id, change_id, actor_id, predecessor_id, remove=False):
        require_text(predecessor_id, "predecessor ID")
        if type(remove) is not bool:
            raise ValueError("remove must be boolean.")

        def update(connection, task):
            predecessor = self._task(connection, predecessor_id)
            if predecessor_id == task_id or predecessor["project_id"] != task["project_id"]:
                raise ValueError("Dependency must be another task in the same project.")
            present = predecessor_id in task["dependencies"]
            if present == (not remove):
                return {"present": present}
            if task["status"] != "todo":
                raise ValueError("Only todo tasks can change prerequisites.")
            if remove:
                connection.execute("DELETE FROM pm_dependencies WHERE task_id=? AND predecessor_id=?", (task_id, predecessor_id))
            else:
                cycle = connection.execute("""
                    WITH RECURSIVE ancestors(id) AS (
                        SELECT predecessor_id FROM pm_dependencies WHERE task_id=?
                        UNION
                        SELECT d.predecessor_id FROM pm_dependencies d JOIN ancestors a ON d.task_id=a.id
                    )
                    SELECT 1 FROM ancestors WHERE id=?
                """, (predecessor_id, task_id)).fetchone()
                if cycle is not None:
                    raise ValueError("Dependency would create a cycle.")
                connection.execute("INSERT INTO pm_dependencies(task_id,predecessor_id) VALUES(?,?)", (task_id, predecessor_id))
            return {"present": present}

        return self._record_change(task_id, change_id, actor_id, "dependency",
                                   {"predecessor_id": predecessor_id, "remove": remove}, update)

    def _transition(self, task_id, change_id, actor_id, status, reason):
        require_text(reason, "transition reason")
        if status not in STATUSES:
            raise ValueError("Unknown task status.")

        def update(connection, task):
            if status == task["status"]:
                return {"status": task["status"]}
            if task["status"] == "done" and status != "todo":
                raise ValueError("Reopen completed tasks to todo.")
            if status in ("in_progress", "done") and task["incomplete_dependencies"]:
                raise ValueError("Task prerequisites are incomplete.")
            if task["status"] == "done" and connection.execute("""
                SELECT 1 FROM pm_dependencies d JOIN pm_tasks t ON t.task_id=d.task_id
                WHERE d.predecessor_id=? AND t.status IN ('in_progress','done') LIMIT 1
            """, (task_id,)).fetchone():
                raise ValueError("Reopen active dependent tasks before reopening this prerequisite.")
            connection.execute("UPDATE pm_tasks SET status=? WHERE task_id=?", (status, task_id))
            return {"status": task["status"]}

        return self._record_change(task_id, change_id, actor_id, "transition", {"status": status, "reason": reason}, update)

    def _history(self, task_id, limit=50, offset=0):
        with self._connect() as connection:
            self._task(connection, task_id)
            rows = connection.execute("""
                SELECT * FROM pm_changes WHERE task_id=? ORDER BY sequence LIMIT ? OFFSET ?
            """, (task_id, *page_arguments(limit, offset))).fetchall()
        return {"changes": [self._decode_change(row) for row in rows[:limit]], "truncated": len(rows) > limit}
