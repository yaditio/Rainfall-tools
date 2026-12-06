"""Coordinate reference system helpers.

These helpers wrap the small subset of PyQGIS CRS functionality the plugin needs.
They are kept separate from the data model so that the model stays importable
without QGIS, while GUI and processing code can use these utilities freely.
"""

from __future__ import annotations

from typing import Optional

from qgis.core import (
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsCoordinateTransformContext,
    QgsPointXY,
    QgsProject,
)

#: Default CRS used for manually entered coordinates.
DEFAULT_CRS_AUTHID = "EPSG:4326"

#: A commonly useful projected CRS for Indonesia (UTM zone 48S).
DEFAULT_PROJECTED_CRS_AUTHID = "EPSG:32748"


def crs_from_authid(authid: str) -> QgsCoordinateReferenceSystem:
    """Build a :class:`QgsCoordinateReferenceSystem` from an authority id.

    :param authid: Identifier such as ``"EPSG:4326"``.
    :raises ValueError: if the identifier is empty or cannot be resolved.
    """
    text = str(authid or "").strip()
    if not text:
        raise ValueError("CRS authority id must not be empty")
    crs = QgsCoordinateReferenceSystem(text)
    if not crs.isValid():
        raise ValueError(f"Unknown or invalid CRS: {authid!r}")
    return crs


def is_valid_authid(authid: str) -> bool:
    """Return ``True`` when ``authid`` resolves to a valid CRS."""
    try:
        crs_from_authid(authid)
    except ValueError:
        return False
    return True


def is_geographic(authid: str) -> bool:
    """Return ``True`` when the CRS uses angular units (degrees)."""
    return crs_from_authid(authid).isGeographic()


def is_projected(authid: str) -> bool:
    """Return ``True`` when the CRS uses linear units (metres)."""
    return not crs_from_authid(authid).isGeographic()


def transform_point(
    x: float,
    y: float,
    source_authid: str,
    target_authid: str,
    context: Optional[QgsCoordinateTransformContext] = None,
) -> tuple[float, float]:
    """Transform a single point between two CRSes.

    :param x: Source X coordinate.
    :param y: Source Y coordinate.
    :param source_authid: Source CRS authority id.
    :param target_authid: Target CRS authority id.
    :param context: Optional transform context. Defaults to the project context.
    :returns: ``(x, y)`` in the target CRS.
    :raises ValueError: if either CRS is invalid or the transform fails.
    """
    source = crs_from_authid(source_authid)
    target = crs_from_authid(target_authid)
    if source == target:
        return float(x), float(y)

    ctx = context or QgsProject.instance().transformContext()
    transform = QgsCoordinateTransform(source, target, ctx)
    try:
        point = transform.transform(QgsPointXY(float(x), float(y)))
    except Exception as exc:  # noqa: BLE001 - QgsCsException is not always exposed
        raise ValueError(
            f"Failed to transform ({x}, {y}) from {source_authid} to {target_authid}: {exc}"
        ) from exc
    return point.x(), point.y()


def ensure_projected_crs(
    authid: str,
    *,
    fallback_authid: str = DEFAULT_PROJECTED_CRS_AUTHID,
) -> str:
    """Return a projected CRS authority id suitable for area and distance work.

    If ``authid`` is already projected it is returned unchanged. Otherwise the
    supplied ``fallback_authid`` is validated and returned.

    :raises ValueError: if the fallback is not a valid projected CRS.
    """
    if is_projected(authid):
        return authid
    if not is_projected(fallback_authid):
        raise ValueError(
            f"Fallback CRS {fallback_authid!r} is not a valid projected CRS"
        )
    return fallback_authid


def suggest_utm_authid(longitude: float, latitude: float) -> str:
    """Suggest a WGS 84 / UTM CRS authority id for a geographic location.

    :param longitude: Longitude in degrees.
    :param latitude: Latitude in degrees.
    :returns: An ``EPSG:32xxx`` authority id.
    """
    zone = int((float(longitude) + 180.0) // 6.0) + 1
    zone = max(1, min(60, zone))
    if float(latitude) >= 0.0:
        epsg = 32600 + zone
    else:
        epsg = 32700 + zone
    return f"EPSG:{epsg}"


def describe_crs(authid: str) -> str:
    """Return a human readable description of a CRS."""
    try:
        crs = crs_from_authid(authid)
    except ValueError:
        return f"{authid} (invalid)"
    description = crs.description() or crs.authid()
    return f"{crs.authid()} - {description}"
