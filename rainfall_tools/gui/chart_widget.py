"""Rainfall chart view.

A small matplotlib chart that plots the rainfall held in a
:class:`~rainfall_tools.core.rainfall_model.RainfallDataset`, one line per
station. Missing values are drawn as gaps, never as zeros, so a gap in the
record stays visible.

The chart is shared by the Open-Meteo tab and the Manual Rainfall tab, so both
sources are visualised the same way.

matplotlib is used rather than Qt Charts because Qt Charts is not shipped with
this QGIS build, while matplotlib is already present in the QGIS Python
environment.
"""

from __future__ import annotations

from typing import Optional

from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.dates import AutoDateLocator, ConciseDateFormatter, date2num
from matplotlib.figure import Figure
from qgis.PyQt.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..core.rainfall_model import RainfallDataset

#: Message shown when there is nothing to draw.
EMPTY_MESSAGE = "No rainfall data to plot yet."


def _group_by_station(
    dataset: RainfallDataset,
) -> dict[str, list[tuple[object, Optional[float]]]]:
    """Group observations by station, sorted by timestamp.

    ``None`` values are kept so matplotlib draws them as gaps.
    """
    grouped: dict[str, list[tuple[object, Optional[float]]]] = {}
    for observation in dataset.observations:
        grouped.setdefault(observation.station_id, []).append(
            (observation.timestamp, observation.rainfall_mm)
        )
    for points in grouped.values():
        points.sort(key=lambda item: item[0])
    return grouped


class RainfallChartWidget(QWidget):
    """Line chart of rainfall over time, one series per station."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._figure = Figure(figsize=(7.5, 4.0), layout="constrained")
        self._canvas = FigureCanvasQTAgg(self._figure)
        self._axes = self._figure.add_subplot(111)
        self._series_count = 0

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._canvas)

        self._draw_empty()

    # -- public API -------------------------------------------------------

    @property
    def series_count(self) -> int:
        """Number of station series currently drawn."""
        return self._series_count

    def station_labels(self) -> list[str]:
        """Return the legend labels of the drawn series."""
        return [text.get_text() for text in self._axes.get_legend().get_texts()] \
            if self._axes.get_legend() is not None else []

    def plot_dataset(self, dataset: RainfallDataset) -> int:
        """Draw *dataset* and return the number of series plotted.

        Stations without any observation are skipped. A station whose values are
        all missing is still drawn, as an empty series, so the gap is obvious.
        """
        grouped = _group_by_station(dataset)
        if not grouped:
            self._draw_empty()
            return 0

        self._axes.clear()
        for station_id, points in grouped.items():
            station = dataset.stations.get(station_id)
            label = station.station_name if station else station_id
            moments = [moment for moment, _ in points]
            values = [value for _, value in points]
            self._axes.plot(
                date2num(moments),
                values,
                marker="o",
                markersize=3.5,
                linewidth=1.4,
                label=label,
            )

        self._axes.set_xlabel("Date")
        self._axes.set_ylabel("Rainfall (mm)")
        self._axes.grid(True, linestyle=":", alpha=0.5)
        self._axes.legend(loc="best", fontsize="small")
        locator = AutoDateLocator(minticks=3, maxticks=9)
        self._axes.xaxis.set_major_locator(locator)
        self._axes.xaxis.set_major_formatter(ConciseDateFormatter(locator))
        self._axes.margins(x=0.02)

        self._series_count = len(grouped)
        self._canvas.draw_idle()
        return self._series_count

    def plot_series(
        self, series: "dict[str, Optional[float]]"
    ) -> int:
        """Draw a date → average mm series and return 1 when plotted.

        Used for whole-dataset interpolation results: one line named
        "Catchment average". ``None`` values are drawn as gaps.
        """
        if not series:
            self._draw_empty()
            return 0

        import datetime as _dt

        moments = [date2num([_dt.date.fromisoformat(d)])[0] for d in sorted(series)]
        values = [series[d] for d in sorted(series)]

        self._axes.clear()
        self._axes.plot(
            moments,
            values,
            marker="o",
            markersize=3.5,
            linewidth=1.4,
            color="#1f77b4",
            label="Catchment average",
        )
        self._axes.set_xlabel("Date")
        self._axes.set_ylabel("Rainfall (mm)")
        self._axes.grid(True, linestyle=":", alpha=0.5)
        self._axes.legend(loc="best", fontsize="small")
        locator = AutoDateLocator(minticks=3, maxticks=9)
        self._axes.xaxis.set_major_locator(locator)
        self._axes.xaxis.set_major_formatter(ConciseDateFormatter(locator))
        self._axes.margins(x=0.02)

        self._series_count = 1
        self._canvas.draw_idle()
        return self._series_count

    def save_image(self, path: str, *, dpi: int = 200) -> str:
        """Save the current figure to *path* (PNG or JPG) and return it.

        :raises ValueError: when there is nothing plotted yet.
        """
        if self._series_count == 0:
            raise ValueError("There is no chart to save yet.")
        self._figure.savefig(path, dpi=dpi)
        return path

    # -- internals --------------------------------------------------------

    def _draw_empty(self) -> None:
        """Reset the axes and show the placeholder message."""
        self._axes.clear()
        self._axes.set_xticks([])
        self._axes.set_yticks([])
        self._axes.text(
            0.5,
            0.5,
            EMPTY_MESSAGE,
            ha="center",
            va="center",
            transform=self._axes.transAxes,
            color="#666666",
        )
        self._series_count = 0
        self._canvas.draw_idle()


class _ChartDialogBase(QDialog):
    """Shared plumbing for chart dialogs: the Save image button row."""

    def _build_save_row(self, layout: QVBoxLayout) -> None:
        """Add the Save image button row used by both dialogs."""
        row = QHBoxLayout()
        self.save_image_button = QPushButton("Save image…")
        self.save_image_button.setToolTip(
            "Save the chart as a PNG or JPG image file."
        )
        self.save_image_button.clicked.connect(self._on_save_image)
        row.addWidget(self.save_image_button)
        row.addStretch(1)
        layout.addLayout(row)

    def _on_save_image(self) -> None:
        """Ask for a file name and save the chart image."""
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Save chart image",
            "",
            "PNG image (*.png);;JPEG image (*.jpg);;All files (*)",
        )
        if not path:
            return
        try:
            saved = self.chart.save_image(path)
        except ValueError as error:
            self.summary_label.setText(str(error))
            return
        self.summary_label.setText(f"Chart saved to {saved}.")


class ChartDialog(_ChartDialogBase):
    """Modal window wrapping :class:`RainfallChartWidget`."""

    def __init__(
        self,
        dataset: RainfallDataset,
        *,
        title: str = "Rainfall chart",
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumSize(760, 520)

        layout = QVBoxLayout(self)

        self.chart = RainfallChartWidget(self)
        layout.addWidget(self.chart, 1)

        self.summary_label = QLabel()
        self.summary_label.setWordWrap(True)
        layout.addWidget(self.summary_label)

        self._build_save_row(layout)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        buttons.accepted.connect(self.accept)
        layout.addWidget(buttons)

        self.set_dataset(dataset)

    def set_dataset(self, dataset: RainfallDataset) -> None:
        """Plot *dataset* and refresh the summary line."""
        count = self.chart.plot_dataset(dataset)
        observations = len(dataset.observations)
        missing = sum(1 for item in dataset.observations if item.rainfall_mm is None)
        if count == 0:
            self.summary_label.setText(
                "Nothing to plot. Download or enter rainfall data first."
            )
            return
        self.summary_label.setText(
            f"{count} station(s), {observations} observation(s), "
            f"{missing} missing value(s). Missing values are drawn as gaps."
        )


class SeriesChartDialog(_ChartDialogBase):
    """Window wrapping :class:`RainfallChartWidget` for a series result."""

    def __init__(
        self,
        parent: Optional[QWidget] = None,
        *,
        title: str = "Interpolation series chart",
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumSize(760, 520)

        layout = QVBoxLayout(self)

        self.chart = RainfallChartWidget(self)
        layout.addWidget(self.chart, 1)

        self.summary_label = QLabel()
        self.summary_label.setWordWrap(True)
        layout.addWidget(self.summary_label)

        self._build_save_row(layout)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        buttons.accepted.connect(self.accept)
        layout.addWidget(buttons)

    def set_series(
        self,
        series: "dict[str, Optional[float]]",
        *,
        method: str = "",
    ) -> None:
        """Plot *series* and refresh the summary line."""
        count = self.chart.plot_series(series)
        if count == 0:
            self.summary_label.setText(
                "Nothing to plot. Run \"Interpolate all dates\" first."
            )
            return
        suffix = f" ({method})" if method else ""
        self.summary_label.setText(
            f"Catchment average{suffix}: {len(series)} date(s). "
            "Missing values are drawn as gaps."
        )
