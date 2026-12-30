import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from linux_mgr.modules.power import gpu, global_gpu as policy


class GlobalPolicyTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for item, key, value in [(gpu, "CONFIG", self.root/"config.json"),
                                 (policy, "RUN", self.root),
                                 (policy, "DEFAULT", self.root/"global.env")]:
            cm = patch.object(item, key, value)
            cm.start()
            self.addCleanup(cm.stop)
        gpu.CONFIG.write_text('{"plasma":true,"steam":true,"ardia":true,"chatgpt":true,"giligili":true}')

    def test_all_modes_replace_inherited_values(self):
        for name in ("amd", "nvidia"):
            policy.publish(name)
            self.assertEqual(policy.active(), name)
            env = dict(line.split("=",1) for line in policy.DEFAULT.read_text().splitlines())
            self.assertEqual(set(env),set(policy.VARS)-{"LM_PLASMA_GPU"})
            self.assertEqual(env["__NV_PRIME_RENDER_OFFLOAD"],"1" if name=="nvidia" else "0")
        policy.publish("system")
        self.assertFalse(policy.DEFAULT.exists())

    def test_preserve_pins_and_restart(self):
        with patch.object(policy,"choices",return_value=[{"key":"giligili","name":"GiliGili"}]):
            gpu.route("giligili","amd")
            gpu.configure("global",True)
            with patch.object(gpu.restart,"relaunch") as fn:
                gpu.restart_apps("nvidia")
                fn.assert_not_called()
                gpu.route("giligili","auto")
                gpu.restart_apps("nvidia")
                self.assertEqual(fn.call_args.args[0],"giligili")
            self.assertTrue(gpu.options()["restart_giligili"])

    def test_app_menu_pin_system_and_remove(self):
        gpu.configure("global",True)
        with patch.object(policy,"choices",return_value=[{"key":"demo","name":"Demo"}]), \
             patch.object(gpu,"current",return_value="nvidia"), \
             patch.dict(os.environ,{"LM_GLOBAL_GPU":"nvidia",**gpu.NVIDIA}):
            gpu.route("demo","amd")
            self.assertEqual(gpu.menu_env("demo")["DRI_PRIME"],gpu.AMD["DRI_PRIME"])
            gpu.route("demo","system")
            self.assertFalse(set(gpu.menu_env("demo")) & set(policy.VARS))
            gpu.route("demo","auto")
            self.assertEqual(gpu.menu_env("demo")["__NV_PRIME_RENDER_OFFLOAD"],"1")

    def test_session_template_cleanup(self):
        with patch.object(policy,"unit_path",return_value=self.root/"systemd/user/app-demo@.service.d"/policy.FILE) as path, \
             patch.object(policy.subprocess,"run") as reload:
            self.assertTrue(policy.apply_routes({"demo":"amd"}))
            self.assertIn("lm-route-amd.env",path.return_value.read_text())
            self.assertFalse(policy.apply_routes({"demo":"amd"}))
            self.assertEqual(reload.call_count,1)
            policy.apply_routes({"demo":"system"})
            self.assertIn("UnsetEnvironment",path.return_value.read_text())
            policy.apply_routes({})
            self.assertFalse(path.return_value.exists())

    def test_reject_paths_and_unknown_apps(self):
        with self.assertRaises(ValueError):
            policy.unit_path("../oops")
        with patch.object(policy,"choices",return_value=[]), self.assertRaises(ValueError):
            gpu.route("missing","nvidia")
