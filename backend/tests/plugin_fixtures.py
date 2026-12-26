"""Run existing feature suites with development sources standing in for installed packages.

The plugin lifecycle tests use real account state and the import endpoint instead.
"""
import unittest
from unittest.mock import patch


def installed_features(*ids):
    def setup():
        from backend import plugins
        rows = {pid: dict(enabled=True, agent=True, sha256=plugins.CATALOG[pid]['sha256'])
                for pid in ids}
        unittest.enterModuleContext(patch.object(plugins, 'states', return_value=rows))
        unittest.enterModuleContext(patch.object(plugins, 'package_root',
                                    lambda pid: plugins.BASE/'extensions'/pid))
    return setup
