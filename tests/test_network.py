from __future__ import annotations

import json
import subprocess
import unittest
from unittest.mock import patch

from linux_mgr.modules.network import service


class TestNetwork(unittest.TestCase):
    @patch.object(service.Path, "read_text", return_value="ENABLED=no\n")
    @patch.object(service.subprocess, "run")
    def test_local_snapshot(self, run, read_text) -> None:
        outputs = {
            ("ip", "-j", "address", "show"): json.dumps([{
                "ifname": "test0",
                "operstate": "UP",
                "addr_info": [{"local": "192.0.2.1"}, {"local": "2001:db8::1"}],
            }, {"ifname": "test1", "operstate": "DOWN"}]),
            ("systemctl", "show", "--property=Id,LoadState,ActiveState,SubState",
             "tailscaled.service", "flclash-helper.service", "ufw.service"): (
                "Id=tailscaled.service\nActiveState=active\nSubState=running\n\n"
                "Id=flclash-helper.service\nLoadState=not-found\nActiveState=inactive\n\n"
                "Id=ufw.service\nActiveState=active\nSubState=exited\n"
            ),
            ("ufw", "status"): "Status: inactive\n",
            ("ss", "-H", "-lntu"): (
                "tcp LISTEN 0 50 [::]:443 [::]:*\n"
                "tcp LISTEN 0 50 0.0.0.0:443 0.0.0.0:*\n"
                "tcp LISTEN 0 50 127.0.0.1:80 0.0.0.0:*\n"
                "udp UNCONN 0 0 [fe80::1]%test0:443 [::]:*\n"
                "udp UNCONN 0 0 *:* *:*\n"
                "malformed\n"
            ),
        }

        def local_command(command, **options):
            self.assertGreater(options["timeout"], 0)
            self.assertFalse(options.get("shell"))
            return subprocess.CompletedProcess(command, 0, outputs[tuple(command)])

        run.side_effect = local_command
        snapshot = service.network_status()
        self.assertEqual(run.call_count, len(outputs))
        read_text.assert_called_once()
        self.assertEqual(snapshot["interfaces"][0]["addresses"], ["192.0.2.1", "2001:db8::1"])
        self.assertEqual(snapshot["interfaces"][1]["addresses"], [])
        self.assertEqual(snapshot["services"]["tailscaled.service"], "active/running")
        self.assertEqual(snapshot["services"]["flclash-helper.service"], "not-found")
        self.assertEqual(snapshot["services"]["ufw.service"], "active/exited")
        self.assertEqual(snapshot["ufw"], {"configured": "disabled", "runtime": "inactive"})
        self.assertEqual(snapshot["ports"], {"tcp": [80, 443], "udp": [443]})
        self.assertEqual(json.loads(json.dumps(snapshot)), snapshot)

    @patch.object(service.Path, "read_text", side_effect=PermissionError)
    @patch.object(service.subprocess, "run")
    def test_unavailable_is_not_inactive_or_empty(self, run, read_text) -> None:
        run.side_effect = [
            subprocess.CompletedProcess([], 0, "not json"),
            subprocess.TimeoutExpired("systemctl", 2),
            subprocess.CompletedProcess([], 1, "", "permission denied"),
            FileNotFoundError(),
        ]
        snapshot = service.network_status()
        self.assertIsNone(snapshot["interfaces"])
        self.assertEqual(set(snapshot["services"].values()), {"unknown"})
        self.assertEqual(snapshot["ufw"], {"configured": "unknown", "runtime": "unknown"})
        self.assertIsNone(snapshot["ports"])

    @patch.object(service, "_read", return_value="")
    def test_no_listeners(self, read) -> None:
        self.assertEqual(service._ports(), {"tcp": [], "udp": []})
