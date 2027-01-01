import unittest
from unittest.mock import patch

from linux_mgr.modules.power import dgpu
from linux_mgr.modules.power.service import summarize_power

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

    @patch.object(dgpu.ct, "CDLL")
    def test_metrics_reads_power_and_usage_in_one_session(self, load):
        lib = load.return_value
        lib.nvmlInit_v2.return_value = 0
        lib.nvmlDeviceGetHandleByPciBusId_v2.return_value = 0

        def sample_rates(handle, out):
            out._obj.gpu = 42
            return 0

        def sample_power(handle, out):
            out._obj.value = 12345
            return 0

        lib.nvmlDeviceGetUtilizationRates.side_effect = sample_rates
        lib.nvmlDeviceGetPowerUsage.side_effect = sample_power
        with patch.object(dgpu, "read_dgpu_power_state", return_value="D0"):
            metrics = dgpu.read_metrics(PCI, "D0", "direct", False)
        self.assertEqual(metrics, {"usage_percent": 42, "power_w": 12.3})
        self.assertEqual(lib.nvmlInit_v2.call_count, 1)
        lib.nvmlShutdown.assert_called_once()

    @patch.object(dgpu.ct, "CDLL")
    def test_metrics_power_unsupported_is_none(self, load):
        lib = load.return_value
        lib.nvmlInit_v2.return_value = 0
        lib.nvmlDeviceGetHandleByPciBusId_v2.return_value = 0
        lib.nvmlDeviceGetUtilizationRates.return_value = 3
        lib.nvmlDeviceGetPowerUsage.return_value = 3
        with patch.object(dgpu, "read_dgpu_power_state", return_value="D0"):
            metrics = dgpu.read_metrics(PCI, "D0", "direct", False)
        self.assertEqual(metrics, {"usage_percent": None, "power_w": None})
        lib.nvmlShutdown.assert_called_once()

    @patch.object(dgpu.ct, "CDLL")
    def test_metrics_skips_nvml_when_asleep(self, load):
        self.assertEqual(
            dgpu.read_metrics(PCI, "D3cold", "direct", False),
            {"usage_percent": None, "power_w": None},
        )
        load.assert_not_called()


class TestPowerSummary(unittest.TestCase):
    def test_ac_sums_apu_dgpu_and_charging(self) -> None:
        summary = summarize_power(24.5, 12.3, 0.0, True)
        self.assertEqual(summary, {
            "apu_w": 24.5,
            "dgpu_w": 12.3,
            "battery_w": 0.0,
            "total_w": 36.8,
            "source": "ac",
        })
        charging = summarize_power(24.5, 12.3, 8.2, True)
        self.assertEqual(charging["total_w"], 45.0)

    def test_battery_uses_pack_discharge(self) -> None:
        summary = summarize_power(24.5, 12.3, -48.2, False)
        self.assertEqual(summary["total_w"], 48.2)
        self.assertEqual(summary["source"], "battery")

    def test_missing_sensors_are_not_filled_with_zero(self) -> None:
        summary = summarize_power(None, None, None, True)
        self.assertEqual(summary["total_w"], None)
        self.assertEqual(summary["apu_w"], None)
        self.assertEqual(summary["dgpu_w"], None)
        fallback = summarize_power(18.0, None, 0.0, False)
        self.assertEqual(fallback["total_w"], 18.0)
