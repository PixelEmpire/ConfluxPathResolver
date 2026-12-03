import textwrap

import pytest

from conflux_path_resolver.resolver import PathResolver
from conflux_path_resolver.template_loader import TemplateLoader


@pytest.fixture
def write_templates(tmp_path):
    """Write a YAML template file into tmp_path and return its path."""
    def _write(text, name="templates.yaml"):
        path = tmp_path / name
        path.write_text(textwrap.dedent(text), encoding="utf-8")
        return str(path)
    return _write


@pytest.fixture
def make_resolver(write_templates):
    """Build a PathResolver from YAML text."""
    def _make(text, **kwargs):
        return PathResolver(loader=TemplateLoader([write_templates(text)]), **kwargs)
    return _make
