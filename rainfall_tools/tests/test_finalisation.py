"""Unit tests for Phase 6 finalisation: export wiring, help, packaging."""

import os
import sys
import unittest

sys.path.insert(
    0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
)

from rainfall_tools.core.rainfall_model import (  # noqa: E402
    Observation,
    RainfallDataset,
    Station,
)


def make_dataset():
    dataset = RainfallDataset()
    dataset.add_station(Station("S1", "Alpha", 106.8, -6.2))
    dataset.add_observation(Observation("S1", Observation_TS(2024, 1, 1), 5.6))
    return dataset


def Observation_TS(year, month, day):
    """Small helper so the import block above stays short."""
    import datetime as dt

    return dt.datetime(year, month, day)


class TestMetadata(unittest.TestCase):
    def setUp(self):
        self.meta = _read_metadata()

    def test_version_is_1_1_1(self):
        self.assertEqual(self.meta["version"], "1.1.1")

    def test_minimum_version_is_qgis_4(self):
        self.assertEqual(self.meta["qgisMinimumVersion"], "4.0")

    def test_not_experimental(self):
        self.assertEqual(self.meta["experimental"], "False")

    def test_icon_is_declared(self):
        self.assertTrue(self.meta["icon"])


def _read_metadata():
    path = os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
        "rainfall_tools",
        "metadata.txt",
    )
    meta = {}
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            if "=" in line and not line.startswith(" "):
                key, value = line.split("=", 1)
                meta[key.strip()] = value.strip()
    return meta


class TestManualExportWiring(unittest.TestCase):
    def test_export_handler_exists(self):
        from rainfall_tools.gui.manual_rainfall_widget import ManualRainfallWidget

        self.assertTrue(hasattr(ManualRainfallWidget, "_on_export"))

    def test_export_button_exists(self):
        from qgis.PyQt.QtWidgets import QApplication

        from rainfall_tools.core.rainfall_repository import (
            InMemoryRainfallRepository,
        )
        from rainfall_tools.gui.manual_rainfall_widget import ManualRainfallWidget

        app = QApplication.instance() or QApplication([])
        widget = ManualRainfallWidget(InMemoryRainfallRepository())
        try:
            self.assertEqual(widget.export_button.text(), "Export CSV…")
            self.assertTrue(widget.export_button.isEnabled())
        finally:
            widget.deleteLater()


class TestHelpWiring(unittest.TestCase):
    def test_help_html_exists(self):
        from rainfall_tools.gui.main_dialog import HELP_HTML

        self.assertIn("Open-Meteo", HELP_HTML)
        self.assertIn("Interpolation", HELP_HTML)

    def test_help_dialog_builds(self):
        from qgis.PyQt.QtWidgets import QApplication

        from rainfall_tools.gui.main_dialog import HelpDialog

        app = QApplication.instance() or QApplication([])
        dialog = HelpDialog()
        try:
            self.assertEqual(dialog.windowTitle(), "Rainfall Tools — Help")
        finally:
            dialog.deleteLater()

    def test_dock_has_help_button(self):
        from qgis.PyQt.QtWidgets import QApplication

        from rainfall_tools.gui.main_dialog import RainfallToolsDock

        app = QApplication.instance() or QApplication([])
        dock = RainfallToolsDock()
        try:
            self.assertEqual(dock.help_button.text(), "Help…")
        finally:
            dock.deleteLater()


class TestPackager(unittest.TestCase):
    def test_collect_files_includes_metadata_and_excludes_tests(self):
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(
            os.path.dirname(os.path.abspath(__file__)))), "_dev"))
        try:
            import package as packaging  # noqa: PLC0415 - test-local import
        finally:
            sys.path.pop(0)

        pairs = packaging.collect_files()
        arcnames = [arc for _, arc in pairs]
        self.assertIn("rainfall_tools/metadata.txt", arcnames)
        self.assertTrue(
            any(arc == "rainfall_tools/__init__.py" for arc in arcnames)
        )
        self.assertFalse(
            any("/tests/" in arc for arc in arcnames),
            "tests must not ship in the zip",
        )
        self.assertFalse(
            any("__pycache__" in arc for arc in arcnames)
        )

    def test_read_version(self):
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(
            os.path.dirname(os.path.abspath(__file__)))), "_dev"))
        try:
            import package as packaging  # noqa: PLC0415 - test-local import
        finally:
            sys.path.pop(0)

        self.assertEqual(packaging.read_version(), "1.1.1")


if __name__ == "__main__":
    unittest.main()
