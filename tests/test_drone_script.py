"""Exercise the host helper with a fake Docker and ROS, never a real aircraft."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "drone.sh"


class DroneScriptTests(unittest.TestCase):
    def setUp(self):
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        tmp_path = Path(temp_dir.name)
        bin_dir = tmp_path / "bin"
        bin_dir.mkdir()
        workspace = tmp_path / "workspace"
        (workspace / "install").mkdir(parents=True)
        (workspace / "install" / "setup.bash").write_text(":\n")
        ros_setup = tmp_path / "ros_setup.bash"
        ros_setup.write_text(":\n")
        (bin_dir / "sudo").write_text('#!/bin/bash\nexec "$@"\n')
        (bin_dir / "ros2").write_text(
            '#!/bin/bash\nprintf "ROS: %s\\n" "$*"\n'
            'printf "ENV: %s %s %s\\n" "$RMW_IMPLEMENTATION" "$ROS_DOMAIN_ID" "$ROS_LOCALHOST_ONLY"\n'
        )
        (bin_dir / "docker").write_text(
            """#!/usr/bin/env python3
import json, os, pathlib, subprocess, sys
args = sys.argv[1:]
with open(os.environ["DOCKER_LOG"], "a") as log:
    log.write(json.dumps(args) + "\\n")
state = pathlib.Path(os.environ["DOCKER_STATE"])
if args[0] == "inspect":
    print(state.read_text())
elif args[0] == "start":
    state.write_text("running")
elif args[0] == "exec":
    code = args[4].replace("/workspace/one_drone", os.environ["WORKSPACE"])
    code = code.replace("/opt/ros/humble/setup.bash", os.environ["ROS_SETUP"])
    sys.exit(subprocess.call(["bash", "-c", code, *args[5:]]))
else:
    sys.exit(1)
"""
        )
        for name in ("sudo", "docker", "ros2"):
            (bin_dir / name).chmod(0o755)
        self.state = tmp_path / "state"
        self.state.write_text("running")
        self.log = tmp_path / "log"
        self.env = os.environ | {
            "PATH": f"{bin_dir}:{os.environ['PATH']}",
            "DOCKER_STATE": str(self.state),
            "DOCKER_LOG": str(self.log),
            "WORKSPACE": str(workspace),
            "ROS_SETUP": str(ros_setup),
        }

    def run_action(self, action):
        return subprocess.run(
            ["bash", str(SCRIPT), action], env=self.env, text=True, capture_output=True
        )

    def test_commands_source_environment_and_run_requested_action(self):
        for action, ros_command in [
            ("start", "launch bringup startup.launch.py"),
            ("takeoff", "service call /takeoff std_srvs/srv/Trigger {}"),
            ("land", "service call /land std_srvs/srv/Trigger {}"),
        ]:
            with self.subTest(action=action):
                result = self.run_action(action)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(f"ROS: {ros_command}", result.stdout)
                self.assertIn("ENV: rmw_fastrtps_cpp 0 0", result.stdout)

    def test_start_starts_stopped_container(self):
        self.state.write_text("exited")
        result = self.run_action("start")
        self.assertEqual(result.returncode, 0, result.stderr)
        commands = [json.loads(line) for line in self.log.read_text().splitlines()]
        self.assertEqual([command[0] for command in commands], ["inspect", "start", "inspect", "exec"])

    def test_control_commands_do_not_start_stopped_container(self):
        self.state.write_text("exited")
        for action in ("takeoff", "land", "shell"):
            with self.subTest(action=action):
                self.log.unlink(missing_ok=True)
                result = self.run_action(action)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(
                    [json.loads(line)[0] for line in self.log.read_text().splitlines()],
                    ["inspect"],
                )

    def test_invalid_action_does_not_call_docker(self):
        self.assertEqual(self.run_action("unknown").returncode, 2)
        self.assertFalse(self.log.exists())


if __name__ == "__main__":
    unittest.main()
