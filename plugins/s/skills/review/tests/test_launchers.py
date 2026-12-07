#!/usr/bin/env python3
"""The `semdiff` and `review-gate` launchers in the plugin's `bin/` run from
any working directory."""

import os
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
BIN = os.path.normpath(os.path.join(HERE, "..", "..", "..", "bin"))


class LauncherTest(unittest.TestCase):
    def _run(self, name, *args):
        with tempfile.TemporaryDirectory() as cwd:
            return subprocess.run([os.path.join(BIN, name), *args], cwd=cwd,
                                  capture_output=True, text=True)

    def test_semdiff_doctor_runs_outside_repo(self):
        r = self._run("semdiff", "doctor")
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_review_gate_help_runs_outside_repo(self):
        r = self._run("review-gate", "--help")
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_launchers_are_executable(self):
        for name in ("semdiff", "review-gate"):
            self.assertTrue(os.access(os.path.join(BIN, name), os.X_OK))


if __name__ == "__main__":
    unittest.main()
