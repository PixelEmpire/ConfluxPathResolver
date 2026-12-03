import os

import pytest

from conflux_path_resolver.exceptions import ParseError, TemplateNotFoundError
from conflux_path_resolver.template import Template

SHOT = 'shot: {pattern: "{root}/{shot}/v{version:03}/{shot}.{frame:04d}.exr"}'


# --- Template.match ---------------------------------------------------------------------------------------

def test_numeric_specs_come_back_as_int():
    t = Template("t", "{root}/{shot}/v{version:03}/{shot}.{frame:04d}.exr")
    assert t.match("/mnt/p/SH010/v004/SH010.0101.exr") == {
        "root": "/mnt/p", "shot": "SH010", "version": 4, "frame": 101,
    }


def test_plain_tokens_stay_strings():
    t = Template("t", "{root}/{shot}_v{version}.{ext}")
    assert t.match("/r/SH010_v004.nk") == {"root": "/r", "shot": "SH010", "version": "004", "ext": "nk"}


def test_no_match_returns_none():
    t = Template("t", "{root}/{shot}/v{version:03}.ma")
    assert t.match("/r/SH010/vXYZ.ma") is None      # non-digit where a number is expected
    assert t.match("/r/SH010/v004.mb") is None      # different literal
    assert t.match("/r/SH010/v004.ma/extra") is None  # must match the whole path


def test_ordinary_tokens_cannot_span_folders():
    t = Template("t", "{root}/{shot}/file.ma")
    assert t.match("/r/a/b/file.ma") == {"root": "/r/a", "shot": "b"}   # root absorbs the extra folder
    t = Template("t", "/fixed/{shot}/file.ma")
    assert t.match("/fixed/a/b/file.ma") is None


def test_repeated_token_must_be_consistent():
    t = Template("t", "{root}/{shot}/{shot}_{task}.ma")
    assert t.match("/r/SH010/SH010_comp.ma") == {"root": "/r", "shot": "SH010", "task": "comp"}
    assert t.match("/r/SH010/SH020_comp.ma") is None


def test_backslashes_accepted_in_path():
    t = Template("t", "{root}/{shot}/file.ma")
    assert t.match("Z:\\projects\\SH010\\file.ma") == {"root": "Z:/projects", "shot": "SH010"}


def test_path_tokens_declared_by_template():
    t = Template("t", "{root}/{sub}/{shot}.ma", path_tokens=["sub"])
    assert t.match("/r/a/b/SH010.ma") == {"root": "/r", "sub": "a/b", "shot": "SH010"}
    plain = Template("t", "/r/{sub}/{shot}.ma")
    assert plain.match("/r/a/b/SH010.ma") is None


def test_literal_regex_characters_are_escaped():
    t = Template("t", "{root}/{shot}+(v1).ma")
    assert t.match("/r/SH010+(v1).ma") == {"root": "/r", "shot": "SH010"}
    assert t.match("/r/SH010+v1.ma") is None


def test_wildcard_literals_match_loosely():
    t = Template("t", "{root}/{shot}/v*/{shot}_comp.nk")
    assert t.match("/r/SH010/v004/SH010_comp.nk") == {"root": "/r", "shot": "SH010"}


def test_env_vars_are_expanded(monkeypatch):
    monkeypatch.setenv("CONFLUX_PARSE_ROOT", "/studio")
    t = Template("t", "$CONFLUX_PARSE_ROOT/{project}/file")
    assert t.match("/studio/p/file") == {"project": "p"}
    assert t.match("/other/p/file") is None


def test_escaped_braces_are_literal():
    t = Template("t", "{root}/{{literal}}/{shot}")
    assert t.match("/r/{literal}/s") == {"root": "/r", "shot": "s"}


@pytest.mark.skipif(os.name != "nt", reason="case-insensitive matching is Windows only")
def test_case_insensitive_on_windows():
    assert Template("t", "{root}/Shots/{shot}").match("Z:/p/shots/SH010") == {"root": "Z:/p", "shot": "SH010"}


# --- PathResolver.parse / find_template -------------------------------------------------------------------

def test_parse_roundtrip(make_resolver):
    resolver = make_resolver(SHOT)
    context = {"root": "Z:/projects", "shot": "SH010", "version": 4, "frame": 101}
    path = resolver.resolve("shot", context)
    assert path == "Z:/projects/SH010/v004/SH010.0101.exr"
    assert resolver.parse("shot", path) == context
    assert resolver.resolve("shot", resolver.parse("shot", path)) == path


def test_parse_wrong_template_or_path(make_resolver):
    resolver = make_resolver(SHOT)
    with pytest.raises(ParseError):
        resolver.parse("shot", "/not/a/match.txt")
    with pytest.raises(TemplateNotFoundError):
        resolver.parse("missing", "/x")


def test_parse_error_is_a_resolve_error(make_resolver):
    from conflux_path_resolver.exceptions import ResolveError
    with pytest.raises(ResolveError):
        make_resolver(SHOT).parse("shot", "/nope")


def test_find_template_prefers_most_specific(make_resolver):
    resolver = make_resolver("""
        general: {pattern: "{root}/{name}"}
        shots: {pattern: "{root}/shots/{shot}/work/{name}.ma"}
        assets: {pattern: "{root}/assets/{asset}/work/{name}.ma"}
    """)
    name, context = resolver.find_template("/p/shots/SH010/work/comp.ma")
    assert name == "shots"
    assert context == {"root": "/p", "shot": "SH010", "name": "comp"}
    assert [n for n, _ in resolver.find_templates("/p/shots/SH010/work/comp.ma")] == ["shots", "general"]
    assert resolver.find_template("/p/assets/orc/work/model.ma")[0] == "assets"


def test_find_template_no_match(make_resolver):
    resolver = make_resolver('a: {pattern: "/fixed/{x}"}')
    assert resolver.find_templates("/other/x") == []
    with pytest.raises(ParseError):
        resolver.find_template("/other/x")


# --- Against the shipped templates ------------------------------------------------------------------------

@pytest.fixture
def shipped():
    import logging
    from conflux_path_resolver.resolver import PathResolver
    from conflux_path_resolver.template_loader import TemplateLoader
    base = os.path.join(os.path.dirname(__file__), "..", "templates")
    quiet = logging.getLogger("conflux.tests")
    loader = TemplateLoader([os.path.join(base, n) for n in ("base.yaml", "assets.yaml", "shots.yaml")], logger=quiet)
    return PathResolver(loader, logger=quiet)


@pytest.mark.parametrize("template_name,context", [
    ("shot_workfile", {"root": "Z:/projects", "project": "dragonfire", "sequence": "SQ001", "shot": "SH010",
                       "task": "comp", "version": "004", "ext": "nk"}),
    ("asset_publish", {"root": "Z:/projects", "project": "dragonfire", "asset_type": "char", "asset_name": "orc",
                       "task": "model", "version": "002", "ext": "abc"}),
    ("render_frames", {"root": "Z:/projects", "project": "dragonfire", "sequence": "SQ002", "shot": "SH020",
                       "task": "lighting", "version": "001", "frame": "1001", "ext": "exr"}),
    ("render_frames", {"root": "Z:/projects", "project": "dragonfire", "sequence": "SQ001", "shot": "SH010",
                       "task": "comp", "version": "004", "frame": "####", "ext": "exr"}),
])
def test_shipped_templates_roundtrip(shipped, template_name, context):
    path = shipped.resolve(template_name, context)
    assert shipped.parse(template_name, path) == context
    assert shipped.find_template(path) == (template_name, context)
