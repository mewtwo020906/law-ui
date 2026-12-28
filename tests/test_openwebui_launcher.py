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

    def test_shell_url_binds_custom_backend_port(self) -> None:
        self.assertEqual(
            start_openwebui._shell_url(18765, 15173),
            "http://127.0.0.1:15173/?backend=http%3A%2F%2F127.0.0.1%3A18765",
        )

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
        self.assertEqual(payload["browser_target"], "shell")
        entered[-2].assert_called_once_with(fake_process)

    def test_openwebui_flag_selects_native_container_page(self) -> None:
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
        for item in patches:
            item.start()
        try:
            result = start_openwebui.main(["--check", "--no-browser", "--shell", "--openwebui"])
        finally:
            for item in reversed(patches):
                item.stop()
        self.assertEqual(result, 0)
        self.assertEqual(json.loads(output.getvalue().splitlines()[0])["browser_target"], "openwebui")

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

    def test_docker_permission_error_is_actionable(self) -> None:
        completed = subprocess.CompletedProcess(
            [], 1, stdout="", stderr="permission denied while trying to connect to the Docker API at npipe:////./pipe/docker_engine"
        )
        with patch.object(start_openwebui.shutil, "which", return_value="docker"), patch.object(
            start_openwebui, "_run", return_value=completed
        ):
            available, detail = start_openwebui._docker_available()
        self.assertFalse(available)
        self.assertIn("docker-users", detail)

    def test_hidden_windows_failure_writes_log_and_shows_dialog(self) -> None:
        with patch.object(start_openwebui, "_append_launcher_log") as log, patch.object(
            start_openwebui, "_show_windows_error"
        ) as dialog, patch.object(start_openwebui, "_windows_log_path", return_value=Path("C:/logs/launcher.log")), redirect_stderr(
            io.StringIO()
        ):
            result = start_openwebui._failure(2, "Docker Desktop 尚未启动。", gui=True)
        self.assertEqual(result, 2)
        log.assert_called_once()
        dialog.assert_called_once()
        self.assertIn("launcher.log", dialog.call_args.args[0])

    def test_windows_double_click_wrapper_delegates_to_hidden_vbs(self) -> None:
        wrapper = (PLATFORM / "start_openwebui_windows.cmd").read_text(encoding="utf-8")
        vbs = (PLATFORM / "start_openwebui_windows.vbs").read_text(encoding="utf-8")
        self.assertIn("start \"\" /b", wrapper)
        self.assertIn("wscript.exe", wrapper)
        self.assertIn("start_openwebui_windows.vbs", wrapper)
        self.assertIn("--windows-gui", vbs)
        self.assertIn("--shell", wrapper)
        self.assertIn("--shell", vbs)
        self.assertIn("MessageBox", (PLATFORM / "start_openwebui.py").read_text(encoding="utf-8"))

    def test_hidden_gui_mode_reuses_a_healthy_existing_workbench(self) -> None:
        output = io.StringIO()
        with patch.object(start_openwebui, "_docker_available", return_value=(True, "24.0")), patch.object(
            start_openwebui, "_resolve_container_name", return_value="law-workbench-openwebui"
        ), patch.object(start_openwebui, "_container_running", return_value=True), patch.object(
            start_openwebui, "_container_token", return_value="test-token"
        ), patch.object(start_openwebui, "_container_port", return_value=3000), patch.object(
            start_openwebui, "_free_port", return_value=False
        ), patch.object(start_openwebui, "_health", return_value=True), patch.object(
            start_openwebui, "_wait_openwebui", return_value=True
        ), patch.object(start_openwebui, "_shell_frontend_ready", return_value=True), patch.object(
            start_openwebui, "_find_free_port"
        ), patch.object(start_openwebui.subprocess, "Popen") as popen, patch(
            "sys.stdout", output
        ), patch.object(start_openwebui.os, "name", "nt"):
            result = start_openwebui.main(["--windows-gui", "--check", "--no-browser"])
        self.assertEqual(result, 0)
        self.assertFalse(popen.called)
        self.assertTrue(json.loads(output.getvalue().splitlines()[0])["workbench_reused"])


if __name__ == "__main__":
    unittest.main()
