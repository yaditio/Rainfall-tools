"""Shared pytest fixtures for the rainfall_tools test suite.

QGIS classes (QgsVectorLayer, QgsVectorFileWriter, ...) crash the process
with a native fast-fail (0xC0000409) when they are used before a
QgsApplication instance exists and has been initialised. The plugin gets
this for free inside QGIS; the test suite must create it explicitly once
per session.
"""

import os
import sys

import pytest

sys.path.insert(
    0, os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
)


@pytest.fixture(scope="session", autouse=True)
def qgis_application():
    from qgis.core import QgsApplication

    app = QgsApplication([], False)
    QgsApplication.initQgis()
    yield app
    QgsApplication.exitQgis()
