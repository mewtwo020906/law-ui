"""Unit checks for the no-destructive Open WebUI launcher."""

from __future__ import annotations

from pathlib import Path
import io
import json
import subprocess
import sys
import unittest
from contextlib import redirect_stderr
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
PLATFORM = ROOT / "platform"
if str(PLATFORM) not in sys.path:
    sys.path.insert(0, str(PLATFORM))

import start_openwebui  # noqa: E402


class OpenWebUILauncherTests(unittest.TestCase):
    def test_openwebui_health_accepts_ready_health_endpoint(self) -> None:
        class Response:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

        with patch.object(start_openwebui.urllib.request, "urlopen", return_value=Response()) as urlopen:
            self.assertTrue(start_openwebui._openwebui_health(3000))
        self.assertIn("/health", urlopen.call_args.args[0])

    def test_openwebui_health_falls_back_to_root(self) -> None:
        class Response:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

        def open_url(url, timeout):
            if url.endswith("/health"):
                raise OSError("health endpoint unavailable")
            return Response()

        with patch.object(start_openwebui.urllib.request, "urlopen", side_effect=open_url):
            self.assertTrue(start_openwebui._openwebui_health(3000))

    def test_check_mode_reports_both_services_and_stops_only_workbench(self) -> None:
        fake_process = object()
        output = io.StringIO()
        patches = [
            patch.object(start_openwebui, "_docker_available", return_value=(True, "24.0")),
            patch.object(start_openwebui, "_resolve_container_name", return_value="law-workbench-openwebui"),
            patch.object(start_openwebui, "_container_running", return_value=True),
            patch.object(start_openwebui, "_container_token", return_value="test-token"),
            patch.object(start_openwebui, "_container_port", return_value=3000),
            patch.object(start_openwebui, "_free_port", return_value=True),
            patch.object(start_openwebui, "_health", return_value=True),
            patch.object(start_openwebui, "_wait_openwebui", return_value=True),
            patch.object(start_openwebui.subprocess, "Popen", return_value=fake_process),
            patch.object(start_openwebui, "_stop_workbench"),
            patch("sys.stdout", output),
        ]
        entered = [item.start() for item in patches]
        try:
            result = start_openwebui.main(["--check", "--no-browser"])
        finally:
            for item in reversed(patches):
                item.stop()
        self.assertEqual(result, 0)
        payload = json.loads(output.getvalue().splitlines()[0])
        self.assertTrue(payload["openwebui_health"])
        self.assertEqual(payload["container"], "law-workbench-openwebui")
        entered[-2].assert_called_once_with(fake_process)

    def test_missing_container_returns_actionable_message(self) -> None:
        error = io.StringIO()
        with patch.object(start_openwebui, "_docker_available", return_value=(True, "")), patch.object(
            start_openwebui, "_container_exists", return_value=False
        ), redirect_stderr(error):
            result = start_openwebui.main(["--container-name", "missing-container", "--no-browser"])
        self.assertEqual(result, 3)
        self.assertIn("未找到 Open WebUI 容器 missing-container", error.getvalue())

    def test_container_lookup_uses_valid_docker_templates(self) -> None:
        completed = subprocess.CompletedProcess([], 0, stdout="law-workbench-openwebui\n", stderr="")
        with patch.object(start_openwebui, "_run", return_value=completed) as run:
            self.assertTrue(start_openwebui._container_exists("law-workbench-openwebui"))
        self.assertEqual(run.call_args.args[0][-1], "{{.Names}}")

    def test_default_name_reuses_legacy_workbench_container(self) -> None:
        with patch.object(
            start_openwebui,
            "_container_exists",
            side_effect=lambda name: name == "workbench-openwebui",
        ):
            self.assertEqual(
                start_openwebui._resolve_container_name("law-workbench-openwebui"),
                "workbench-openwebui",
            )

    def test_container_state_lookup_uses_valid_docker_template(self) -> None:
        completed = subprocess.CompletedProcess([], 0, stdout="true\n", stderr="")
        with patch.object(start_openwebui, "_run", return_value=completed) as run:
            self.assertTrue(start_openwebui._container_running("law-workbench-openwebui"))
        self.assertEqual(run.call_args.args[0][2:], ["--format", "{{.State.Running}}", "law-workbench-openwebui"])

    def test_token_lookup_does_not_use_shell_interpolation(self) -> None:
        completed = subprocess.CompletedProcess(
            [], 0, stdout="PATH=/usr/bin\nWORKBENCH_OPENWEBUI_TOKEN=secret-token\n", stderr=""
        )
        with patch.object(start_openwebui, "_run", return_value=completed) as run:
            self.assertEqual(start_openwebui._container_token("law-workbench-openwebui"), "secret-token")
        command = run.call_args.args[0]
        self.assertEqual(command[:3], ["docker", "inspect", "--format"])
        self.assertEqual(command[3], "{{range .Config.Env}}{{println .}}{{end}}")

    def test_default_data_dir_is_outside_source_tree(self) -> None:
        configured = str(ROOT / "portable-user-data")
        with patch.dict(start_openwebui.os.environ, {"WORKBENCH_DATA_DIR": configured}, clear=True):
            self.assertEqual(
                start_openwebui._default_data_dir(),
                configured,
            )


if __name__ == "__main__":
    unittest.main()
