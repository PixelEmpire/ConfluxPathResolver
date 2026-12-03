import pytest

from conflux_path_resolver.exceptions import InvalidTemplateError, TemplateNotFoundError
from conflux_path_resolver.template_loader import TemplateLoader

CHAIN = """
base:
  pattern: "{root}/{project}"
  defaults: {root: /mnt/projects, a: 1}
  metadata: {type: base, x: 1}
  tags: [base]
mid:
  parent: base
  pattern: "{root}/{project}/mid"
leaf:
  parent: mid
  pattern: "{root}/{project}/leaf"
  defaults: {a: 2, b: 3}
  metadata: {type: leaf}
  tags: [leaf]
"""


def test_defaults_merge_child_wins(write_templates):
    leaf = TemplateLoader([write_templates(CHAIN)]).get("leaf")
    assert leaf.defaults == {"root": "/mnt/projects", "a": 2, "b": 3}


def test_defaults_inherited_when_child_has_none(write_templates):
    mid = TemplateLoader([write_templates(CHAIN)]).get("mid")
    assert mid.defaults == {"root": "/mnt/projects", "a": 1}


def test_metadata_merges(write_templates):
    loader = TemplateLoader([write_templates(CHAIN)])
    assert loader.get("leaf").metadata == {"type": "leaf", "x": 1}
    assert loader.get("mid").metadata == {"type": "base", "x": 1}


def test_tags_are_replaced_not_merged(write_templates):
    assert TemplateLoader([write_templates(CHAIN)]).get("leaf").tags == ["leaf"]


def test_template_root_field_becomes_default_token(make_resolver):
    resolver = make_resolver("""
        t:
          root: /mnt/projects
          pattern: "{root}/{project}/file"
    """)
    assert resolver.resolve("t", {"project": "p"}) == "/mnt/projects/p/file"
    # Caller-supplied root wins and is never prefixed with the template root
    assert resolver.resolve("t", {"project": "p", "root": "Z:/x"}) == "Z:/x/p/file"


def test_circular_inheritance(write_templates):
    path = write_templates("""
        a: {parent: b, pattern: x}
        b: {parent: a, pattern: y}
    """)
    with pytest.raises(InvalidTemplateError):
        TemplateLoader([path])


def test_missing_parent(write_templates):
    with pytest.raises(TemplateNotFoundError):
        TemplateLoader([write_templates("a: {parent: nope, pattern: x}")])


def test_missing_pattern(write_templates):
    with pytest.raises(InvalidTemplateError):
        TemplateLoader([write_templates("a: {tags: [x]}")])


def test_missing_file(tmp_path):
    with pytest.raises(TemplateNotFoundError):
        TemplateLoader([str(tmp_path / "nope.yaml")])


def test_template_files_not_duplicated(write_templates):
    path = write_templates("a: {pattern: x}")
    assert len(TemplateLoader([path, path]).template_files) == 1


def test_later_files_override_earlier(write_templates):
    first = write_templates("a: {pattern: one}", "one.yaml")
    second = write_templates("a: {pattern: two}", "two.yaml")
    assert TemplateLoader([first, second]).get("a").pattern == "two"


def test_add_template_files_from_directory(tmp_path, write_templates):
    write_templates("a: {pattern: one}", "one.yaml")
    write_templates("b: {pattern: two}", "two.yaml")
    loader = TemplateLoader()
    loader.add_template_files_from_directory(str(tmp_path))
    assert set(loader.all()) == {"a", "b"}
    with pytest.raises(FileNotFoundError):
        loader.add_template_files_from_directory(str(tmp_path / "missing"))
