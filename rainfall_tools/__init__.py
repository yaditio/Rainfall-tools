"""Rainfall Tools - QGIS plugin entry point.

This module is imported by QGIS when the plugin is loaded. QGIS calls
:func:`classFactory` with the :class:`qgis.gui.QgisInterface` instance.
"""


def classFactory(iface):  # noqa: N802 - QGIS requires this exact name
    """Create and return the plugin instance.

    :param iface: QGIS interface object provided by the application.
    :returns: An instance of :class:`rainfall_tools.plugin.RainfallToolsPlugin`.
    """
    from .plugin import RainfallToolsPlugin

    return RainfallToolsPlugin(iface)
