"""The model served at start: the one used last, or the first available."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

import engine  # noqa: E402


class LastModelTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        patcher = mock.patch.object(engine, "LAST_MODEL_FILE", Path(self.folder.name) / "data" / "last_model.txt")
        patcher.start()
        self.addCleanup(patcher.stop)
        # every model is "on this computer"
        available = mock.patch.object(engine, "model_available", return_value=True)
        available.start()
        self.addCleanup(available.stop)

    def test_first_time_is_the_first_model(self):
        self.assertEqual(engine.last_model_id(), engine.MODELS[0]["id"])

    def test_remembers_the_model_picked(self):
        engine.remember_model("v23b2")
        self.assertEqual(engine.last_model_id(), "v23b2")

    def test_a_model_no_longer_here_falls_back(self):
        engine.remember_model("v99")
        self.assertEqual(engine.last_model_id(), engine.MODELS[0]["id"])

    def test_ensure_model_leaves_a_known_served_model_alone(self):
        runtime = engine.Engine("http://127.0.0.1:1")
        served = engine.MODELS[1]["gguf_path"].name
        with mock.patch.object(engine, "llama_server_available", return_value=True), \
                mock.patch.object(engine, "llama_server_model_file", return_value=served), \
                mock.patch.object(runtime, "_switch") as switch:
            self.assertIsNone(runtime.ensure_model())
            switch.assert_not_called()

    def test_ensure_model_starts_the_last_one_when_none_is_served(self):
        engine.remember_model("v23b2")
        runtime = engine.Engine("http://127.0.0.1:1")
        with mock.patch.object(engine, "llama_server_available", return_value=False), \
                mock.patch.object(runtime, "_switch") as switch:
            self.assertEqual(runtime.ensure_model(), "v23b2")
            switch.assert_called_once_with("v23b2")


if __name__ == "__main__":
    unittest.main()
