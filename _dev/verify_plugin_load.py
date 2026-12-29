"""Verify QGIS's plugin loader discovers and loads Rainfall Tools.

Run with::

    _dev\\qgis_python.ps1 -Script "_dev\\verify_plugin_load.py"
"""

from __future__ import annotations

import os
import sys
import traceback

from qgis.PyQt.QtCore import QCoreApplication

# QGIS resolves its profile directory from the application name, so this must be
# set before QgsApplication is constructed.
QCoreApplication.setOrganizationName("QGIS")
QCoreApplication.setApplicationName("QGIS4")

from qgis.core import Qgis, QgsApplication  # noqa: E402

failures: list[str] = []


class _StubIface:
    """Minimal stand-in for ``QgisInterface`` in a headless run."""

    def __init__(self) -> None:
        from qgis.PyQt.QtWidgets import QMainWindow

        self._window = QMainWindow()
        self.toolbar_icons: list = []
        self.menu_items: list = []
        self.docks: list = []

    def mainWindow(self):  # noqa: N802
        return self._window

    def mapCanvas(self):  # noqa: N802
        return None

    def addToolBarIcon(self, action):  # noqa: N802
        self.toolbar_icons.append(action)

    def removeToolBarIcon(self, action):  # noqa: N802
        if action in self.toolbar_icons:
            self.toolbar_icons.remove(action)

    def addPluginToMenu(self, name, action):  # noqa: N802
        self.menu_items.append((name, action))

    def removePluginMenu(self, name, action):  # noqa: N802
        self.menu_items = [i for i in self.menu_items if i[1] is not action]

    def addDockWidget(self, area, dock):  # noqa: N802
        self.docks.append(dock)

    def removeDockWidget(self, dock):  # noqa: N802
        if dock in self.docks:
            self.docks.remove(dock)


def check(label: str, condition: bool, detail: str = "") -> None:
    if condition:
        print(f"  PASS  {label}")
    else:
        failures.append(f"{label} {detail}".strip())
        print(f"  FAIL  {label} {detail}".strip())


def main() -> int:
    app = QgsApplication([], False)
    app.initQgis()
    print(f"QGIS {Qgis.QGIS_VERSION}")

    try:
        import qgis.utils as qu

        # The desktop application populates plugin_paths during startup; a
        # headless script has to do it explicitly.
        profile_plugins = os.path.join(
            QgsApplication.qgisSettingsDirPath(), "python", "plugins"
        )
        if profile_plugins not in qu.plugin_paths:
            qu.plugin_paths.append(profile_plugins)
        print(f"  plugin path: {profile_plugins}")

        print("\n[1] Plugin discovery")
        qu.updateAvailablePlugins()
        check("rainfall_tools is discoverable", "rainfall_tools" in qu.available_plugins)

        meta = qu.pluginMetadata("rainfall_tools", "name")
        check("metadata name is 'Rainfall Tools'", meta == "Rainfall Tools", f"got {meta!r}")
        version = qu.pluginMetadata("rainfall_tools", "version")
        check("metadata version is 1.1.0", version == "1.1.0", f"got {version!r}")
        min_ver = qu.pluginMetadata("rainfall_tools", "qgisMinimumVersion")
        check("qgisMinimumVersion is 4.0", min_ver == "4.0", f"got {min_ver!r}")
        category = qu.pluginMetadata("rainfall_tools", "category")
        check("category is Analysis", category == "Analysis", f"got {category!r}")
        icon = qu.pluginMetadata("rainfall_tools", "icon")
        check("icon path set", bool(icon), f"got {icon!r}")

        print("\n[2] Plugin load")
        loaded = qu.loadPlugin("rainfall_tools")
        check("loadPlugin succeeded", loaded)
        check("module imported", "rainfall_tools" in sys.modules)

        print("\n[3] Plugin start")
        # A headless QgsApplication has no iface; QGIS desktop supplies one.
        # Install a minimal stand-in so initGui() can be exercised for real.
        if qu.iface is None:
            qu.iface = _StubIface()
            print("  (using stub iface — headless run)")

        started = qu.startPlugin("rainfall_tools")
        check("startPlugin succeeded", started)
        check("plugin registered in qgis.utils.plugins", "rainfall_tools" in qu.plugins)

        plugin = qu.plugins.get("rainfall_tools")
        check("plugin instance exists", plugin is not None)

        if plugin is not None:
            check("plugin created a toolbar action", getattr(plugin, "action", None) is not None)

            print("\n[4] Dock construction through the plugin")
            plugin._toggle_dock(True)
            check("dock created", getattr(plugin, "dock", None) is not None)
            if plugin.dock is not None:
                check("dock has 4 tabs", plugin.dock.tab_count() == 4, f"got {plugin.dock.tab_count()}")
                check(
                    "dock tab titles",
                    plugin.dock.tab_titles()
                    == ["Open-Meteo", "Meteostat", "Manual Rainfall", "Interpolation"],
                    f"got {plugin.dock.tab_titles()}",
                )

            print("\n[5] Plugin unload")
            plugin.unload()
            check("unload cleared the action", getattr(plugin, "action", None) is None)
            check("unload cleared the dock", getattr(plugin, "dock", None) is None)

    except Exception:
        traceback.print_exc()
        failures.append("unhandled exception")
    finally:
        app.exitQgis()

    print("\n" + "=" * 60)
    if failures:
        print(f"FAILED: {len(failures)} check(s)")
        for item in failures:
            print(f"  - {item}")
        return 1
    print("PLUGIN LOADS CLEANLY")
    return 0


if __name__ == "__main__":
    sys.exit(main())
