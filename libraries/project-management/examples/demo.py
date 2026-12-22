"""Verify the installed Project Management package with persistent project records."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

from openverb_project_management import load_manifest
from openverb_project_management.project_management import ProjectSession


def main():
    with TemporaryDirectory() as folder:
        database = Path(folder) / "projects.sqlite"
        session = ProjectSession(database)
        contract = {verb["name"]: set(verb["returns"]) for verb in load_manifest()["verbs"]}

        def execute(verb, **params):
            result = session.execute({"verb": verb, "params": params})
            assert result["status"] == "success" and result["verb"] == verb, result
            assert set(result["data"]) == contract[verb]
            return result["data"]

        def error(verb, **params):
            result = session.execute({"verb": verb, "params": params})
            assert result["status"] == "error", result

        project = {"project_id": "release", "name": "Release project", "description": "Build and verify a release"}
        assert execute("project.create", **project)["created"]
        assert not execute("project.create", **project)["created"]
        error("project.create", **{**project, "name": "Changed"})
        execute("project.create", **{**project, "project_id": "other"})
        assert execute("project.list", limit=1)["truncated"]
        milestone = {"milestone_id": "launch", "project_id": "release", "name": "Launch", "due_date": "2026-04-01"}
        assert execute("milestone.create", **milestone)["created"]
        assert not execute("milestone.create", **milestone)["created"]
        error("milestone.create", **{**milestone, "milestone_id": "invalid", "due_date": "2026-02-30"})
        assert not execute("milestone.list", project_id="release")["milestones"][0]["complete"]

        tasks = {
            task_id: {"task_id": task_id, "project_id": "release", "milestone_id": "launch",
                      "title": task_id.title(), "description": f"Complete {task_id}"}
            for task_id in ("design", "build", "test")
        }
        for task in tasks.values():
            assert execute("task.create", **task)["created"]
        error("task.create", **{**tasks["test"], "title": "Changed"})
        error("task.create", **{**tasks["test"], "task_id": "wrong", "project_id": "other"})
        execute("task.create", task_id="foreign", project_id="other", title="Other", description="Other work")

        def change(verb, task_id, change_id, **params):
            return execute(verb, task_id=task_id, change_id=change_id, actor_id="manager", **params)

        change("task.assign", "build", "assign", assignee_id="developer")
        assert not change("task.assign", "build", "assign", assignee_id="developer")["created"]
        assert not execute("task.create", **tasks["build"])["created"]
        change("task.depend", "build", "build-design", predecessor_id="design")
        change("task.depend", "test", "test-build", predecessor_id="build")
        assert execute("task.get", task_id="test")["task"]["incomplete_dependencies"] == ["build"]
        assert execute("project.summary", project_id="release")["ready_count"] == 1
        error("task.depend", task_id="design", change_id="cycle", actor_id="manager", predecessor_id="test")
        error("task.depend", task_id="design", change_id="foreign", actor_id="manager", predecessor_id="foreign")
        error("task.transition", task_id="test", change_id="early", actor_id="manager", status="done", reason="Too early")
        assert execute("task.list", project_id="release", assignee_id="developer")["tasks"][0]["task_id"] == "build"
        change("task.transition", "design", "design-done", status="done", reason="Design completed")
        assert execute("task.get", task_id="build")["task"]["ready"]
        change("task.transition", "build", "build-start", status="in_progress", reason="Started")
        error("task.depend", task_id="build", change_id="remove-active", actor_id="manager", predecessor_id="design", remove=True)
        error("task.transition", task_id="design", change_id="reopen-conflict", actor_id="manager", status="todo", reason="Rework")
        change("task.transition", "build", "build-done", status="done", reason="Built")
        change("task.transition", "test", "test-done", status="done", reason="Verified")
        summary = execute("project.summary", project_id="release")
        assert summary["task_counts"] == {"todo": 0, "in_progress": 0, "done": 3}
        assert execute("milestone.list", project_id="release")["milestones"][0]["complete"]
        assert not change("task.transition", "test", "test-done", status="done", reason="Verified")["created"]
        change("task.transition", "test", "test-reopen", status="todo", reason="New test")
        change("task.depend", "test", "test-remove", predecessor_id="build", remove=True)
        assert execute("task.get", task_id="test")["task"]["dependencies"] == []
        assert not execute("milestone.list", project_id="release")["milestones"][0]["complete"]
        assert execute("task.history", task_id="test", limit=2)["truncated"]

        for task_id in ("one", "two"):
            execute("task.create", task_id=task_id, project_id="release", title=task_id, description="Concurrent task")

        def add_dependency(pair):
            worker = ProjectSession(database)
            return worker.execute({"verb": "task.depend", "params": {
                "task_id": pair[0], "predecessor_id": pair[1], "change_id": f"{pair[0]}-link", "actor_id": "manager",
            }})

        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(add_dependency, (("one", "two"), ("two", "one"))))
        assert sum(outcome["status"] == "success" for outcome in outcomes) == 1
        session = ProjectSession(database)
        assert execute("task.get", task_id="build")["task"]["status"] == "done"
        assert execute("task.get", task_id="build")["task"]["dependencies"] == ["design"]
        assert execute("project.summary", project_id="release")["task_counts"] == {"todo": 3, "in_progress": 0, "done": 2}
        assert execute("task.list", project_id="release", limit=2)["truncated"]
        assert len(execute("task.history", task_id="test")["changes"]) == 4
        error("task.get", task_id="unknown")
        print("Project Management installed-package demo passed.")


if __name__ == "__main__":
    main()
