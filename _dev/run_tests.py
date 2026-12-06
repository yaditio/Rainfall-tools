"""Run the whole Rainfall Tools test suite inside the QGIS Python environment.

Usage:
    _dev\\qgis_python.ps1 -Script "_dev\\run_tests.py"
"""

import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN_ROOT = os.path.join(os.path.dirname(HERE), "rainfall_tools")

sys.path.insert(0, PLUGIN_ROOT)
sys.path.insert(0, os.path.dirname(PLUGIN_ROOT))

loader = unittest.TestLoader()
suite = loader.discover(start_dir=os.path.join(PLUGIN_ROOT, "tests"), top_level_dir=PLUGIN_ROOT)
result = unittest.TextTestRunner(verbosity=1).run(suite)
print(f"TOTAL: {result.testsRun} run, {len(result.failures)} failures, "
      f"{len(result.errors)} errors, {len(result.skipped)} skipped")
sys.exit(0 if result.wasSuccessful() else 1)
