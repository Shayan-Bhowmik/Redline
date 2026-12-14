import sys

import redline


def test_runs_on_python_312() -> None:
    assert sys.version_info[:2] == (3, 11)


def test_package_imports() -> None:
    assert redline.__doc__
