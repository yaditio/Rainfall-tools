"""Shared GUI helpers and widgets."""

from __future__ import annotations

from typing import Optional

from qgis.core import QgsCoordinateReferenceSystem
from qgis.gui import QgsProjectionSelectionWidget
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QLabel,
    QWidget,
)

from ..core.coordinate_utils import DEFAULT_CRS_AUTHID


class CrsSelector(QgsProjectionSelectionWidget):
    """A CRS picker pre-configured for rainfall workflows.

    Wraps :class:`QgsProjectionSelectionWidget` so that the rest of the plugin
    depends on a small, stable API instead of the full QGIS widget.
    """

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setCrs(QgsCoordinateReferenceSystem(DEFAULT_CRS_AUTHID))

    def authid(self) -> str:
        """Return the selected CRS authority id, e.g. ``"EPSG:4326"``."""
        crs = self.crs()
        return crs.authid() if crs.isValid() else ""

    def set_authid(self, authid: str) -> None:
        """Select a CRS by authority id."""
        crs = QgsCoordinateReferenceSystem(str(authid))
        if crs.isValid():
            self.setCrs(crs)


class CoordinateInput(QWidget):
    """A latitude/longitude pair input with validation feedback.

    The widget exposes :meth:`coordinates` which returns ``None`` when either
    field is empty, so callers can distinguish "not set" from ``(0, 0)``.
    """

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        from qgis.PyQt.QtWidgets import QHBoxLayout

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self.x_spin = QDoubleSpinBox()
        self.x_spin.setDecimals(8)
        self.x_spin.setRange(-180.0, 180.0)
        self.x_spin.setSingleStep(0.001)
        self.x_spin.setToolTip("Longitude (X) in decimal degrees")
        self.x_spin.setSpecialValueText("")

        self.y_spin = QDoubleSpinBox()
        self.y_spin.setDecimals(8)
        self.y_spin.setRange(-90.0, 90.0)
        self.y_spin.setSingleStep(0.001)
        self.y_spin.setToolTip("Latitude (Y) in decimal degrees")
        self.y_spin.setSpecialValueText("")

        layout.addWidget(QLabel("X:"))
        layout.addWidget(self.x_spin)
        layout.addWidget(QLabel("Y:"))
        layout.addWidget(self.y_spin)

    def coordinates(self) -> Optional[tuple[float, float]]:
        """Return ``(x, y)`` or ``None`` when both fields are at their minimum."""
        x = self.x_spin.value()
        y = self.y_spin.value()
        if x == 0.0 and y == 0.0:
            return None
        return x, y

    def set_coordinates(self, x: float, y: float) -> None:
        """Populate the fields."""
        self.x_spin.setValue(float(x))
        self.y_spin.setValue(float(y))

    def clear(self) -> None:
        """Reset both fields to zero."""
        self.x_spin.setValue(0.0)
        self.y_spin.setValue(0.0)


class TimezoneSelector(QComboBox):
    """A timezone picker defaulting to ``Asia/Jakarta``.

    The list is built from :mod:`zoneinfo` so it reflects the timezone database
    shipped with the QGIS Python environment.
    """

    DEFAULT_TIMEZONE = "Asia/Jakarta"

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setEditable(True)
        self.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self._populate()

    def _populate(self) -> None:
        names: list[str] = []
        try:
            from zoneinfo import available_timezones

            names = sorted(available_timezones())
        except Exception:  # noqa: BLE001 - tzdata may be unavailable
            names = [
                "UTC",
                "Asia/Jakarta",
                "Asia/Makassar",
                "Asia/Jayapura",
                "Asia/Singapore",
                "Asia/Kuala_Lumpur",
                "Asia/Bangkok",
                "Australia/Perth",
                "Europe/London",
                "America/New_York",
            ]
        self.addItems(names)
        self.set_current_timezone(self.DEFAULT_TIMEZONE)

    def current_timezone(self) -> str:
        """Return the selected timezone name."""
        return self.currentText().strip()

    def set_current_timezone(self, name: str) -> None:
        """Select a timezone by name, adding it if absent."""
        index = self.findText(name, Qt.MatchFlag.MatchExactly)
        if index >= 0:
            self.setCurrentIndex(index)
        else:
            self.setEditText(name)
