from __future__ import annotations

import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from urllib.request import urlopen

from server import LanRobotState, create_server


class LanGatewayTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        self.root = Path(self.tempdir.name)
        self.state_file = self.root / "state.json"
        self.proactive_file = self.root / "proactive.jsonl"
        self.web_root = self.root / "web"
        self.web_root.mkdir()
        (self.web_root / "index.html").write_text("<h1>RDK Care</h1>", encoding="utf-8")
        self.proactive_file.write_text("", encoding="utf-8")
        self.state_file.write_text(
            json.dumps(
                {
                    "emotion": {"name": "happy", "confidence": 0.9, "ts": time.time()},
                    "action": {"name": "unknown", "confidence": 0.0, "ts": 0.0},
                    "target_emote": "smile",
                }
            ),
            encoding="utf-8",
        )
        self.state = LanRobotState(
            self.state_file,
            self.proactive_file,
            "rdk-x5-living-room",
        )

    def tearDown(self) -> None:
        self.tempdir.cleanup()

    def test_state_is_read_only_and_events_are_generated(self) -> None:
        original = self.state_file.read_text(encoding="utf-8")
        self.state.get_state()
        response = self.state.get_state()
        self.assertTrue(response["_lan"]["read_only"])
        self.assertEqual(response["emotion"]["name"], "happy")
        self.assertEqual(self.state_file.read_text(encoding="utf-8"), original)
        events = self.state.list_events()
        self.assertEqual(events[0]["type"], "happy_detected")

    def test_http_health_state_and_static_web(self) -> None:
        server = create_server("127.0.0.1", 0, self.state, self.web_root)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{server.server_port}"
        try:
            with urlopen(f"{base}/health", timeout=2) as response:
                health = json.load(response)
            with urlopen(
                f"{base}/api/v1/devices/rdk-x5-living-room/state",
                timeout=2,
            ) as response:
                state = json.load(response)
            with urlopen(f"{base}/", timeout=2) as response:
                page = response.read().decode("utf-8")
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)
        self.assertEqual(health["mode"], "read_only")
        self.assertEqual(state["target_emote"], "smile")
        self.assertIn("RDK Care", page)


if __name__ == "__main__":
    unittest.main()
