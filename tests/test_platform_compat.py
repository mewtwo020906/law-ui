"""Cross-platform launcher checks that do not require a desktop browser."""

from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
PLATFORM = ROOT / "platform"
TESTS = ROOT / "tests"
if str(PLATFORM) not in sys.path:
    sys.path.insert(0, str(PLATFORM))
if str(TESTS) not in sys.path:
    sys.path.insert(0, str(TESTS))

import launch  # noqa: E402
from test_browser_e2e import MACOS_BROWSER_PATHS  # noqa: E402


class PlatformCompatibilityTests(unittest.TestCase):
    def test_backend_url_is_encoded_for_chrome_on_windows_and_macos(self) -> None:
        url = launch._frontend_url(5173, "http://127.0.0.1:8765")
        self.assertEqual(url, "http://127.0.0.1:5173/?backend=http%3A%2F%2F127.0.0.1%3A8765")

    def test_default_manual_url_is_short_and_custom_backend_keeps_binding(self) -> None:
        self.assertEqual(
            launch._manual_url(5173, 8765, "http://127.0.0.1:8765"),
            "http://127.0.0.1:5173/",
        )
        self.assertEqual(
            launch._manual_url(5173, 18765, "http://127.0.0.1:18765"),
            "http://127.0.0.1:5173/?backend=http%3A%2F%2F127.0.0.1%3A18765",
        )

    def test_standard_launchers_use_manual_browser_flow(self) -> None:
        windows = (ROOT / "platform" / "start_windows.cmd").read_text(encoding="utf-8")
        macos = (ROOT / "platform" / "start_macos.command").read_text(encoding="utf-8")
        self.assertGreaterEqual(windows.count("--no-browser"), 4)
        self.assertIn("launch.py --no-browser", macos)

    def test_non_windows_launcher_has_no_windows_creation_flags(self) -> None:
        with patch.object(launch.os, "name", "posix"):
            self.assertEqual(launch._child_flags(), 0)

    def test_macos_chrome_path_is_supported_by_browser_test(self) -> None:
        self.assertIn(Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"), MACOS_BROWSER_PATHS)


if __name__ == "__main__":
    unittest.main()
