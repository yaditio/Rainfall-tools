"""Spatial interpolation algorithms.

The ``processing`` package name mirrors the layout suggested in the project
plan. These modules are Qt-free where possible: the numerical kernels work on
plain tuples and floats, and only the QGIS-facing helpers (geometry building,
layer writing) import PyQGIS.
"""
