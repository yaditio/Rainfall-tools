"""Main dock widget hosting the four Rainfall Tools tabs."""

from __future__ import annotations

from typing import Optional

from qgis.gui import QgsDockWidget, QgsMapCanvas
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QTabWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from ..core.rainfall_repository import InMemoryRainfallRepository, RainfallRepository
from .interpolation_widget import InterpolationWidget
from .manual_rainfall_widget import ManualRainfallWidget
from .meteostat_widget import MeteostatWidget
from .openmeteo_widget import OpenMeteoWidget

TAB_OPENMETEO = 0
TAB_METEOSTAT = 1
TAB_MANUAL = 2
TAB_INTERPOLATION = 3

class RainfallToolsDock(QgsDockWidget):
    """Dockable panel containing the Open-Meteo, Meteostat, Manual and Interpolation tabs.

    Args:
        repository: Shared data store. Defaults to a fresh in-memory repository.
        canvas: Map canvas used for point picking. Optional.
        parent: Optional Qt parent.
    """

    def __init__(
        self,
        repository: Optional[RainfallRepository] = None,
        canvas: Optional[QgsMapCanvas] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__("Rainfall Tools", parent)
        self.setObjectName("RainfallToolsDock")

        self._repository = repository or InMemoryRainfallRepository()

        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(6, 6, 6, 6)

        self.tabs = QTabWidget()
        self.openmeteo_widget = OpenMeteoWidget(self._repository)
        self.meteostat_widget = MeteostatWidget(self._repository)
        self.manual_widget = ManualRainfallWidget(self._repository)
        self.interpolation_widget = InterpolationWidget(self._repository)

        self.tabs.addTab(self.openmeteo_widget, "Open-Meteo")
        self.tabs.addTab(self.meteostat_widget, "Meteostat")
        self.tabs.addTab(self.manual_widget, "Manual Rainfall")
        self.tabs.addTab(self.interpolation_widget, "Interpolation")
        self.tabs.currentChanged.connect(self._on_tab_changed)

        layout.addWidget(self.tabs)

        # Scroll instead of clipping: the dock can be any height and every
        # button (push/load, run, export) stays reachable.
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(container)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.setWidget(scroll)
        self.resize(420, 640)

        footer = QWidget()
        footer_layout = QHBoxLayout(footer)
        footer_layout.setContentsMargins(0, 0, 0, 0)
        footer_layout.addStretch(1)
        self.help_button = QPushButton("Help…")
        self.help_button.setToolTip("Show a short guide to the four tabs.")
        self.help_button.clicked.connect(self._show_help)
        footer_layout.addWidget(self.help_button)
        layout.addWidget(footer)

        if canvas is not None:
            self.openmeteo_widget.set_canvas(canvas)

    # -- accessors --------------------------------------------------------

    @property
    def repository(self) -> RainfallRepository:
        """The shared data store."""
        return self._repository

    def set_canvas(self, canvas: Optional[QgsMapCanvas]) -> None:
        """Attach the map canvas used for point picking."""
        self.openmeteo_widget.set_canvas(canvas)

    def tab_count(self) -> int:
        """Number of tabs, for smoke tests."""
        return self.tabs.count()

    def tab_titles(self) -> list[str]:
        """Tab titles, for smoke tests."""
        return [self.tabs.tabText(i) for i in range(self.tabs.count())]

    def _on_tab_changed(self, index: int) -> None:
        """Refresh the interpolation date list when its tab is opened."""
        if self.tabs.widget(index) is self.interpolation_widget:
            self.interpolation_widget.refresh_dates()

    def _show_help(self) -> None:
        """Show a short usage guide in a non-modal dialog."""
        dialog = HelpDialog(self)
        dialog.show()


class HelpDialog(QDialog):
    """Short usage guide for the four tabs."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Rainfall Tools — Help")
        self.setMinimumSize(520, 420)

        layout = QVBoxLayout(self)
        browser = QTextBrowser()
        browser.setOpenExternalLinks(True)
        browser.setHtml(HELP_HTML)
        layout.addWidget(browser)

        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        layout.addWidget(close)


HELP_HTML = """
<h2>Rainfall Tools</h2>
<p>Four tabs share one data repository.</p>

<h3>Open-Meteo</h3>
<p>Pick a location (type coordinates or click the map), choose a period,
model and interval, then press <b>Download</b>. Data downloads in the
background and lands in the shared repository. <b>Export CSV…</b> writes it
to a file with a provenance header.</p>

<h3>Meteostat</h3>
<p>Pick a country, a city and a weather station in the city's region,
choose a period and interval, then press <b>Download</b>. The station
database is downloaded once and cached. <b>Save to Repository</b> stores
the station and its observations in the shared repository (visible in
Manual Rainfall); <b>Export CSV…</b> and <b>Export Excel…</b> write the
downloaded series to a file without touching the repository.</p>

<h3>Manual Rainfall</h3>
<p>Each station is one row; the <i>Dates…</i> button opens a per-station
rainfall editor. Excel copy/paste works (Ctrl+C / Ctrl+V), and
<b>Import CSV/Excel…</b> loads wide- or long-format files with column
mapping and validation. <b>Push to repository</b> copies the table into the
shared repository; <b>Export CSV…</b> writes the table to a file.
<b>Draw stations</b> adds one polygon to the map: the hull that connects
the outer stations and envelopes every station in the table.</p>

<h3>Interpolation</h3>
<p>Pick a date, tick the boundary polygons to use, choose a method
(arithmetic mean, Thiessen polygons or IDW) and press <b>Run</b>. The
result is written as GeoPackage (stations, Thiessen cells) and GeoTIFF
(IDW grid) when an output folder is given. <b>Draw Thiessen polygons</b>
previews the Voronoi cells on the map at 50% opacity.</p>

<h3>How the methods are calculated</h3>
<p>Let <i>P<sub>i</sub></i> be the rainfall of station <i>i</i> (stations
without a value for the date are excluded) and <i>n</i> the number of
valid stations. All distances and areas are computed in the projected
analysis CRS.</p>
<ul>
<li><b>Arithmetic mean</b> — every station counts equally:
<i>P<sub>avg</sub> = (P<sub>1</sub> + P<sub>2</sub> + … +
P<sub>n</sub>) / n</i>.</li>
<li><b>Thiessen polygons</b> — the boundary is split into Voronoi cells,
one per station; each point inside a cell is closest to that cell's
station. Each cell is clipped to the boundary and its area
<i>A<sub>i</sub></i> weights the station's rainfall:
<i>P<sub>avg</sub> = Σ(A<sub>i</sub> × P<sub>i</sub>) / ΣA<sub>i</sub></i>.
A station with a large cell (no close neighbours) therefore contributes
more than a station in a crowded corner.</li>
<li><b>Inverse distance weighting (IDW)</b> — every grid cell gets its own
value from the stations around it:
<i>P(x) = Σ(P<sub>i</sub> / d<sub>i</sub><sup>p</sup>) /
Σ(1 / d<sub>i</sub><sup>p</sup>)</i>, where <i>d<sub>i</sub></i> is the
distance from the cell to station <i>i</i> and <i>p</i> is the power
parameter (default 2, so weights fall off with the square of distance).
Stations closer to the cell dominate. The catchment average is the mean
of all grid cells inside the boundary.</li>
</ul>

<h3>Notes</h3>
<ul>
<li>Missing rainfall is never treated as 0 mm.</li>
<li>Everything is computed in the projected CRS chosen on the
Interpolation tab (default EPSG:32748).</li>
<li>Thiessen needs at least three stations.</li>
<li>Rainfall data is provided by <a
href="https://open-meteo.com">Open-Meteo</a>, licensed under
<a href="https://open-meteo.com/en/licence">CC BY 4.0</a>.</li>
<li>Rainfall data is provided by <a
href="https://meteostat.net">Meteostat</a>, licensed under
<a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a>.</li>
<li>Rainfall Tools is free software under the GNU Affero General Public
License version 3 (AGPL-3.0).</li>
</ul>
"""
