import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from linux_mgr.modules.power import gpu, restart


class RestartTests(unittest.TestCase):
    def test_config_migration_and_opt_out(self):
        with tempfile.TemporaryDirectory() as d, patch.object(gpu, "CONFIG", Path(d)/"policy"):
            gpu.CONFIG.write_text('{"giligili":true,"steam":true}')
            opts = gpu.options()
            self.assertTrue(opts["restart_giligili"])
            for app in ("steam", "ardia", "chatgpt"):
                self.assertFalse(opts["restart_" + app])
            gpu.configure("restart_giligili", False)
            gpu.configure("plasma", True)
            self.assertFalse(gpu.options()["restart_giligili"])
            self.assertTrue(gpu.settings()["steam"])

    def test_stable_change_only(self):
        calls = []
        state = restart.Transitions(calls.append)
        for i, key in enumerate(["system","nvidia","amd","nvidia","nvidia","system","nvidia","amd","amd","amd","amd"]):
            state.update(key,i)
        state.worker.join()
        self.assertEqual(calls, ["amd"])
        state.update("nvidia", 11)
        state.update("nvidia", 14)
        state.worker.join()
        self.assertEqual(calls, ["amd","nvidia"])

    def test_absent_matched_and_user_exit(self):
        with patch.object(restart,"close_window") as close, patch.object(restart,"media"), \
             patch.object(restart,"find",side_effect=[None,(22,"amd"),(22,"nvidia"),None]), \
             patch.object(restart.subprocess,"run") as run:
            for _ in range(3):
                restart.relaunch("giligili","amd","test",lambda:True)
            close.assert_not_called()
            run.assert_not_called()

    def test_no_force_on_cancelled_close(self):
        with patch.object(restart,"close_window") as close, patch.object(restart,"media"), \
             patch.object(restart,"find",return_value=(1,"nvidia")),patch.object(restart.time,"sleep"), \
             patch.object(restart,"report") as report,patch.object(restart.subprocess,"run") as run:
            restart.relaunch("giligili","amd","test",lambda:True)
            close.assert_called_once_with(1)
            report.assert_called_once()
            run.assert_not_called()

    def test_no_seek_different_video(self):
        with patch.object(restart,"media",return_value=("B","Playing",0,"/2",99)), \
             patch.object(restart.time,"sleep"),patch.object(restart,"command") as cmd:
            restart.restore(("A","Playing",30000000,"/1",99))
            cmd.assert_not_called()

    def test_restore_paused_progress(self):
        with patch.object(restart,"media",return_value=("A","Playing",0,"/2",99000000)), \
             patch.object(restart.time,"sleep"),patch.object(restart,"command") as cmd:
            restart.restore(("A","Paused",30000000,"/1",99000000))
            self.assertEqual(cmd.call_args_list[0].args[-4:],("SetPosition","ox","/2","30000000"))
            self.assertEqual(cmd.call_args.args[-1],"Pause")

    def test_skip_game(self):
        with patch.object(restart,"find",return_value=(1,"amd")),patch.object(restart,"steam_busy",return_value=True), \
             patch.object(restart,"report"),patch.object(restart.subprocess,"Popen") as popen:
            restart.relaunch("steam","nvidia","Steam",lambda:True)
            popen.assert_not_called()
