"""Portable bundle and cross-directory startup acceptance tests."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile


ROOT = Path(__file__).resolve().parents[1]
PLATFORM = ROOT / "platform"
if str(PLATFORM) not in sys.path:
    sys.path.insert(0, str(PLATFORM))
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

import package as package_builder  # noqa: E402
from storage import Storage  # noqa: E402


class PortableBundleTests(unittest.TestCase):
    def test_command_line_builds_both_target_archives(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            output_dir = Path(folder) / "dist"
            result = subprocess.run(
                [
                    sys.executable, str(PLATFORM / "package.py"),
                    "--platform", "all", "--output-dir", str(output_dir),
                ],
                cwd=Path(folder),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=20,
            )
            self.assertEqual(result.returncode, 0, msg=result.stderr)
            self.assertTrue((output_dir / "law-workbench-windows.zip").is_file())
            self.assertTrue((output_dir / "law-workbench-macos.zip").is_file())

    def test_windows_and_macos_bundles_have_portable_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            for target in ("windows", "macos"):
                archive_path = package_builder.build_bundle(target, folder)
                with zipfile.ZipFile(archive_path) as archive:
                    names = archive.namelist()
                    self.assertIn("package-manifest.json", names)
                    self.assertIn("platform/launch.py", names)
                    self.assertIn(package_builder.STARTERS[target], names)
                    self.assertIn(package_builder.OPENWEBUI_STARTERS[target], names)
                    self.assertNotIn(
                        "platform/start_macos.command" if target == "windows" else "platform/start_windows.cmd",
                        names,
                    )
                    self.assertNotIn(
                        "platform/start_openwebui.command" if target == "windows" else "platform/start_openwebui_windows.cmd",
                        names,
                    )
                    if target == "windows":
                        self.assertIn("platform/start_openwebui_windows.vbs", names)
                    else:
                        self.assertNotIn("platform/start_openwebui_windows.vbs", names)
                    if target == "macos":
                        mode = (archive.getinfo("platform/start_macos.command").external_attr >> 16) & 0o777
                        self.assertEqual(mode, 0o755)
                    self.assertTrue(all("\\" not in name and not Path(name).is_absolute() for name in names))
                    self.assertFalse(any(name.startswith(("data/", "work/", ".git/")) for name in names))
                    self.assertFalse(any(name.endswith((".sqlite", ".sqlite3", ".db")) for name in names))
                    manifest = json.loads(archive.read("package-manifest.json"))
                    self.assertEqual(manifest["target"], target)
                    self.assertEqual(
                        [item["path"] for item in manifest["files"]],
                        sorted(item["path"] for item in manifest["files"]),
                    )
                    for item in manifest["files"]:
                        content = archive.read(item["path"])
                        self.assertEqual(len(content), item["size"])
                        self.assertEqual(hashlib.sha256(content).hexdigest(), item["sha256"])

    def test_unpacked_bundle_starts_from_another_working_directory(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            app_dir = Path(folder) / "moved-app"
            app_dir.mkdir()
            archive_path = package_builder.build_bundle("windows", folder)
            with zipfile.ZipFile(archive_path) as archive:
                archive.extractall(app_dir)
            data_dir = Path(folder) / "moved-data"
            run_dir = Path(folder) / "unrelated-working-directory"
            run_dir.mkdir()
            backend_port, frontend_port = self._free_port_pair()
            environment = os.environ.copy()
            environment["PYTHONUTF8"] = "1"
            result = subprocess.run(
                [
                    sys.executable, str(app_dir / "platform" / "launch.py"),
                    "--check", "--no-browser",
                    "--backend-port", str(backend_port),
                    "--frontend-port", str(frontend_port),
                    "--data-dir", str(data_dir),
                ],
                cwd=run_dir,
                env=environment,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=20,
            )
            self.assertEqual(result.returncode, 0, msg=result.stderr or result.stdout)
            self.assertTrue((data_dir / "workbench.sqlite3").is_file())
            payload = json.loads(result.stdout)
            self.assertTrue(payload["backend"]["ok"])

    def test_unpacked_bundle_can_start_after_backup_restore_to_new_data_directory(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            folder_path = Path(folder)
            source = Storage(folder_path / "source" / "workbench.sqlite3")
            try:
                source.import_payload(
                    {"filename": "换机原件.txt", "content": "标题：换机原件\n正文：PACKAGE_MIGRATION_TOKEN。"},
                    visibility="public",
                )
                task = source.create_task("换机导出")
                record = source.create_export_record(task["id"])
                export_bytes = b"portable-export"
                export_path = source.resolve_export_path(record["relative_path"])
                export_path.parent.mkdir(parents=True, exist_ok=True)
                export_path.write_bytes(export_bytes)
                source.finish_export_record(record["id"], status="completed", file_size=len(export_bytes))
                backup_package = source.create_backup_package()
            finally:
                source.close()

            data_dir = folder_path / "new-machine-data"
            target = Storage(data_dir / "workbench.sqlite3")
            try:
                counts = target.restore_backup_package(backup_package)
                self.assertEqual(counts["export_records_added"], 1)
                document = next(item for item in target.list_documents() if item["title"] == "换机原件")
                original = target.resolve_original_path(document["original_path"])
                self.assertEqual(original.read_text(encoding="utf-8"), "标题：换机原件\n正文：PACKAGE_MIGRATION_TOKEN。")
                restored_record = target.list_export_records()[0]
                self.assertEqual(target.resolve_export_path(restored_record["relative_path"]).read_bytes(), export_bytes)
            finally:
                target.close()

            app_dir = folder_path / "new-machine-app"
            app_dir.mkdir()
            archive_path = package_builder.build_bundle("windows", folder_path / "bundle")
            with zipfile.ZipFile(archive_path) as archive:
                archive.extractall(app_dir)
            run_dir = folder_path / "unrelated-working-directory"
            run_dir.mkdir()
            backend_port, frontend_port = self._free_port_pair()
            result = subprocess.run(
                [
                    sys.executable, str(app_dir / "platform" / "launch.py"),
                    "--check", "--no-browser",
                    "--backend-port", str(backend_port),
                    "--frontend-port", str(frontend_port),
                    "--data-dir", str(data_dir),
                ],
                cwd=run_dir,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=20,
            )
            self.assertEqual(result.returncode, 0, msg=result.stderr or result.stdout)
            self.assertTrue(json.loads(result.stdout)["backend"]["ok"])

    def test_macos_bundle_can_start_after_backup_restore_to_new_data_directory(self) -> None:
        """Exercise the macOS-target bundle against a restored data directory.

        The command-file itself is only executable on macOS, so the portable
        test invokes the bundled ``launch.py`` with the same data-directory
        contract.  The native ``start_macos.command`` and Chrome run remain a
        separate target-machine check in ``test_macos_chrome_e2e.py``.
        """
        with tempfile.TemporaryDirectory() as folder:
            folder_path = Path(folder)
            source = Storage(folder_path / "source" / "workbench.sqlite3")
            try:
                source.import_payload(
                    {"filename": "macOS换机原件.txt", "content": "标题：macOS换机原件\n正文：MACOS_PACKAGE_TOKEN。"},
                    visibility="public",
                )
                task = source.create_task("macOS 换机导出")
                record = source.create_export_record(task["id"])
                export_bytes = b"macos-portable-export"
                export_path = source.resolve_export_path(record["relative_path"])
                export_path.parent.mkdir(parents=True, exist_ok=True)
                export_path.write_bytes(export_bytes)
                source.finish_export_record(record["id"], status="completed", file_size=len(export_bytes))
                backup_package = source.create_backup_package()
            finally:
                source.close()

            data_dir = folder_path / "macos-restored-data"
            target = Storage(data_dir / "workbench.sqlite3")
            try:
                counts = target.restore_backup_package(backup_package)
                self.assertEqual(counts["export_records_added"], 1)
                document = next(item for item in target.list_documents() if item["title"] == "macOS换机原件")
                original = target.resolve_original_path(document["original_path"])
                self.assertEqual(original.read_text(encoding="utf-8"), "标题：macOS换机原件\n正文：MACOS_PACKAGE_TOKEN。")
                restored_record = target.list_export_records()[0]
                self.assertEqual(target.resolve_export_path(restored_record["relative_path"]).read_bytes(), export_bytes)
            finally:
                target.close()

            app_dir = folder_path / "macos-restored-app"
            app_dir.mkdir()
            archive_path = package_builder.build_bundle("macos", folder_path / "bundle")
            with zipfile.ZipFile(archive_path) as archive:
                archive.extractall(app_dir)
                mode = (archive.getinfo("platform/start_macos.command").external_attr >> 16) & 0o777
            self.assertEqual(mode, 0o755)

            run_dir = folder_path / "unrelated-working-directory"
            run_dir.mkdir()
            backend_port, frontend_port = self._free_port_pair()
            environment = os.environ.copy()
            environment["PYTHONUTF8"] = "1"
            result = subprocess.run(
                [
                    sys.executable, str(app_dir / "platform" / "launch.py"),
                    "--check", "--no-browser",
                    "--backend-port", str(backend_port),
                    "--frontend-port", str(frontend_port),
                    "--data-dir", str(data_dir),
                ],
                cwd=run_dir,
                env=environment,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=20,
            )
            self.assertEqual(result.returncode, 0, msg=result.stderr or result.stdout)
            payload = json.loads(result.stdout)
            self.assertTrue(payload["backend"]["ok"])
            self.assertIn(f"127.0.0.1:{frontend_port}/", payload["frontend"])

    @unittest.skipUnless(os.name == "nt", "Windows command-file smoke test")
    def test_windows_command_file_starts_from_another_working_directory(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            run_dir = Path(folder) / "unrelated-working-directory"
            run_dir.mkdir()
            data_dir = Path(folder) / "cmd-data"
            backend_port, frontend_port = self._free_port_pair()
            result = subprocess.run(
                [
                    "cmd.exe", "/d", "/c", str(ROOT / "platform" / "start_windows.cmd"),
                    "--check", "--no-browser",
                    "--backend-port", str(backend_port),
                    "--frontend-port", str(frontend_port),
                    "--data-dir", str(data_dir),
                ],
                cwd=run_dir,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=25,
            )
            self.assertEqual(result.returncode, 0, msg=result.stderr or result.stdout)
            self.assertTrue((data_dir / "workbench.sqlite3").is_file())

    def test_macos_command_file_is_path_safe_and_included_in_bundle(self) -> None:
        script = (ROOT / "platform" / "start_macos.command").read_text(encoding="utf-8")
        self.assertTrue(script.startswith("#!/bin/sh\n"))
        self.assertIn('cd -P "$(dirname "$0")/.."', script)
        self.assertIn('WORKBENCH_DATA_DIR="${HOME}/Library/Application Support/LawWorkbench/data"', script)
        self.assertIn('elif [ -x ".venv/bin/python" ]', script)
        self.assertIn("sys.version_info >= (3, 12)", script)
        self.assertIn('exec "$python_command" platform/launch.py --no-browser "$@"', script)

    def test_macos_openwebui_command_uses_project_python_and_version_check(self) -> None:
        script = (ROOT / "platform" / "start_openwebui.command").read_text(encoding="utf-8")
        self.assertTrue(script.startswith("#!/bin/sh\n"))
        self.assertIn('cd -P "$(dirname "$0")/.."', script)
        self.assertIn('elif [ -x ".venv/bin/python" ]', script)
        self.assertIn("sys.version_info >= (3, 12)", script)
        self.assertIn('exec "$python_command" platform/start_openwebui.py --shell "$@"', script)

    def test_macos_finder_app_is_only_in_macos_bundle_and_has_executable_entry(self) -> None:
        app_entry = ROOT / "platform" / "LawWorkbench.app" / "Contents" / "MacOS" / "LawWorkbench"
        plist = ROOT / "platform" / "LawWorkbench.app" / "Contents" / "Info.plist"
        self.assertTrue(app_entry.is_file())
        self.assertTrue(plist.is_file())
        app_script = app_entry.read_text(encoding="utf-8")
        self.assertIn("start_openwebui.py", app_script)
        self.assertIn("--no-browser", app_script)
        self.assertIn("--shell", app_script)
        self.assertIn("127.0.0.1:5173", app_script)
        self.assertIn("/usr/bin/open", app_script)
        self.assertIn("/usr/bin/osascript", app_script)
        with tempfile.TemporaryDirectory() as folder:
            mac_bundle = package_builder.build_bundle("macos", folder)
            windows_bundle = package_builder.build_bundle("windows", folder)
            with zipfile.ZipFile(mac_bundle) as archive:
                self.assertIn("platform/LawWorkbench.app/Contents/Info.plist", archive.namelist())
                self.assertIn("platform/LawWorkbench.app/Contents/MacOS/LawWorkbench", archive.namelist())
                mode = (archive.getinfo("platform/LawWorkbench.app/Contents/MacOS/LawWorkbench").external_attr >> 16) & 0o777
                self.assertEqual(mode, 0o755)
            with zipfile.ZipFile(windows_bundle) as archive:
                self.assertFalse(any(name.startswith("platform/LawWorkbench.app/") for name in archive.namelist()))

    def test_start_scripts_have_user_data_defaults(self) -> None:
        windows = (ROOT / "platform" / "start_windows.cmd").read_text(encoding="utf-8")
        macos = (ROOT / "platform" / "start_macos.command").read_text(encoding="utf-8")
        self.assertIn("%LOCALAPPDATA%\\LawWorkbench\\data", windows)
        self.assertIn("WORKBENCH_DATA_DIR", windows)
        self.assertIn("WORKBENCH_DATA_DIR", macos)

    def test_windows_wrappers_validate_python_before_launching(self) -> None:
        for name in ("start_windows.cmd", "start_openwebui_windows.cmd"):
            script = (ROOT / "platform" / name).read_text(encoding="utf-8")
            self.assertNotIn("where python", script.lower())
            self.assertIn("python --version", script)
            self.assertIn("py -3.12 --version", script)

    def test_launcher_accepts_workbench_data_dir_default(self) -> None:
        launch_path = ROOT / "platform" / "launch.py"
        source = launch_path.read_text(encoding="utf-8")
        self.assertIn('default=os.environ.get("WORKBENCH_DATA_DIR") or None', source)

    @staticmethod
    def _free_port_pair() -> tuple[int, int]:
        import socket

        sockets = []
        try:
            for _ in range(2):
                sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                sock.bind(("127.0.0.1", 0))
                sockets.append(sock)
            return tuple(int(sock.getsockname()[1]) for sock in sockets)
        finally:
            for sock in sockets:
                sock.close()


if __name__ == "__main__":
    unittest.main()
