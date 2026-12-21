"""Every plugin under examples/ passes its own tests and the checks publishing adds.

The examples are documentation: one that stops working misleads whoever copies it.
"""
import os
import shutil

import pytest

from datafitch_cli import cli

EXAMPLES = os.path.join(os.path.dirname(__file__), os.pardir, "examples")
NAMES = sorted(n for n in os.listdir(EXAMPLES) if os.path.isfile(os.path.join(EXAMPLES, n, "plugin.yaml")))


def test_there_are_examples():
    assert len(NAMES) >= 5


@pytest.mark.parametrize("name", NAMES)
def test_example_passes_every_check(tmp_path, name):
    # A copy, so running the CLI never writes .datafitch/ into the repository.
    folder = shutil.copytree(os.path.join(EXAMPLES, name), str(tmp_path / name))
    assert cli.main(["plugin", "test", folder, "--publish-checks", "--no-color"]) == cli.OK


@pytest.mark.parametrize("name", NAMES)
def test_example_uses_the_example_publisher(name):
    with open(os.path.join(EXAMPLES, name, "plugin.yaml"), encoding="utf-8") as f:
        assert "\nid: example.%s\n" % name in f.read()
