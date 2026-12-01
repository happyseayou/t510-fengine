from __future__ import annotations

from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
SERVER = ROOT / "scripts/stage-36/t510_stage36_explorer.py"
WEB = ROOT / "scripts/stage-36/web/explorer"
KATEX = WEB / "katex"


class Stage36ExplorerTests(unittest.TestCase):
    def test_server_is_stage36_and_read_only(self) -> None:
        source = SERVER.read_text(encoding="utf-8")
        self.assertIn('DATA_ROOT = Path("/var/lib/t510").resolve()', source)
        self.assertIn("T510_STAGE36_SIMPLE_EXPLORER_CONFIG_V1", source)
        self.assertIn("T510_STAGE36_SIMPLE_EXPLORER_META_V1", source)
        self.assertIn("Stage 36：TIME_ONLY", source)
        self.assertIn("def do_POST", source)
        self.assertIn("self.send_bytes(405", source)


    def test_static_page_uses_local_fixed_assets_and_comparison(self) -> None:
        html = (WEB / "index.html").read_text(encoding="utf-8")
        js = (WEB / "stage36-app.js").read_text(encoding="utf-8")
        self.assertIn("Stage 36：", html)
        self.assertIn('id="stageComparison"', html)
        self.assertIn('/static/plotly-strict.min.js', html)
        self.assertIn('/static/stage36-app.js', html)
        self.assertIn("META.stage35_comparison", js)
        self.assertIn("数值放大本身不代表科学性能改善", js)
        self.assertIn('name: "PL 温度"', js)
        self.assertIn('yaxis: "y2"', js)
        self.assertIn('text: "PL 温度 (°C)"', js)
        self.assertIn("未插值为功率的", js)


    def test_local_katex_bundle_is_complete(self) -> None:
        self.assertGreater((KATEX / "katex.min.js").stat().st_size, 200_000)
        self.assertGreater((KATEX / "katex.min.css").stat().st_size, 20_000)
        self.assertGreaterEqual(len(list((KATEX / "fonts").glob("KaTeX_*"))), 60)

    def test_visibility_legend_binds_amplitude_and_phase(self) -> None:
        source = (WEB / "stage36-app.js").read_text(encoding="utf-8")
        self.assertEqual(source.count("legendgroup: legendGroup"), 3)
        self.assertIn('groupclick: "togglegroup"', source)


if __name__ == "__main__":
    unittest.main()
