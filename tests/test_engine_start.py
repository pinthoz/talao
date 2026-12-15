"""The model served at start: the one used last, or the first available."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

# The app's data in a temporary folder, never data/ (the last model, the history).
os.environ["TALAO_DATA"] = str(Path(tempfile.gettempdir()) / "talao-tests")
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


class SwitchTests(unittest.TestCase):
    """Switching models stops only this app's llama-server, and never mid-reading."""

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        for target, value in (("LAST_MODEL_FILE", Path(self.folder.name) / "last_model.txt"),):
            patcher = mock.patch.object(engine, target, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = mock.patch.object(engine, "model_available", return_value=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.runtime = engine.Engine("http://127.0.0.1:8099")
        self.served = [engine.MODELS[0]["gguf_path"].name]
        self.up = [True]  # a kill stops the server, a start brings it back

    def patches(self, busy):
        """The server serves self.served[0]; starting a model makes it serve that one."""
        started = []

        def popen(command, **kwargs):
            started.append(command)
            self.served[0] = Path(command[command.index("-Model") + 1]).name
            self.up[0] = True
            return mock.Mock(pid=4321, poll=mock.Mock(return_value=None))

        return started, [
            mock.patch.object(engine, "llama_server_available", side_effect=lambda url: self.up[0]),
            mock.patch.object(engine, "llama_server_model_file", side_effect=lambda url: self.served[0]),
            mock.patch.object(engine, "llama_server_busy", return_value=busy),
            mock.patch.object(engine.subprocess, "Popen", side_effect=popen),
            mock.patch.object(engine.subprocess, "run", side_effect=lambda *a, **k: self.up.__setitem__(0, False)),
            mock.patch.object(engine, "listening_pid", return_value=777),
            mock.patch.object(engine, "process_name", return_value="llama-server.exe"),
            mock.patch.object(engine.time, "sleep"),
        ]

    def switch(self, model_id, busy=False):
        started, patchers = self.patches(busy)
        mocks = [patcher.start() for patcher in patchers]
        try:
            self.runtime._switch(model_id)
        finally:
            for patcher in patchers:
                patcher.stop()
        return started, mocks[4]  # subprocess.run

    def test_refuses_while_a_slot_is_reading(self):
        with self.assertRaises(engine.ApiError) as raised:
            self.switch("v23b2", busy=True)
        self.assertEqual(raised.exception.status, 409)
        self.assertIsNone(self.runtime._switching)

    def test_kills_only_the_server_on_its_port_and_passes_the_port(self):
        # The server was not started by this app: only the PID on port 8099 is stopped.
        started, run = self.switch("v23b2")
        kills = [call.args[0] for call in run.call_args_list]
        self.assertEqual(kills, [["taskkill", "/PID", "777", "/F"]])
        self.assertNotIn("/IM", sum(kills, []))
        command = started[0]
        self.assertEqual(command[command.index("-Port") + 1], "8099")
        # Next switch: the window this app started is closed by its PID (and its tree).
        started, run = self.switch("v21")
        kills = [call.args[0] for call in run.call_args_list]
        self.assertEqual(kills[0], ["taskkill", "/PID", "4321", "/T", "/F"])

    def test_leaves_other_programs_on_the_port_alone(self):
        started, patchers = self.patches(False)
        for patcher in patchers:
            patcher.start()
        try:
            clock = iter(range(0, 10_000, 5))  # each look at the clock: 5 s later
            with mock.patch.object(engine, "process_name", return_value="python.exe"), \
                    mock.patch.object(engine.time, "time", side_effect=lambda: next(clock)):
                with self.assertRaises(engine.ApiError) as raised:
                    self.runtime._switch("v23b2")
            self.assertEqual(raised.exception.status, 409)
            self.assertEqual(engine.subprocess.run.call_count, 0)
            self.assertEqual(started, [])  # nothing started on a port still in use
        finally:
            for patcher in patchers:
                patcher.stop()

    def test_a_server_that_does_not_say_whether_it_is_busy_is_left_alone(self):
        # /slots did not answer in time (busy=None) while the server is up: it may be mid-reading.
        started, patchers = self.patches(None)
        for patcher in patchers:
            patcher.start()
        try:
            with self.assertRaises(engine.ApiError) as raised:
                self.runtime._switch("v23b2")
            self.assertEqual(raised.exception.status, 409)
            self.assertEqual(engine.subprocess.run.call_count, 0)
            self.assertEqual(started, [])
        finally:
            for patcher in patchers:
                patcher.stop()
        # A server that is not running says nothing either: then the model is started.
        self.up[0] = False
        started, _ = self.switch("v23b2", busy=None)
        self.assertEqual(len(started), 1)

    def test_the_same_model_is_not_restarted(self):
        started, run = self.switch(engine.MODELS[0]["id"], busy=True)
        self.assertEqual(started, [])
        run.assert_not_called()


class StatusTests(unittest.TestCase):
    def test_the_server_state_is_asked_at_most_every_few_seconds(self):
        runtime = engine.Engine("http://127.0.0.1:1")
        served = engine.MODELS[0]["gguf_path"].name
        clock = [100.0]
        with mock.patch.object(engine, "llama_server_available", return_value=True) as available,                 mock.patch.object(engine, "llama_server_model_file", return_value=served),                 mock.patch.object(engine.time, "monotonic", side_effect=lambda: clock[0]):
            for _ in range(5):
                self.assertEqual(runtime.status()["served"], engine.MODELS[0]["id"])
            self.assertEqual(available.call_count, 1)
            clock[0] += engine.STATUS_SECONDS
            runtime.status()
            self.assertEqual(available.call_count, 2)


class ClassifierLoadTests(unittest.TestCase):
    def test_loaded_once_by_concurrent_readings(self):
        import threading
        import time as clock

        loads = []

        class SlowClassifier:
            def __init__(self):
                loads.append(1)
                clock.sleep(0.05)

        runtime = engine.Engine("http://127.0.0.1:1")
        fake_module = mock.Mock(DocOrientationClassifier=SlowClassifier)
        with mock.patch.dict(sys.modules, {"invoice_doc_orientation": fake_module}):
            threads = [threading.Thread(target=runtime._classifier) for _ in range(6)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
        self.assertEqual(len(loads), 1)
        self.assertIsInstance(runtime._classifier(), SlowClassifier)


if __name__ == "__main__":
    unittest.main()
