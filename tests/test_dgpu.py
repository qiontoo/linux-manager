import unittest
from unittest.mock import patch

from linux_mgr.modules.power import dgpu

PCI = "0000:01:00.0"


class TestDgpu(unittest.TestCase):
    @patch.object(dgpu.ct, "CDLL")
    def test_no_driver_access_when_asleep_or_uncertain(self, load):
        for mode in ("hybrid", "direct"):
            for state in ("D3cold", "D3hot", "unknown", "D2"):
                self.assertIsNone(dgpu.read_usage(PCI, state, mode, False))
            self.assertIsNone(dgpu.read_usage(PCI, "D0", mode, True))
        for mode in ("integrated_only", None):
            self.assertIsNone(dgpu.read_usage(PCI, "D0", mode, False))
        for status in ("suspended", "suspending", "resuming", "unknown"):
            with patch.object(dgpu.Path, "read_text", return_value=status):
                self.assertIsNone(dgpu.read_usage(PCI, "D0", "hybrid", False))
        with patch.object(dgpu.Path, "read_text", side_effect=OSError):
            self.assertIsNone(dgpu.read_usage(PCI, "D0", "hybrid", False))
        load.assert_not_called()

    @patch.object(dgpu.ct, "CDLL")
    def test_suspend_during_init_skips_device(self, load):
        lib = load.return_value
        lib.nvmlInit_v2.return_value = 0
        with patch.object(dgpu, "_active", side_effect=[True, False]):
            self.assertIsNone(dgpu.read_usage(PCI, "D0", "hybrid", False))
        lib.nvmlDeviceGetHandleByPciBusId_v2.assert_not_called()
        lib.nvmlShutdown.assert_called_once()

    @patch.object(dgpu.ct, "CDLL")
    def test_usage_including_zero_and_shutdown(self, load):
        lib = load.return_value
        lib.nvmlInit_v2.return_value = 0
        lib.nvmlDeviceGetHandleByPciBusId_v2.return_value = 0
        for mode, value in (("direct", 0), ("hybrid", 78)):
            def sample(handle, out):
                out._obj.gpu = value
                return 0
            lib.nvmlDeviceGetUtilizationRates.side_effect = sample
            with patch.object(dgpu.Path, "read_text", side_effect=lambda: "active"), \
                    patch.object(dgpu, "read_dgpu_power_state", return_value="D0"):
                self.assertEqual(dgpu.read_usage(PCI, "D0", mode, False), value)
            self.assertEqual(lib.nvmlDeviceGetHandleByPciBusId_v2.call_args.args[0], PCI.encode())
        lib.nvmlDeviceGetUtilizationRates.side_effect = None
        lib.nvmlDeviceGetUtilizationRates.return_value = 3
        self.assertIsNone(dgpu.read_usage(PCI, "D0", "direct", False))
        self.assertEqual(lib.nvmlShutdown.call_count, 3)
        load.side_effect = OSError
        self.assertIsNone(dgpu.read_usage(PCI, "D0", "direct", False))
