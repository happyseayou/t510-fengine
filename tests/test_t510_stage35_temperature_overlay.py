from __future__ import annotations

from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
SERVER = ROOT / "scripts/stage-35/t510_stage35_simple_explorer.py"
JAVASCRIPT = ROOT / "scripts/stage-35/web/explorer/app.js"


class Stage35TemperatureOverlayTests(unittest.TestCase):
    def test_server_exposes_sealed_temperature(self) -> None:
        source = SERVER.read_text(encoding="utf-8")
        self.assertIn("T510_STAGE35_TIME_TEMPERATURE_V1", source)
        self.assertIn('"temperature": self.time_temperature', source)
        self.assertIn("timestamps are outside the formal window", source)

    def test_power_plot_uses_temperature_right_axis(self) -> None:
        source = JAVASCRIPT.read_text(encoding="utf-8")
        self.assertIn('name: "PL 温度"', source)
        self.assertIn('yaxis: "y2"', source)
        self.assertIn('text: "PL 温度 (°C)"', source)
        self.assertIn("未插值或外推", source)


    def test_visibility_legend_binds_amplitude_and_phase(self) -> None:
        source = JAVASCRIPT.read_text(encoding="utf-8")
        self.assertEqual(source.count("legendgroup: legendGroup"), 3)
        self.assertIn('groupclick: "togglegroup"', source)


if __name__ == "__main__":
    unittest.main()
