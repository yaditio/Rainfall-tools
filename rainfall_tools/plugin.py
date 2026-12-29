"""QGIS plugin entry point for Rainfall Tools."""

from __future__ import annotations

import os
from typing import Optional

from qgis.core import Qgis, QgsApplication
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtWidgets import QAction

from .gui.main_dialog import RainfallToolsDock

PLUGIN_NAME = "Rainfall Tools"
MENU_NAME = "&Rainfall Tools"


class RainfallToolsPlugin:
    """Registers the toolbar action and dock widget with QGIS.

    Args:
        iface: The QGIS interface object supplied by :func:`classFactory`.
    """

    def __init__(self, iface) -> None:
        self.iface = iface
        self.action: Optional[QAction] = None
        self.help_action: Optional[QAction] = None
        self.dock: Optional[RainfallToolsDock] = None

    # -- lifecycle --------------------------------------------------------

    def initGui(self) -> None:  # noqa: N802 - QGIS API name
        """Create the toolbar action and menu entry."""
        icon = QIcon(os.path.join(os.path.dirname(__file__), "resources", "icon.svg"))

        self.action = QAction(icon, PLUGIN_NAME, self.iface.mainWindow())
        self.action.setObjectName("RainfallToolsAction")
        self.action.setCheckable(True)
        self.action.setToolTip("Open the Rainfall Tools panel")
        self.action.setStatusTip(
            "Download, edit and interpolate rainfall data"
        )
        self.action.triggered.connect(self._toggle_dock)

        self.help_action = QAction("Rainfall Tools &Help", self.iface.mainWindow())
        self.help_action.setObjectName("RainfallToolsHelpAction")
        self.help_action.setToolTip("Show the Rainfall Tools help")
        self.help_action.triggered.connect(self._show_help)

        self.iface.addToolBarIcon(self.action)
        self.iface.addPluginToMenu(MENU_NAME, self.action)
        self.iface.addPluginToMenu(MENU_NAME, self.help_action)

    def unload(self) -> None:
        """Remove the toolbar action, menu entry and dock widget."""
        if self.help_action is not None:
            self.iface.removePluginMenu(MENU_NAME, self.help_action)
            self.help_action.deleteLater()
            self.help_action = None

        if self.action is not None:
            self.iface.removePluginMenu(MENU_NAME, self.action)
            self.iface.removeToolBarIcon(self.action)
            self.action.deleteLater()
            self.action = None

        if self.dock is not None:
            self.iface.removeDockWidget(self.dock)
            self.dock.deleteLater()
            self.dock = None

    # -- slots ------------------------------------------------------------

    def _toggle_dock(self, checked: bool = True) -> None:
        """Show or hide the dock widget."""
        if self.dock is None:
            self.dock = RainfallToolsDock(
                canvas=self.iface.mapCanvas(),
                parent=self.iface.mainWindow(),
            )
            self.dock.visibilityChanged.connect(self._on_visibility_changed)
            self.iface.addDockWidget(
                Qt.DockWidgetArea.RightDockWidgetArea, self.dock
            )

        self.dock.setVisible(checked)
        if checked:
            self.dock.raise_()

    def _on_visibility_changed(self, visible: bool) -> None:
        if self.action is not None and self.action.isChecked() != visible:
            self.action.setChecked(visible)

    def _show_help(self) -> None:
        """Show the help dialog (creating the dock first if needed)."""
        if self.dock is None:
            self._toggle_dock(True)
        if self.dock is not None:
            self.dock._show_help()
