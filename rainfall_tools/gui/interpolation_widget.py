"""Spatial interpolation tab.

Fully wired in Phase 5: pick a dataset date, boundary layer, method and
outputs, then run on a background task. Results are reported in a summary box
and written to GeoPackage / GeoTIFF when paths are given.
"""

from __future__ import annotations

import datetime as _dt
from typing import Optional

from qgis.core import (
    Qgis,
    QgsApplication,
    QgsGeometry,
    QgsMapLayerProxyModel,
    QgsProject,
)
from qgis.gui import QgsMapLayerComboBox
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QStackedWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from ..core.coordinate_utils import crs_from_authid, suggest_utm_authid
from ..core.rainfall_repository import RainfallRepository
from ..processing.dataset_bridge import available_dates
from ..tasks.interpolation_task import InterpolationTask, SeriesInterpolationTask
from .widgets import CrsSelector

METHOD_ARITHMETIC = "arithmetic"
METHOD_THIESSEN = "thiessen"
METHOD_IDW = "idw"


class InterpolationWidget(QWidget):
    """Configure and run spatial interpolation of rainfall."""

    def __init__(
        self,
        repository: RainfallRepository,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._repository = repository
        self._task: Optional[InterpolationTask] = None
        self._series_task: Optional[SeriesInterpolationTask] = None
        self._series_result: "dict[str, Optional[float]]" = {}
        self._series_skipped: list[str] = []
        self._last_union_skips: list[str] = []
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)

        layout.addWidget(self._build_input_group())
        layout.addWidget(self._build_method_group())
        layout.addWidget(self._build_parameters_group())
        layout.addWidget(self._build_output_group())
        layout.addWidget(self._build_result_group())
        layout.addStretch(1)

    # -- UI construction -----------------------------------------------------

    def _build_input_group(self) -> QGroupBox:
        group = QGroupBox("Input")
        form = QFormLayout(group)

        self.date_combo = QComboBox()
        self.date_combo.setEnabled(False)
        form.addRow("Rainfall date:", self.date_combo)

        self.boundary_layer_combo = QgsMapLayerComboBox()
        self.boundary_layer_combo.setFilters(
            QgsMapLayerProxyModel.Filter.PolygonLayer
        )
        self.boundary_layer_combo.setAllowEmptyLayer(True)
        self.boundary_layer_combo.layerChanged.connect(self._on_boundary_changed)
        form.addRow("Boundary layer:", self.boundary_layer_combo)

        self.boundary_feature_list = QListWidget()
        self.boundary_feature_list.setToolTip(
            "Tick the boundary polygons to use. Tick several to interpolate "
            "over their combined area."
        )
        self.boundary_feature_list.setMinimumHeight(90)
        self.boundary_feature_list.itemChanged.connect(self._on_features_changed)
        form.addRow("Boundary features:", self.boundary_feature_list)

        feature_buttons = QHBoxLayout()
        self.check_all_button = QPushButton("Check all")
        self.check_all_button.clicked.connect(
            lambda: self._set_all_checked(True)
        )
        self.uncheck_all_button = QPushButton("Uncheck all")
        self.uncheck_all_button.clicked.connect(
            lambda: self._set_all_checked(False)
        )
        feature_buttons.addWidget(self.check_all_button)
        feature_buttons.addWidget(self.uncheck_all_button)
        feature_buttons.addStretch(1)
        form.addRow("", feature_buttons)

        self.boundary_area_label = QLabel("No boundary features selected.")
        self.boundary_area_label.setWordWrap(True)
        self.boundary_area_label.setStyleSheet("color: #555;")
        form.addRow("", self.boundary_area_label)

        self.analysis_crs = CrsSelector()
        self.analysis_crs.set_authid("EPSG:32748")
        self.analysis_crs.crsChanged.connect(self._refresh_area_label)
        form.addRow("Analysis CRS (projected):", self.analysis_crs)

        return group

    def _build_method_group(self) -> QGroupBox:
        group = QGroupBox("Method")
        form = QFormLayout(group)

        self.method_combo = QComboBox()
        self.method_combo.addItem("Arithmetic mean", METHOD_ARITHMETIC)
        self.method_combo.addItem("Thiessen polygons (Voronoi)", METHOD_THIESSEN)
        self.method_combo.addItem("Inverse distance weighting (IDW)", METHOD_IDW)
        self.method_combo.currentIndexChanged.connect(self._on_method_changed)
        form.addRow("Interpolation method:", self.method_combo)

        self.method_description = QLabel()
        self.method_description.setWordWrap(True)
        self.method_description.setStyleSheet("color: #555;")
        form.addRow("", self.method_description)

        return group

    def _build_parameters_group(self) -> QGroupBox:
        group = QGroupBox("Parameters")
        layout = QVBoxLayout(group)

        self.parameter_stack = QStackedWidget()
        self.parameter_stack.addWidget(self._build_arithmetic_page())
        self.parameter_stack.addWidget(self._build_thiessen_page())
        self.parameter_stack.addWidget(self._build_idw_page())
        layout.addWidget(self.parameter_stack)

        return group

    def _build_arithmetic_page(self) -> QWidget:
        page = QWidget()
        form = QFormLayout(page)
        label = QLabel(
            "Every station receives the same value: the unweighted mean of all "
            "station measurements for the selected date. Missing values are "
            "excluded and counted. No spatial output is produced."
        )
        label.setWordWrap(True)
        form.addRow(label)
        return page

    def _build_thiessen_page(self) -> QWidget:
        page = QWidget()
        form = QFormLayout(page)

        label = QLabel(
            "Voronoi cells are built from station locations, clipped to the "
            "boundary, and each cell is assigned its station's value. "
            "Area-weighted statistics are reported."
        )
        label.setWordWrap(True)
        form.addRow(label)
        return page

    def _build_idw_page(self) -> QWidget:
        page = QWidget()
        form = QFormLayout(page)

        self.idw_power = QDoubleSpinBox()
        self.idw_power.setRange(0.1, 10.0)
        self.idw_power.setSingleStep(0.5)
        self.idw_power.setValue(2.0)
        self.idw_power.setDecimals(2)
        form.addRow("Power parameter:", self.idw_power)

        self.idw_neighbours = QSpinBox()
        self.idw_neighbours.setRange(0, 9999)
        self.idw_neighbours.setValue(0)
        self.idw_neighbours.setSpecialValueText("All stations")
        form.addRow("Nearest N stations:", self.idw_neighbours)

        self.idw_cell_size = QDoubleSpinBox()
        self.idw_cell_size.setRange(0.0001, 10000.0)
        self.idw_cell_size.setDecimals(4)
        self.idw_cell_size.setValue(100.0)
        self.idw_cell_size.setSuffix(" map units")
        form.addRow("Output cell size:", self.idw_cell_size)

        label = QLabel(
            "Values are computed block-wise so large rasters do not exhaust "
            "memory. Output is written as a GeoTIFF and clipped to the boundary."
        )
        label.setWordWrap(True)
        form.addRow(label)
        return page

    def _build_output_group(self) -> QGroupBox:
        group = QGroupBox("Output")
        form = QFormLayout(group)

        self.gpkg_path = QLineEdit()
        self.gpkg_path.setPlaceholderText("Optional GeoPackage for Thiessen cells…")
        gpkg_browse = QPushButton("Browse…")
        gpkg_browse.clicked.connect(self._on_browse_gpkg)
        gpkg_row = QHBoxLayout()
        gpkg_row.addWidget(self.gpkg_path, 1)
        gpkg_row.addWidget(gpkg_browse)
        form.addRow("GeoPackage:", gpkg_row)

        self.raster_path = QLineEdit()
        self.raster_path.setPlaceholderText("Optional GeoTIFF for IDW…")
        raster_browse = QPushButton("Browse…")
        raster_browse.clicked.connect(self._on_browse_raster)
        raster_row = QHBoxLayout()
        raster_row.addWidget(self.raster_path, 1)
        raster_row.addWidget(raster_browse)
        form.addRow("GeoTIFF:", raster_row)

        self.voronoi_dir = QLineEdit()
        self.voronoi_dir.setPlaceholderText(
            "Directory for the drawn Thiessen GeoPackage…"
        )
        voronoi_browse = QPushButton("Browse…")
        voronoi_browse.clicked.connect(self._on_browse_voronoi_dir)
        voronoi_row = QHBoxLayout()
        voronoi_row.addWidget(self.voronoi_dir, 1)
        voronoi_row.addWidget(voronoi_browse)
        form.addRow("Thiessen output folder:", voronoi_row)

        self.draw_voronoi_button = QPushButton("Draw Thiessen polygons")
        self.draw_voronoi_button.setToolTip(
            "Build Voronoi cells from the station locations, add them to the "
            "map as a new layer and save them (plus the checked boundary "
            "clipped by the cells) into a GeoPackage in the output folder."
        )
        self.draw_voronoi_button.clicked.connect(self._on_draw_voronoi)
        form.addRow("", self.draw_voronoi_button)

        buttons = QHBoxLayout()
        self.run_button = QPushButton("Run interpolation")
        self.run_button.clicked.connect(self._on_run)
        self.run_series_button = QPushButton("Interpolate all dates")
        self.run_series_button.setToolTip(
            "Run Thiessen interpolation once per date in the dataset and "
            "collect one catchment-average value per date. Dataset "
            "interpolation is only available for the Thiessen method."
        )
        self.run_series_button.clicked.connect(self._on_run_series)
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.setEnabled(False)
        self.cancel_button.clicked.connect(self._on_cancel)
        buttons.addWidget(self.run_button)
        buttons.addWidget(self.run_series_button)
        buttons.addWidget(self.cancel_button)
        buttons.addStretch(1)
        form.addRow("", buttons)

        self._on_method_changed()
        return group

    def _build_result_group(self) -> QGroupBox:
        group = QGroupBox("Result")
        layout = QVBoxLayout(group)

        self.result_view = QTextEdit()
        self.result_view.setReadOnly(True)
        self.result_view.setPlaceholderText(
            "Run an interpolation to see the catchment average and report here."
        )
        self.result_view.setMinimumHeight(120)
        layout.addWidget(self.result_view)

        result_buttons = QHBoxLayout()
        self.export_series_button = QPushButton("Export series CSV/Excel…")
        self.export_series_button.setToolTip(
            "Write the per-date catchment averages of the last whole-dataset "
            "run to a CSV or Excel file."
        )
        self.export_series_button.setEnabled(False)
        self.export_series_button.clicked.connect(self._on_export_series)
        self.series_chart_button = QPushButton("Chart series…")
        self.series_chart_button.setToolTip(
            "Plot the per-date catchment averages of the last whole-dataset "
            "run as a chart."
        )
        self.series_chart_button.setEnabled(False)
        self.series_chart_button.clicked.connect(self._on_series_chart)
        result_buttons.addWidget(self.export_series_button)
        result_buttons.addWidget(self.series_chart_button)
        result_buttons.addStretch(1)
        layout.addLayout(result_buttons)

        return group

    # -- slots ----------------------------------------------------------------

    def _on_method_changed(self) -> None:
        method = self.method_combo.currentData()
        if method == METHOD_ARITHMETIC:
            self.parameter_stack.setCurrentIndex(0)
            self.method_description.setText(
                "Simplest method. Produces a single uniform value; useful as a "
                "baseline or for very small, dense networks."
            )
        elif method == METHOD_THIESSEN:
            self.parameter_stack.setCurrentIndex(1)
            self.method_description.setText(
                "Area-weighted polygons. Good for sparse networks where each "
                "station represents a surrounding area."
            )
        else:
            self.parameter_stack.setCurrentIndex(2)
            self.method_description.setText(
                "Distance-weighted raster. Smooth output that respects station "
                "proximity; the usual choice for continuous rainfall surfaces."
            )

    def _on_boundary_changed(self) -> None:
        """Default the analysis CRS and rebuild the feature checklist."""
        layer = self.boundary_layer()
        self._populate_features()
        if layer is None:
            return
        extent = layer.extent()
        if extent.isEmpty():
            return
        centre = extent.center()
        try:
            authid = suggest_utm_authid(centre.x(), centre.y())
            if crs_from_authid(authid).isGeographic():
                return
            self.analysis_crs.set_authid(authid)
        except (RuntimeError, ValueError):
            # Suggestion is best-effort only; keep the current CRS on failure.
            return

    def _populate_features(self) -> None:
        """Fill the checklist with every polygon feature of the layer."""
        self.boundary_feature_list.blockSignals(True)
        self.boundary_feature_list.clear()
        layer = self.boundary_layer()
        if layer is not None:
            name_field = self._name_field_index(layer)
            for feature in layer.getFeatures():
                label = str(feature.id())
                if name_field >= 0:
                    value = feature[name_field]
                    if value not in (None, ""):
                        label = f"{feature.id()}: {value}"
                item = QListWidgetItem(label)
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(Qt.CheckState.Checked)
                item.setData(Qt.ItemDataRole.UserRole, int(feature.id()))
                self.boundary_feature_list.addItem(item)
        self.boundary_feature_list.blockSignals(False)
        self._refresh_area_label()

    @staticmethod
    def _name_field_index(layer) -> int:
        """Index of the first text field usable as a feature label, or -1."""
        from qgis.PyQt.QtCore import QMetaType

        for index, field in enumerate(layer.fields()):
            if field.type() == QMetaType.Type.QString:
                return index
        return -1

    def _set_all_checked(self, checked: bool) -> None:
        """Check or uncheck every feature in the list."""
        state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        self.boundary_feature_list.blockSignals(True)
        for row in range(self.boundary_feature_list.count()):
            self.boundary_feature_list.item(row).setCheckState(state)
        self.boundary_feature_list.blockSignals(False)
        self._refresh_area_label()

    def _on_features_changed(self, _item) -> None:
        self._refresh_area_label()

    def _refresh_area_label(self) -> None:
        """Show the summed geometric area of the ticked features."""
        union = self._checked_union()
        if union is None or union.isEmpty():
            self.boundary_area_label.setText("No boundary features selected.")
            return
        self.boundary_area_label.setText(
            f"Total checked area: {union.area():,.2f} square map units "
            f"({len(self.checked_feature_ids())} feature(s))."
        )

    def _on_browse_gpkg(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self, "Save GeoPackage", "", "GeoPackage (*.gpkg)"
        )
        if path:
            self.gpkg_path.setText(path)

    def _on_browse_raster(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self, "Save GeoTIFF", "", "GeoTIFF (*.tif *.tiff)"
        )
        if path:
            self.raster_path.setText(path)

    def _on_browse_voronoi_dir(self) -> None:
        directory = QFileDialog.getExistingDirectory(
            self, "Thiessen output folder", self.voronoi_dir.text().strip()
        )
        if directory:
            self.voronoi_dir.setText(directory)

    def _on_run(self) -> None:
        dataset = self._repository.to_dataset()
        if dataset.is_empty():
            QMessageBox.information(
                self,
                "Rainfall Tools",
                "There is no rainfall data yet. Download or import data first.",
            )
            return

        date = self.selected_date()
        if date is None:
            QMessageBox.information(
                self,
                "Rainfall Tools",
                "No rainfall date is available. The dataset has no observations.",
            )
            return

        method = self.selected_method()
        boundary_wkt = None
        if method in (METHOD_THIESSEN, METHOD_IDW):
            boundary_wkt = self._boundary_wkt()
            if boundary_wkt is None:
                return

        if method == METHOD_IDW:
            from ..core.coordinate_utils import crs_from_authid

            if crs_from_authid(self.analysis_crs.authid()).isGeographic():
                QMessageBox.information(
                    self,
                    "Rainfall Tools",
                    "The analysis CRS is geographic (degrees). IDW needs a "
                    "projected CRS in metres, otherwise the cell size is "
                    "interpreted in degrees and the raster collapses. Pick a "
                    "UTM CRS in 'Analysis CRS (projected)'.",
                )
                return

        task = InterpolationTask(
            dataset,
            date,
            method,
            self.analysis_crs.authid(),
            boundary_wkt,
            power=self.idw_power.value(),
            nearest=self.idw_neighbours.value(),
            cell_size=self.idw_cell_size.value(),
            raster_path=self.raster_path.text().strip(),
            gpkg_path=self.gpkg_path.text().strip(),
        )
        task.taskCompleted.connect(self._on_task_completed)
        task.taskTerminated.connect(self._on_task_terminated)
        self._task = task
        self._set_running(True)
        QgsApplication.taskManager().addTask(task)

    def _on_cancel(self) -> None:
        if self._task is not None:
            self._task.cancel()

    def _on_draw_voronoi(self) -> None:
        """Draw raw Voronoi cells and the clipped boundary as map layers."""
        from rainfall_tools.processing import thiessen
        from rainfall_tools.processing.dataset_bridge import station_points
        from rainfall_tools.processing.raster_writer import thiessen_map_layer

        values = station_points(
            self._repository.to_dataset(), self.analysis_crs.authid()
        )
        if len(values) < 3:
            QMessageBox.information(
                self,
                "Rainfall Tools",
                "Not enough stations to draw Thiessen polygons: add at least "
                f"three stations with X and Y coordinates (got {len(values)}).",
            )
            return

        try:
            cells = thiessen.voronoi_cells(values)
        except Exception as error:  # noqa: BLE001 - surfaced to the user
            QMessageBox.critical(self, "Rainfall Tools", str(error))
            return

        boundary_wkt = self._boundary_wkt()

        # The raw Voronoi envelope is orders of magnitude larger than the
        # station spread, so drawn cells are clipped to a padded box around
        # the stations to keep the layer at map scale.
        display = thiessen.station_envelope(values)
        drawn_cells = [
            (station, cell.intersection(display))
            for station, cell in cells
        ]

        project = QgsProject.instance()
        drawn = ["Thiessen (Voronoi)"]
        project.addMapLayer(
            thiessen_map_layer(
                drawn[0], drawn_cells, self.analysis_crs.authid()
            )
        )

        if boundary_wkt is not None:
            from shapely import wkt as shapely_wkt

            boundary = shapely_wkt.loads(boundary_wkt)
            clipped = [
                (station, cell.intersection(boundary))
                for station, cell in cells
            ]
            drawn.append("Thiessen boundary (clipped)")
            project.addMapLayer(
                thiessen_map_layer(
                    drawn[-1], clipped, self.analysis_crs.authid()
                )
            )

        directory = self.voronoi_dir.text().strip()
        if directory:
            self._save_voronoi_layers(directory, cells, boundary_wkt)

        QMessageBox.information(
            self,
            "Rainfall Tools",
            "Thiessen polygons drawn as new layer(s): " + ", ".join(drawn),
        )

    def _save_voronoi_layers(
        self, directory: str, cells, boundary_wkt: Optional[str]
    ) -> None:
        """Save the drawn cells (and clipped boundary) to a GeoPackage."""
        import os

        from rainfall_tools.processing.raster_writer import write_thiessen_layer

        path = os.path.join(directory, "thiessen_voronoi.gpkg")
        write_thiessen_layer(
            path, cells, self.analysis_crs.authid(), layer_name="voronoi"
        )
        if boundary_wkt:
            from shapely import wkt as shapely_wkt

            boundary = shapely_wkt.loads(boundary_wkt)
            clipped = [
                (station, cell.intersection(boundary))
                for station, cell in cells
            ]
            write_thiessen_layer(
                path, clipped, self.analysis_crs.authid(),
                layer_name="boundary_clipped",
            )

    def _on_task_completed(self) -> None:
        task = self._task
        self._set_running(False)
        if task is not None and task.result is not None:
            self.result_view.setPlainText(task.result.summary())

    def _on_task_terminated(self) -> None:
        task = self._task
        self._set_running(False)
        message = (task.error if task is not None else "") or "Interpolation failed"
        QMessageBox.critical(self, "Rainfall Tools", message)

    def _on_run_series(self) -> None:
        """Interpolate every dataset date and collect one value per date."""
        dataset = self._repository.to_dataset()
        if dataset.is_empty():
            QMessageBox.information(
                self,
                "Rainfall Tools",
                "There is no rainfall data yet. Download or import data first.",
            )
            return

        method = self.selected_method()
        if method != METHOD_THIESSEN:
            QMessageBox.information(
                self,
                "Rainfall Tools",
                "Dataset interpolation (all dates) is only available for the "
                "Thiessen polygons method. Select Thiessen and try again.",
            )
            return
        boundary_wkt = self._boundary_wkt()
        if boundary_wkt is None:
            return

        task = SeriesInterpolationTask(
            dataset,
            method,
            self.analysis_crs.authid(),
            boundary_wkt,
        )
        task.taskCompleted.connect(self._on_series_completed)
        task.taskTerminated.connect(self._on_series_terminated)
        self._series_task = task
        self._set_running(True)
        QgsApplication.taskManager().addTask(task)

    def _on_series_completed(self) -> None:
        task = self._series_task
        self._set_running(False)
        if task is None:
            return
        self._series_result = dict(task.series)
        self._series_skipped = list(task.skipped)
        lines = [
            f"Series interpolation ({task.method}) — {len(self._series_result)} date(s)."
        ]
        if self._series_skipped:
            lines.append(
                "Skipped dates: " + ", ".join(self._series_skipped)
            )
        lines.append("")
        for date_text in sorted(self._series_result):
            value = self._series_result[date_text]
            shown = "no data" if value is None else f"{value:.2f} mm"
            lines.append(f"{date_text}: {shown}")
        self.result_view.setPlainText("\n".join(lines))
        self.export_series_button.setEnabled(True)
        self.series_chart_button.setEnabled(True)

    def _on_series_terminated(self) -> None:
        task = self._series_task
        self._set_running(False)
        message = (task.error if task is not None else "") or "Series interpolation failed"
        QMessageBox.critical(self, "Rainfall Tools", message)

    def _on_export_series(self) -> None:
        """Write the last series result to a CSV or Excel file."""
        if not self._series_result:
            QMessageBox.information(
                self,
                "Rainfall Tools",
                "Run \"Interpolate all dates\" first to produce a series.",
            )
            return
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Export interpolation series",
            "",
            "CSV files (*.csv);;Excel files (*.xlsx);;All files (*)",
        )
        if not path:
            return
        from ..services.export_service import (
            ExportError,
            export_series_to_csv,
            export_series_to_excel,
        )

        try:
            if path.lower().endswith(".xlsx"):
                destination = export_series_to_excel(
                    self._series_result, path, skipped=self._series_skipped
                )
            else:
                destination = export_series_to_csv(
                    self._series_result, path, skipped=self._series_skipped
                )
        except ExportError as error:
            QMessageBox.critical(self, "Rainfall Tools", str(error))
            return
        QMessageBox.information(
            self,
            "Rainfall Tools",
            f"Series exported to {destination}.",
        )

    def _on_series_chart(self) -> None:
        """Show the last series result as a chart dialog."""
        if not self._series_result:
            QMessageBox.information(
                self,
                "Rainfall Tools",
                "Run \"Interpolate all dates\" first to produce a series.",
            )
            return
        from .chart_widget import SeriesChartDialog

        dialog = SeriesChartDialog(self)
        dialog.set_series(self._series_result, method=self.selected_method())
        dialog.show()

    # -- helpers ---------------------------------------------------------------

    def _checked_union(self) -> Optional[QgsGeometry]:
        """Union of every ticked feature, in the analysis CRS.

        Every polygon part of every ticked feature is kept, so the union's
        area is the total geometric area of the checked features.
        """
        layer = self.boundary_layer()
        if layer is None:
            return None
        ids = self.checked_feature_ids()
        if not ids:
            return None

        analysis_authid = self.analysis_crs.authid()
        transform = None
        if layer.crs().authid() != analysis_authid:
            from qgis.core import QgsCoordinateTransform

            transform = QgsCoordinateTransform(
                layer.crs(),
                crs_from_authid(analysis_authid),
                QgsProject.instance().transformContext(),
            )

        parts = []
        skipped: list[str] = []
        for feature_id in ids:
            feature = layer.getFeature(feature_id)
            if not feature.isValid() or feature.geometry().isNull():
                skipped.append(f"feature {feature_id}: no geometry")
                continue
            geometry = QgsGeometry(feature.geometry())
            if transform is not None:
                try:
                    result = geometry.transform(transform)
                except Exception as error:  # noqa: BLE001 - reported below
                    skipped.append(
                        f"feature {feature_id}: transform failed ({error})"
                    )
                    continue
                if result != Qgis.GeometryOperationResult.Success:
                    skipped.append(
                        f"feature {feature_id}: transform failed "
                        f"(result {result})"
                    )
                    continue
            if geometry.isNull() or geometry.isEmpty():
                skipped.append(f"feature {feature_id}: empty after transform")
                continue
            parts.append(geometry)
        self._last_union_skips = skipped
        if not parts:
            return None
        union = QgsGeometry.unaryUnion(parts)
        if union.isNull() or union.isEmpty():
            # GEOS can fail on self-touching or invalid inputs; fall back to
            # collecting the parts so the run can proceed without the union.
            combined = QgsGeometry()
            for part in parts:
                combined = combined.combine(part)
            union = combined
        if union.isNull() or union.isEmpty():
            return None
        return union

    def _boundary_wkt(self) -> Optional[str]:
        """WKT of the ticked boundary features, in the analysis CRS."""
        if self.boundary_layer() is None:
            QMessageBox.information(
                self,
                "Rainfall Tools",
                "Choose a boundary layer, or switch to the arithmetic mean "
                "method which needs no boundary.",
            )
            return None
        if not self.checked_feature_ids():
            QMessageBox.information(
                self,
                "Rainfall Tools",
                "Tick at least one boundary feature to interpolate over.",
            )
            return None
        union = self._checked_union()
        if union is None or union.isEmpty():
            message = (
                "The ticked boundary features contain no polygon geometry."
            )
            if self._last_union_skips:
                message += " Skipped: " + "; ".join(self._last_union_skips)
            QMessageBox.information(
                self,
                "Rainfall Tools",
                message,
            )
            return None
        return union.asWkt()

    def _set_running(self, running: bool) -> None:
        self.run_button.setEnabled(not running)
        self.run_series_button.setEnabled(not running)
        self.cancel_button.setEnabled(running)

    # -- accessors ---------------------------------------------------------------

    def selected_method(self) -> str:
        """Return the selected method key."""
        return self.method_combo.currentData()

    def boundary_layer(self):
        """The polygon layer chosen as clip boundary, or ``None``."""
        return self.boundary_layer_combo.currentLayer()

    def checked_feature_ids(self) -> list[int]:
        """Feature ids of the ticked boundary polygons, in list order."""
        ids = []
        for row in range(self.boundary_feature_list.count()):
            item = self.boundary_feature_list.item(row)
            if item.checkState() == Qt.CheckState.Checked:
                ids.append(int(item.data(Qt.ItemDataRole.UserRole)))
        return ids

    def boundary_area(self) -> float:
        """Total geometric area of the ticked features, or ``0.0``."""
        union = self._checked_union()
        if union is None or union.isEmpty():
            return 0.0
        return union.area()

    def selected_date(self) -> Optional[_dt.date]:
        """The selected rainfall date, or ``None`` when no date exists."""
        data = self.date_combo.currentData()
        return data if isinstance(data, _dt.date) else None

    def idw_parameters(self) -> tuple[float, int, float]:
        """Return ``(power, nearest_n, cell_size)`` for IDW."""
        return (
            self.idw_power.value(),
            self.idw_neighbours.value(),
            self.idw_cell_size.value(),
        )

    def refresh_dates(self) -> None:
        """Rebuild the date list from the repository contents."""
        current = self.selected_date()
        self.date_combo.clear()
        for date in available_dates(self._repository.to_dataset()):
            self.date_combo.addItem(date.isoformat(), date)
        self.date_combo.setEnabled(self.date_combo.count() > 0)
        if current is not None:
            index = self.date_combo.findData(current)
            if index >= 0:
                self.date_combo.setCurrentIndex(index)
