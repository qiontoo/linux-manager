import os
import socket
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from linux_mgr.modules.power import gpu

class GpuPolicyTests(unittest.TestCase):
    def test_giligili_amd_device_view(self):
        with tempfile.TemporaryDirectory() as d:
            dri = Path(d)
            (dri/"by-path").mkdir()
            for kind, name in (("render","renderD130"), ("card","card3")):
                (dri/name).touch()
                (dri/"by-path"/f"pci-0000:05:00.0-{kind}").symlink_to("../"+name)
            env = {}
            args = ["AppRun", "--open-file", "/video/a b.mp4"]
            cmd = gpu.giligili_amd(args, env, dri)
            self.assertEqual(cmd[-4:], ["--",*args])
            self.assertEqual(cmd.count("--dev-bind"), 2)
            self.assertIn(str(dri/"renderD130"), cmd)
            self.assertIn(str(dri/"card3"), cmd)
            self.assertNotIn("/dev/nvidia", " ".join(cmd))
            self.assertEqual(env["LIBVA_DRIVER_NAME"], "radeonsi")
            self.assertEqual(env["CUDA_VISIBLE_DEVICES"], "")

    def test_giligili_only_restricted_on_amd_and_enabled(self):
        with tempfile.TemporaryDirectory() as d, patch.object(gpu, "CONFIG", Path(d) / "gpu.json"):
            for app, enabled, target, restrict in [
                ("giligili",True,"amd",True), ("giligili",True,"nvidia",False),
                ("giligili",False,"amd",False), ("giligili",True,"system",False),
                ("steam",True,"amd",False),
            ]:
                with self.subTest(app=app,enabled=enabled,target=target), \
                     patch.object(gpu,"current",return_value=target), \
                     patch.object(gpu,"settings",return_value={app:enabled}), \
                     patch.object(gpu,"giligili_amd",return_value=["bwrap","AppRun"]) as isolate, \
                     patch.object(os,"execvpe") as execute:
                    gpu.launch(app,["AppRun"])
                    self.assertEqual(isolate.called,restrict)
                    self.assertEqual(execute.call_args.args[0],"bwrap" if restrict else "AppRun")
                    if target=="nvidia":
                        self.assertEqual(execute.call_args.args[2]["__NV_PRIME_RENDER_OFFLOAD"],"1")

    def test_all_power_combinations(self):
        for ac in (False, True, None):
            for mode in (0, 1, 2, None):
                self.assertEqual(gpu.target(dict(gpu_mode_code="hybrid",mode_id=mode), ac),
                                 "nvidia" if ac and mode in (0,1) else "amd")
                self.assertEqual(gpu.target(dict(gpu_mode_code="direct",mode_id=mode), ac),"system")
        self.assertEqual(gpu.target({},True),"system")

    def test_argv_and_inherited_prime(self):
        argv = ["program","a b","--option","https://test.invalid/?a=1&b=2"]
        with tempfile.TemporaryDirectory() as d, \
             patch.object(gpu,"CONFIG",Path(d)/"gpu.json"), \
             patch.object(gpu,"current",return_value="amd"), \
             patch.dict(os.environ,{**gpu.NVIDIA,"LM_PLASMA_GPU":"nvidia"}), \
             patch.object(os,"execvpe") as execute:
            gpu.launch("run", argv)
        cmd, actual, env = execute.call_args.args
        self.assertEqual((cmd,actual),("program",argv))
        self.assertNotIn("__NV_PRIME_RENDER_OFFLOAD",env)
        self.assertNotIn("LM_PLASMA_GPU",env)
        self.assertEqual(env["VK_LOADER_DRIVERS_SELECT"],"*radeon*")

    def test_app_settings(self):
        with tempfile.TemporaryDirectory() as d, patch.object(gpu,"CONFIG",Path(d)/"gpu.json"):
            gpu.configure("steam",True)
            gpu.configure("plasma",True)
            gpu.configure("steam",False)
            self.assertTrue(gpu.settings()["plasma"])
            self.assertFalse(gpu.settings()["steam"])
            with self.assertRaises(ValueError):
                gpu.configure("../bad",True)

    def test_switch_without_restarting_apps(self):
        with tempfile.TemporaryDirectory() as d, patch.object(gpu,"ENV",Path(d)/"env"), \
             patch.object(gpu,"shell_gpu",return_value="amd"),patch.object(gpu.subprocess,"run") as run:
            gpu.sync("amd")
            run.assert_not_called()
            self.assertIn("LM_PLASMA_GPU=amd",gpu.ENV.read_text())

    def test_failed_reload_falls_back(self):
        with tempfile.TemporaryDirectory() as d,patch.object(gpu,"ENV",Path(d)/"env"), \
             patch.object(gpu,"RUNTIME",Path(d)),patch.object(gpu,"shell_gpu",return_value="system"), \
             patch.object(gpu.time,"sleep"),patch.object(gpu.subprocess,"run") as run:
            gpu.sync("nvidia")
            self.assertFalse(gpu.ENV.exists())
            self.assertTrue((Path(d)/"lm-plasma.failed").exists())
            self.assertEqual(run.call_args.args[0][-2:],["restart",gpu.UNIT])

    def test_live_changes_and_unplug(self):
        with tempfile.TemporaryDirectory() as d, socket.socket(socket.AF_UNIX) as server:
            path = str(Path(d)/"daemon.sock")
            server.bind(path)
            server.listen()
            old = socket.socket.connect
            with patch.object(socket.socket,"connect",lambda sock,_: old(sock,path)), \
                 patch.object(gpu,"read_mains_online",side_effect=[True,True,True,False]):
                stream = gpu.live_targets()
                self.assertEqual(next(stream),"system")
                with server.accept()[0] as conn:
                    conn.sendall(b'{"type":"FullStatus","payload":{"gpu_mode_code":"hybrid","mode":1}}\n')
                    self.assertEqual(next(stream),"nvidia")
                    conn.sendall(b'{"type":"ModeChanged","payload":{"mode":2}}\n')
                    self.assertEqual(next(stream),"amd")
                    conn.sendall(b'{"type":"ModeChanged","payload":{"mode":1}}\n')
                    self.assertEqual(next(stream),"amd")
                    stream.close()

    def test_custom_mode_and_dgpu_power_states(self):
        self.assertEqual(gpu.target({"gpu_mode_code": "hybrid", "mode_id": 3}, True), "nvidia")
        self.assertEqual(gpu.target({"gpu_mode_code": "hybrid", "mode_id": 3}, False), "amd")
        self.assertEqual(gpu.target({"gpu_mode_code": "integrated_only", "mode_id": 1}, True), "amd")
        self.assertEqual(
            gpu.target({"gpu_mode_code": "hybrid", "mode_id": 1, "dgpu_power_unknown": True}, True),
            "amd",
        )

    def test_live_targets_handles_gpu_mode_result(self):
        with tempfile.TemporaryDirectory() as d, socket.socket(socket.AF_UNIX) as server:
            path = str(Path(d) / "daemon.sock")
            server.bind(path)
            server.listen()
            old = socket.socket.connect
            with patch.object(socket.socket, "connect", lambda sock, _: old(sock, path)), \
                 patch.object(gpu, "read_mains_online", return_value=True):
                stream = gpu.live_targets()
                self.assertEqual(next(stream), "system")
                with server.accept()[0] as conn:
                    conn.sendall(b'{"type":"FullStatus","payload":{"gpu_mode_code":"hybrid","mode":1}}\n')
                    self.assertEqual(next(stream), "nvidia")
                    conn.sendall(b'{"type":"GpuModeResult","payload":{"success":true,"gpu_mode_code":"integrated_only","dgpu_power_unknown":false}}\n')
                    self.assertEqual(next(stream), "amd")
                    conn.sendall(b'{"type":"GpuModeResult","payload":{"success":true,"gpu_mode_code":"hybrid","dgpu_power_unknown":true}}\n')
                    self.assertEqual(next(stream), "amd")
                    stream.close()
