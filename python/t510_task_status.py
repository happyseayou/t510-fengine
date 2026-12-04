"""File-backed, read-only task status. Never controls a worker or Vivado.

Only explicitly registered evidence directories under build/ are visible.
Final results win over progress; a running label requires the same OS process,
not merely a PID that may have been reused since the task was submitted.
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path

FORMAT = "T510_TASK_V1"
IDENTIFIER = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,159}\Z")
TERMINAL = {"PASS", "FAIL", "CANCELLED", "BUILT_PENDING_REVIEW"}


def timestamp(seconds):
    return datetime.fromtimestamp(seconds, timezone.utc).isoformat()


def atomic_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    with temporary.open("w") as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)


def process_identity(pid):
    try:
        base = Path("/proc") / str(int(pid))
        # comm can itself contain spaces and parentheses.
        fields = (base / "stat").read_text().rsplit(") ", 1)[1].split()
        if fields[0] == "Z":
            return None
        command = (base / "cmdline").read_bytes()
        if not command:
            return None
        return {"pid": int(pid), "start_ticks": fields[19],
                "command_sha256": hashlib.sha256(command).hexdigest()}
    except (OSError, ValueError, IndexError):
        return None


def confined(base, relative):
    path = (Path(base) / relative).resolve()
    if not path.is_relative_to(Path(base).resolve()):
        raise ValueError("evidence path escapes registered directory")
    return path


def read_json(path):
    path = Path(path)
    if path.stat().st_size > 2 * 1024 * 1024:
        raise ValueError("status document too large")
    value = json.loads(path.read_text())
    if not isinstance(value, dict):
        raise ValueError("status document must be an object")
    return value


def registry_path(root):
    return Path(root) / "build/task-monitor/registry.json"


def register(root, directory, title, kind, plan, scope, *, task_id=None,
             pid=None, started_at=None, review_file=None):
    root = Path(root).resolve()
    directory = Path(directory).resolve()
    if not directory.is_relative_to(root / "build"):
        raise ValueError("task evidence must be under repository build/")
    task_id = task_id or directory.name
    if not IDENTIFIER.fullmatch(task_id):
        raise ValueError("invalid task identity")
    if not plan or any(not isinstance(s, dict) or not IDENTIFIER.fullmatch(s.get("id", ""))
                       or not isinstance(s.get("label"), str) for s in plan):
        raise ValueError("explicit ordered step plan required")
    if len({s["id"] for s in plan}) != len(plan):
        raise ValueError("duplicate planned step")
    manifest = {"format": FORMAT, "id": task_id, "title": title, "kind": kind,
                "scope": scope, "plan": plan, "started_at": started_at or time.time(),
                "process": process_identity(pid) if pid else None}
    if review_file:
        review = confined(directory, review_file)
        manifest["review_file"] = str(review.relative_to(directory))
    path = registry_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        registry = read_json(path) if path.exists() else {"tasks": []}
        relative = str(directory.relative_to(root))
        prior = next((r for r in registry["tasks"] if r["id"] == task_id), None)
        if prior is not None:
            if prior['directory'] != relative:
                raise ValueError("task identity already registered differently")
            existing = read_json(directory / "task.json")
            if any(existing.get(k) != manifest[k]
                    for k in ("id", "title", "kind", "scope", "plan")):
                raise ValueError("task identity already registered differently")
            return existing
        if (directory / "task.json").exists():
            raise ValueError("unregistered task manifest already exists")
        directory.mkdir(parents=True, exist_ok=True)
        atomic_json(directory / "task.json", manifest)
        registry["tasks"].append({"id": task_id, "directory": relative})
        atomic_json(path, registry)
    return manifest


class TaskStore:
    def __init__(self, root):
        self.root = Path(root).resolve()

    def entries(self):
        path = registry_path(self.root)
        return read_json(path)["tasks"] if path.exists() else []

    def directory(self, task_id):
        if not IDENTIFIER.fullmatch(task_id):
            raise KeyError(task_id)
        for entry in self.entries():
            if entry["id"] == task_id:
                path = confined(self.root / "build", str(Path(entry["directory"]).relative_to("build")))
                return path
        raise KeyError(task_id)

    def snapshot(self, task_id, now=None):
        now = time.time() if now is None else now
        directory = self.directory(task_id)
        manifest = read_json(directory / "task.json")
        if manifest.get("format") != FORMAT or manifest.get("id") != task_id:
            raise ValueError("task manifest identity mismatch")
        plan = manifest["plan"]
        result = progress = None
        read_error = None
        for name in ("progress", "result"):
            path = confined(directory, name + ".json")
            if path.exists():
                try:
                    value = read_json(path)
                    if name == "result":
                        result = value
                    else:
                        progress = value
                except (ValueError, OSError) as exc:
                    read_error = f"{name}.json暂不可读：{exc}"
        records = (result or {}).get("steps", (progress or {}).get("completed_steps", []))
        completed = {s["name"]: s for s in records}
        planned = {s["id"] for s in plan}
        current = (progress or {}).get("step")
        error = (result or {}).get("error")
        status = "UNCONFIRMED"
        if result and result.get("status") in TERMINAL:
            status = result["status"]
            if status == "PASS" and (set(completed) != planned or len(records) != len(plan)
                    or any(s.get("returncode") != 0 for s in records)):
                status = "UNCONFIRMED"
                error = "结果声称通过，但完成清单与计划不一致"
        elif read_error:
            status = "UNAVAILABLE"
            error = read_error
        elif manifest.get("process"):
            alive = process_identity(manifest["process"]["pid"]) == manifest["process"]
            status = "RUNNING" if alive and (progress or {}).get("state") == "RUNNING" else "INTERRUPTED" if not alive else "UNCONFIRMED"
            if status == "INTERRUPTED":
                error = "任务进程已退出，未留下最终结果；不能判为通过"
        failed = (result or {}).get("failed_step")
        if status == "FAIL" and not failed:
            failed = next((s["name"] for s in records if s.get("returncode") != 0), None)
            failed = failed or (records[-1]["name"] if records else current)
        steps = []
        for step in plan:
            name = step["id"]
            state = "PASS" if name in completed and completed[name].get("returncode") == 0 else "PENDING"
            if name == failed:
                state = "FAIL"
            elif name in completed and completed[name].get("returncode") != 0:
                state = "FAIL"
            elif status == "RUNNING" and name == current:
                state = "RUNNING"
            elif state == "PENDING" and status in {"FAIL", "INTERRUPTED", "CANCELLED"}:
                state = "NOT_RUN"
            steps.append({**step, "state": state,
                          "log_available": confined(directory, name + ".log").is_file()})
        updated = max((p.stat().st_mtime for p in (directory / "progress.json", directory / "result.json") if p.exists()), default=manifest["started_at"])
        review = None
        if manifest.get("review_file"):
            path = confined(directory, manifest["review_file"])
            if path.exists():
                review = read_json(path)
        tests = [s for s in steps if s.get("role") == "test"]
        return {"id": task_id, "title": manifest["title"], "kind": manifest["kind"],
                "scope": manifest["scope"], "status": status, "error": error,
                "current_step": next((s["label"] for s in steps if s["state"] == "RUNNING"), None),
                "current_detail": (progress or {}).get("detail"),
                "completed": sum(s["state"] == "PASS" for s in steps), "total": len(steps),
                "tests_passed": sum(s["state"] == "PASS" for s in tests), "tests_total": len(tests),
                "started_at": timestamp(manifest["started_at"]), "updated_at": timestamp(updated),
                "update_age_seconds": max(0, round(now - updated)),
                "duration_seconds": max(0, round((now if status == "RUNNING" else updated) - manifest["started_at"])),
                "steps": steps, "review": review,
                "queue_log_available": confined(directory, "queue.log").is_file(),
                "has_result": result is not None}

    def snapshot_all(self):
        tasks = []
        for entry in self.entries():
            try:
                tasks.append(self.snapshot(entry["id"]))
            except (ValueError, OSError, KeyError, TypeError) as exc:
                tasks.append({"id": entry["id"], "title": entry["id"],
                              "status": "UNAVAILABLE", "error": str(exc), "steps": []})
        tasks.sort(key=lambda t: t.get("started_at", ""), reverse=True)
        return {"generated_at": timestamp(time.time()), "read_only": True, "tasks": tasks}

    def log(self, task_id, step):
        directory = self.directory(task_id)
        manifest = read_json(directory / "task.json")
        allowed = {s["id"] for s in manifest["plan"]} | {"queue"}
        if step not in allowed:
            raise KeyError(step)
        path = confined(directory, step + ".log")
        if not path.is_file():
            return {"available": False, "text": "日志尚未生成", "truncated": False}
        size = path.stat().st_size
        with path.open("rb") as stream:
            stream.seek(max(0, size - 65536))
            data = stream.read(65536)
        return {"available": True, "text": data.decode("utf-8", errors="replace"),
                "truncated": size > len(data), "updated_at": timestamp(path.stat().st_mtime)}

    def evidence(self, task_id, name):
        if name not in {"result", "progress", "review"}:
            raise KeyError(name)
        directory = self.directory(task_id)
        filename = name + ".json"
        if name == "review":
            filename = read_json(directory / "task.json").get("review_file")
            if not filename:
                raise KeyError(name)
        return read_json(confined(directory, filename))
