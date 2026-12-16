"""Kør med: python -m unittest discover -s factory/runner -v."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from threading import Barrier, Event, Thread
from time import monotonic, sleep
from unittest.mock import patch
import tempfile
import os
import unittest
from flask.testing import FlaskClient
from uuid import UUID

from factory.runner.runner import app, tasks, tasks_lock


class AuthenticatedClient(FlaskClient):
    def open(self, *args, **kwargs):
        kwargs.setdefault("headers", {}).setdefault("X-API-Key", "test-api-key")
        return super().open(*args, **kwargs)


class RunnerTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        env = patch.dict(os.environ, {"FACTORY_METRICS_DB": temp.name + "/metrics.sqlite3"})
        env.start()
        self.addCleanup(env.stop)
        app.config["TESTING"] = True
        self.auth_env = patch.dict(os.environ, {"RUNNER_API_KEY": "test-api-key"})
        self.auth_env.start()
        app.test_client_class = AuthenticatedClient
        with tasks_lock:
            tasks.clear()
        self.release = Event()
        self.started = Event()
        self.threads = []

        def simulated_work(task):
            self.started.set()
            if not self.release.wait(timeout=5):
                raise TimeoutError("Test did not release worker")
            return "Test result", None

        def make_thread(*args, **kwargs):
            thread = Thread(*args, **kwargs)
            self.threads.append(thread)
            return thread

        self.work_patch = patch("factory.runner.agent.execute_codex", side_effect=simulated_work)
        self.thread_patch = patch("factory.runner.runner.Thread", side_effect=make_thread)
        self.workspace_patch = patch("factory.runner.runner.prepare_workspace", return_value="/tmp/mock-workspace")
        self.workspace_patch.start()
        self.work_patch.start()
        self.thread_patch.start()
        self.client = app.test_client()
        self.payload = {
            "issue_number": 2,
            "title": "Add expenses",
            "specification": "Register an expense.",
        }

    def tearDown(self):
        self.auth_env.stop()
        self.release.set()
        for thread in self.threads:
            thread.join(timeout=5)
        self.workspace_patch.stop()
        self.work_patch.stop()
        self.thread_patch.stop()
        with tasks_lock:
            tasks.clear()

    def wait_for_status(self, task_id, status):
        deadline = monotonic() + 5
        while monotonic() < deadline:
            task = self.client.get(f"/tasks/{task_id}").get_json()
            if task["status"] == status:
                return task
            sleep(0.01)
        self.fail(f"Task did not reach {status}")

    def test_health(self):
        response = self.client.get("/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {"status": "ok"})

    def test_create_and_get_task(self):
        response = self.client.post("/tasks", json=self.payload)
        self.assertEqual(response.status_code, 202)
        task = response.get_json()
        self.assertEqual(UUID(task["task_id"]).version, 4)
        self.assertEqual(task["status"], "queued")
        for field in ("started_at", "finished_at", "result", "error"):
            self.assertIsNone(task[field])
        self.assertTrue(self.started.wait(timeout=5))
        response = self.client.get(f'/tasks/{task["task_id"]}')
        self.assertEqual(response.status_code, 200)
        fetched = response.get_json()
        self.assertEqual(fetched["task_id"], task["task_id"])
        self.assertEqual(fetched["status"], "running")
        for field, value in self.payload.items():
            self.assertEqual(fetched[field], value)

    def test_unknown_task(self):
        response = self.client.get("/tasks/unknown")
        self.assertEqual(response.status_code, 404)
        self.assertIn("error", response.get_json())

    def test_missing_fields(self):
        for field in self.payload:
            with self.subTest(field=field):
                payload = self.payload.copy()
                del payload[field]
                self.assertEqual(self.client.post("/tasks", json=payload).status_code, 400)
        self.assertEqual(tasks, {})

    def test_invalid_fields(self):
        invalid_values = {
            "issue_number": [None, True, False, 0, -1, 2.5, "2", [], {}],
            "title": [None, "", " \t\n", 2, True, [], {}],
            "specification": [None, "", " \t\n", 2, True, [], {}],
        }
        for field, values in invalid_values.items():
            for value in values:
                with self.subTest(field=field, value=value):
                    response = self.client.post("/tasks", json={**self.payload, field: value})
                    self.assertEqual(response.status_code, 400)
                    self.assertIn("error", response.get_json())
        self.assertEqual(tasks, {})

    def test_invalid_request_body(self):
        for body in ("", "{", "null", "[]", '"text"', "42"):
            with self.subTest(body=body):
                response = self.client.post("/tasks", data=body, content_type="application/json")
                self.assertEqual(response.status_code, 400)
        self.assertEqual(self.client.post("/tasks", data=self.payload).status_code, 400)
        self.assertEqual(tasks, {})

    def test_active_task_blocks_another_task(self):
        first = self.client.post("/tasks", json=self.payload).get_json()
        self.assertTrue(self.started.wait(timeout=5))
        for status in ("queued", "running"):
            with self.subTest(status=status):
                with tasks_lock:
                    tasks[first["task_id"]]["status"] = status
                response = self.client.post("/tasks", json=self.payload)
                self.assertEqual(response.status_code, 409)
                self.assertEqual(len(tasks), 1)
                fetched = self.client.get(f'/tasks/{first["task_id"]}')
                self.assertEqual(fetched.get_json()["status"], status)

    def test_completed_task_allows_new_unique_id(self):
        first = self.client.post("/tasks", json=self.payload).get_json()
        self.release.set()
        finished = self.wait_for_status(first["task_id"], "completed")
        self.assertEqual(finished["result"], "Test result")
        self.assertIsNone(finished["error"])
        self.assertLessEqual(datetime.fromisoformat(finished["started_at"]),
                             datetime.fromisoformat(finished["finished_at"]))
        response = self.client.post("/tasks", json=self.payload)
        self.assertEqual(response.status_code, 202)
        self.assertNotEqual(first["task_id"], response.get_json()["task_id"])

    def test_post_returns_while_worker_is_still_running(self):
        with ThreadPoolExecutor(max_workers=1) as executor:
            def post():
                with app.test_client() as client:
                    return client.post("/tasks", json=self.payload)
            future = executor.submit(post)
            try:
                response = future.result(timeout=2)
                self.assertEqual(response.status_code, 202)
                self.assertFalse(self.release.is_set())
                task_id = response.get_json()["task_id"]
                running = self.wait_for_status(task_id, "running")
                self.assertIsNotNone(running["started_at"])
                self.assertIsNone(running["finished_at"])
                self.assertIsNone(running["result"])
                self.assertIsNone(running["error"])
            finally:
                self.release.set()
        self.wait_for_status(task_id, "completed")

    def test_failed_task_records_error_and_releases_runner(self):
        with patch("factory.runner.agent.execute_codex", side_effect=RuntimeError("Simulation failed")):
            response = self.client.post("/tasks", json=self.payload)
            self.assertEqual(response.status_code, 202)
            failed = self.wait_for_status(response.get_json()["task_id"], "failed")
        self.assertEqual(failed["error"], "Simulation failed")
        self.assertIsNone(failed["result"])
        self.assertLessEqual(datetime.fromisoformat(failed["started_at"]),
                             datetime.fromisoformat(failed["finished_at"]))
        self.assertEqual(self.client.post("/tasks", json=self.payload).status_code, 202)

    def test_thread_start_failure_releases_runner(self):
        with patch("factory.runner.runner.Thread", side_effect=RuntimeError("Cannot start thread")):
            response = self.client.post("/tasks", json=self.payload)
        self.assertEqual(response.status_code, 202)
        failed = self.wait_for_status(response.get_json()["task_id"], "failed")
        self.assertIsNone(failed["started_at"])
        self.assertIsNotNone(failed["finished_at"])
        self.assertEqual(failed["error"], "Cannot start thread")
        self.assertEqual(self.client.post("/tasks", json=self.payload).status_code, 202)

    def test_codex_error_result_releases_runner(self):
        output = {"stdout": "Partial result", "stderr": "Process error"}
        with patch("factory.runner.agent.execute_codex", return_value=(output, "Codex failed")):
            response = self.client.post("/tasks", json=self.payload)
            failed = self.wait_for_status(response.get_json()["task_id"], "failed")
        self.assertEqual(failed["result"], output)
        self.assertEqual(failed["error"], "Codex failed")
        self.assertEqual(self.client.post("/tasks", json=self.payload).status_code, 202)

    def waiting_task(self):
        answer = {"outcome": "question", "message": "Which categories?"}
        with patch("factory.runner.agent.execute_codex", return_value=(answer, None)):
            response = self.client.post("/tasks", json=self.payload)
            return self.wait_for_status(response.get_json()["task_id"], "waiting_for_you")

    def test_waiting_question_is_visible_and_runner_is_free(self):
        task = self.waiting_task()
        self.assertEqual(task["result"]["message"], "Which categories?")
        self.assertIsNone(task["error"])
        listing = self.client.get("/tasks")
        self.assertEqual(listing.status_code, 200)
        self.assertEqual(listing.get_json()[0]["status"], "waiting_for_you")
        self.assertEqual(self.client.post("/tasks", json={**self.payload, "issue_number": 3}).status_code, 202)

    def test_resume_reuses_workspace_and_preserves_history(self):
        previous = self.waiting_task()
        payload = {**self.payload, "previous_task_id": previous["task_id"], "owner_answer": "Free text"}
        with patch("factory.runner.runner.resume_workspace", return_value=previous["workspace"]) as resume:
            response = self.client.post("/tasks", json=payload)
        self.assertEqual(response.status_code, 202)
        task = response.get_json()
        self.assertNotEqual(task["task_id"], previous["task_id"])
        self.assertEqual(task["workspace"], previous["workspace"])
        self.assertEqual(task["clarifications"], [{"question": "Which categories?", "answer": "Free text"}])
        resume.assert_called_once()
        self.release.set()
        self.wait_for_status(task["task_id"], "completed")
        self.assertEqual(self.client.post("/tasks", json=payload).status_code, 409)
        old = self.client.get('/tasks/' + previous["task_id"]).get_json()
        self.assertEqual(old["result"]["message"], "Which categories?")

    def test_unsafe_resume_is_rejected(self):
        previous = self.waiting_task()
        with patch("factory.runner.runner.resume_workspace", side_effect=RuntimeError("Workspace changed")):
            response = self.client.post("/tasks", json={**self.payload,
                "previous_task_id": previous["task_id"], "owner_answer": "Free text"})
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("resumed_by", tasks[previous["task_id"]])

    def test_answer_validation_and_unknown_previous_task(self):
        for fields in ({"owner_answer": "yes"},
                       {"previous_task_id": "id", "owner_answer": " "}):
            self.assertEqual(self.client.post("/tasks", json={**self.payload, **fields}).status_code, 400)
        response = self.client.post("/tasks", json={**self.payload,
            "previous_task_id": "missing", "owner_answer": "yes"})
        self.assertEqual(response.status_code, 404)

    def test_api_key_required_on_all_endpoints(self):
        client = FlaskClient(app)
        for method, path in (("GET", "/health"), ("GET", "/tasks"),
                             ("GET", "/tasks/id"), ("POST", "/tasks")):
            self.assertEqual(client.open(path, method=method).status_code, 401)
            self.assertEqual(client.open(path, method=method, headers={"X-API-Key": "wrong"}).status_code, 401)
        with patch.dict(os.environ, {"RUNNER_API_KEY": ""}):
            self.assertEqual(self.client.get("/health").status_code, 503)

    def test_failed_task_can_restart_without_an_answer(self):
        with patch("factory.runner.agent.execute_codex", side_effect=RuntimeError("Failed")):
            first = self.client.post("/tasks", json=self.payload).get_json()
            self.wait_for_status(first["task_id"], "failed")
        with patch("factory.runner.runner.resume_workspace", return_value=first["workspace"]):
            response = self.client.post("/tasks", json={**self.payload, "previous_task_id": first["task_id"]})
        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.get_json()["workspace"], first["workspace"])

    def test_waiting_task_requires_answer(self):
        previous = self.waiting_task()
        response = self.client.post("/tasks", json={**self.payload, "previous_task_id": previous["task_id"]})
        self.assertEqual(response.status_code, 400)

    def test_workspace_failure_rejects_task(self):
        with patch("factory.runner.runner.prepare_workspace", side_effect=OSError("No space")):
            response = self.client.post("/tasks", json=self.payload)
        self.assertEqual(response.status_code, 503)
        self.assertEqual(tasks, {})
        self.assertEqual(self.threads, [])

    def test_simultaneous_requests_accept_only_one_task(self):
        barrier = Barrier(2)

        def submit():
            with app.test_client() as client:
                barrier.wait(timeout=5)
                return client.post("/tasks", json=self.payload).status_code

        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [executor.submit(submit) for _ in range(2)]
            statuses = [future.result(timeout=5) for future in futures]
        self.assertEqual(sorted(statuses), [202, 409])
        self.assertEqual(len(tasks), 1)


if __name__ == "__main__":
    unittest.main()
