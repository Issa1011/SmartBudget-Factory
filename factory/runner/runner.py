from datetime import datetime, timezone
import hmac
import os
from time import monotonic
from threading import Lock, Thread
from uuid import uuid4

from flask import Flask, jsonify, request

if __package__:
    from . import metrics
    from .deadline import scope, TOTAL_SECONDS
    from .agent import prepare_workspace, resume_workspace, run_task, issue9_fault_enabled
else:
    import metrics
    from deadline import scope, TOTAL_SECONDS
    from agent import prepare_workspace, resume_workspace, run_task, issue9_fault_enabled

app = Flask(__name__)

# Opgaver findes kun i hukommelsen og forsvinder ved genstart.
tasks = {}
tasks_lock = Lock()


@app.before_request
def require_api_key():
    expected = os.environ.get("RUNNER_API_KEY", "")
    if not expected:
        return jsonify({"error": "Runner API key is not configured."}), 503
    supplied = request.headers.get("X-API-Key", "")
    if not hmac.compare_digest(supplied.encode(), expected.encode()):
        return jsonify({"error": "Invalid or missing API key."}), 401


@app.get("/health")
def health():
    """Bekræft, at runneren svarer på HTTP-kald."""
    result = {"status": "ok"}
    if issue9_fault_enabled():
        result["controlled_test"] = {"issue_number": 9, "enabled": True}
    return jsonify(result)


@app.post("/tasks")
def create_task():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Request body must be a JSON object."}), 400

    issue_number = data.get("issue_number")
    title = data.get("title")
    specification = data.get("specification")

    if type(issue_number) is not int or issue_number <= 0:
        return jsonify({"error": "issue_number must be a positive integer."}), 400
    if not isinstance(title, str) or not title.strip():
        return jsonify({"error": "title must be a nonempty string."}), 400
    if not isinstance(specification, str) or not specification.strip():
        return jsonify({"error": "specification must be a nonempty string."}), 400

    previous_id = data.get("previous_task_id")
    owner_answer = data.get("owner_answer")
    if previous_id is not None and (not isinstance(previous_id, str) or not previous_id.strip()):
        return jsonify({"error": "previous_task_id must be a nonempty string."}), 400
    if owner_answer is not None and (previous_id is None or not isinstance(owner_answer, str) or not owner_answer.strip()):
        return jsonify({"error": "owner_answer requires previous_task_id and must be nonempty."}), 400

    request_id = data.get("request_id")
    if request_id is not None and (not isinstance(request_id, str) or not request_id.strip()):
        return jsonify({"error": "request_id must be nonempty."}), 400

    # Kontrol og oprettelse sker under samme lås, også ved samtidige requests.
    with tasks_lock:
        if request_id:
            existing = next((t for t in tasks.values() if t.get("request_id") == request_id), None)
            if existing:
                if existing.get("request_payload") != data:
                    return jsonify({"error": "request_id was used with different data."}), 409
                return jsonify(existing), 200
            if metrics.has_request(request_id):
                return jsonify({"error": "Request already recorded before restart; inspect history before retrying."}), 409
        if any(task["status"] in ("queued", "running") for task in tasks.values()):
            return jsonify({"error": "An active task already exists."}), 409

        previous = None
        clarifications = []
        if previous_id is not None:
            previous = tasks.get(previous_id)
            if previous is None:
                return jsonify({"error": "Previous task not found."}), 404
            if previous["status"] not in ("waiting_for_you", "failed", "completed") or previous.get("resumed_by"):
                return jsonify({"error": "Task is not available for resumption."}), 409
            if any(previous[key] != value for key, value in (
                    ("issue_number", issue_number), ("title", title.strip()),
                    ("specification", specification.strip()))):
                return jsonify({"error": "Resume the same issue, title and specification."}), 400
            clarifications = list(previous.get("clarifications", []))
            if previous["status"] == "waiting_for_you":
                if owner_answer is None:
                    return jsonify({"error": "owner_answer is required for a waiting task."}), 400
                clarifications.append({"question": previous["result"]["message"], "answer": owner_answer.strip()})
            elif previous["status"] == "completed":
                if owner_answer is None:
                    return jsonify({"error": "QA feedback is required for completed tasks."}), 400
                clarifications.append({"question": "Human QA feedback", "answer": owner_answer.strip()})
            elif owner_answer:
                clarifications.append({"question": previous["error"], "answer": owner_answer.strip()})
        deadline = monotonic() + TOTAL_SECONDS
        try:
            with scope(deadline):
                workspace = resume_workspace(previous) if previous else prepare_workspace(issue_number)
        except Exception as error:
            return jsonify({"error": f"Could not prepare isolated workspace: {error}"}), 503

        task_id = str(uuid4())
        task = {
            "task_id": task_id,
            "issue_number": issue_number,
            "title": title.strip(),
            "specification": specification.strip(),
            "status": "queued",
            "workspace": workspace,
            "previous_task_id": previous_id,
            "request_id": request_id,
            "attempt_kind": {"failed": "retry", "completed": "qa", "waiting_for_you": "answer"}.get(previous["status"], "initial") if previous else "initial",
            "_metrics_tracked": True,
            "request_payload": data,
            "deadline_monotonic": deadline,
            "expected_remote_commit": ((previous.get("result") or {}).get("commit_hash")
                if previous and previous["status"] == "completed" else
                previous.get("expected_remote_commit") if previous else None),
            "retry_publish": (previous.get("result") if previous and previous["status"] == "failed"
                              and (previous.get("result") or {}).get("commit_hash") else None),
            "clarifications": clarifications,
            "started_at": None,
            "finished_at": None,
            "result": None,
            "error": None,
        }
        try:
            metrics.record_task(task)
        except Exception:
            return jsonify({"error": "Metrics storage unavailable; attempt was not started."}), 503
        tasks[task_id] = task
        if previous:
            previous["resumed_by"] = task_id
        accepted_task = task.copy()

    try:
        Thread(target=run_task, args=(task_id, tasks, tasks_lock), daemon=True).start()
    except Exception as error:
        # En fejl ved trådstart må ikke blokere runneren permanent.
        with tasks_lock:
            if previous:
                previous.pop("resumed_by", None)
            task.update(status="failed", finished_at=datetime.now(timezone.utc).isoformat(),
                        error=str(error))
            metrics.record_task(task)

    return jsonify(accepted_task), 202


@app.post("/tasks/<task_id>/drop")
def drop_task(task_id):
    """Stop future retries; preserve workspace and history. Never cancel active work."""
    with tasks_lock:
        task = tasks.get(task_id)
        if task is None:
            return jsonify({"error": "Task not found."}), 404
        if task["status"] == "dropped":
            return jsonify(task)
        if task["status"] not in ("failed", "waiting_for_you", "completed") or task.get("resumed_by"):
            return jsonify({"error": "Only the latest inactive task can be dropped."}), 409
        task.update(status="dropped", dropped_at=datetime.now(timezone.utc).isoformat())
        return jsonify(task)


@app.get("/metrics")
def get_metrics():
    return jsonify(metrics.report())


@app.post("/metrics/events")
def post_metric():
    data = request.get_json(silent=True)
    try:
        if not isinstance(data, dict):
            raise ValueError("Expected a JSON object.")
        metrics.record_event(data)
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    return jsonify({"recorded": True})


@app.get("/tasks")
def list_tasks():
    with tasks_lock:
        return jsonify(list(tasks.values()))


@app.get("/tasks/<task_id>")
def get_task(task_id):
    with tasks_lock:
        task = tasks.get(task_id)
        if task is None:
            return jsonify({"error": "Task not found."}), 404
        return jsonify(task)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8000)
