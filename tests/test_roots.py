import json
import logging
import sys

import pytest

import resolve_path
from exceptions import RootMapError, UnsafeContextValueError
from resolver import PathResolver
from roots import RootMap, current_platform, normalise
from template_loader import TemplateLoader

ROOTS = {
    "projects": {"windows": "Z:/projects", "linux": "/mnt/projects", "darwin": "/Volumes/projects"},
    "renders": {"windows": "//nas/renders", "linux": "/mnt/renders"},
}
PATTERN = "{root}/{project}/{shot}/work.ma"
TEMPLATES = f't: {{pattern: "{PATTERN}"}}'


def make_resolver(write_templates, platform="linux", roots=ROOTS, text=TEMPLATES):
    loader = TemplateLoader([write_templates(text)], logger=logging.getLogger("conflux.tests.roots"))
    return PathResolver(loader, roots=RootMap(roots, platform=platform), logger=logging.getLogger("conflux.tests.roots"))


# --- normalise --------------------------------------------------------------------------------------------

@pytest.mark.parametrize("raw,expected", [
    ("Z:\\projects\\x", "Z:/projects/x"),
    ("Z:/projects/", "Z:/projects"),
    ("Z:/", "Z:"),
    ("/mnt//projects///x/", "/mnt/projects/x"),
    ("//nas/renders", "//nas/renders"),
    ("\\\\nas\\renders\\", "//nas/renders"),
    ("/", "/"),
])
def test_normalise(raw, expected):
    assert normalise(raw) == expected


def test_current_platform_is_known():
    assert current_platform() in ("windows", "linux", "darwin")
    assert current_platform() == ("windows" if sys.platform.startswith("win") else
                                  "darwin" if sys.platform == "darwin" else "linux")


# --- RootMap ----------------------------------------------------------------------------------------------

def test_local_per_platform():
    for platform, expected in (("windows", "Z:/projects"), ("linux", "/mnt/projects"), ("darwin", "/Volumes/projects")):
        assert RootMap(ROOTS, platform=platform).local("projects") == expected
    assert RootMap(ROOTS, platform="linux").local("projects", "windows") == "Z:/projects"


def test_names_contains_repr():
    roots = RootMap(ROOTS, platform="linux")
    assert roots.names() == ["projects", "renders"]
    assert "projects" in roots and "nope" not in roots
    assert "linux" in repr(roots)


def test_unknown_root_or_missing_platform():
    roots = RootMap(ROOTS, platform="darwin")
    with pytest.raises(RootMapError):
        roots.local("nope")
    with pytest.raises(RootMapError) as info:
        roots.local("renders")             # renders has no darwin mount
    assert "darwin" in str(info.value)
    with pytest.raises(RootMapError):
        roots.local("projects", "plan9")


@pytest.mark.parametrize("bad", [
    {}, None, [], {"a": {}}, {"a": "Z:/x"}, {"a": {"windows": ""}}, {"a": {"windows": 5}}, {"a": {"beos": "/x"}},
])
def test_invalid_configuration(bad):
    with pytest.raises(RootMapError):
        RootMap(bad)


def test_invalid_platform():
    with pytest.raises(RootMapError):
        RootMap(ROOTS, platform="beos")


def test_from_file(tmp_path):
    import yaml
    wrapped = tmp_path / "roots.yaml"
    wrapped.write_text(yaml.safe_dump({"roots": ROOTS}), encoding="utf-8")
    flat = tmp_path / "flat.yaml"
    flat.write_text(yaml.safe_dump(ROOTS), encoding="utf-8")
    assert RootMap.from_file(str(wrapped), platform="linux").local("projects") == "/mnt/projects"
    assert RootMap.from_file(str(flat), platform="windows").local("projects") == "Z:/projects"
    with pytest.raises(RootMapError):
        RootMap.from_file(str(tmp_path / "missing.yaml"))


def test_resolve_name_leaves_other_values_alone():
    roots = RootMap(ROOTS, platform="linux")
    assert roots.resolve_name("projects") == "/mnt/projects"
    assert roots.resolve_name("/some/literal") == "/some/literal"
    assert roots.resolve_name(5) == 5


@pytest.mark.parametrize("path,target,expected", [
    ("Z:/projects/dragonfire/x.nk", "linux", "/mnt/projects/dragonfire/x.nk"),
    ("Z:\\projects\\dragonfire\\x.nk", "linux", "/mnt/projects/dragonfire/x.nk"),
    ("z:/PROJECTS/dragonfire/x.nk", "linux", "/mnt/projects/dragonfire/x.nk"),      # Windows roots ignore case
    ("/mnt/projects/dragonfire/x.nk", "windows", "Z:/projects/dragonfire/x.nk"),
    ("/mnt/projects/dragonfire/x.nk", "darwin", "/Volumes/projects/dragonfire/x.nk"),
    ("/mnt/projects", "windows", "Z:/projects"),                                      # the root itself
    ("/mnt/projects/", "windows", "Z:/projects"),
    ("//nas/renders/a/b.exr", "linux", "/mnt/renders/a/b.exr"),
    ("/mnt/renders/a/b.exr", "windows", "//nas/renders/a/b.exr"),
])
def test_translate(path, target, expected):
    assert RootMap(ROOTS, platform="linux").translate(path, to=target) == expected


def test_translate_defaults_to_this_platform():
    assert RootMap(ROOTS, platform="linux").translate("Z:/projects/x") == "/mnt/projects/x"
    assert RootMap(ROOTS, platform="windows").translate("/mnt/projects/x") == "Z:/projects/x"


def test_translate_errors():
    roots = RootMap(ROOTS, platform="linux")
    with pytest.raises(RootMapError):
        roots.translate("/somewhere/else/x")
    with pytest.raises(RootMapError):
        roots.translate("/mnt/renders/x", to="darwin")   # renders is not mounted on macOS
    with pytest.raises(RootMapError):
        roots.translate("/mnt/projectsX/x")              # a prefix of the text, not of the path


def test_case_is_only_ignored_for_windows_roots():
    roots = RootMap(ROOTS, platform="linux")
    with pytest.raises(RootMapError):
        roots.translate("/MNT/projects/x")


def test_longest_root_wins():
    roots = RootMap({"all": {"linux": "/mnt"}, "projects": {"linux": "/mnt/projects"}}, platform="linux")
    assert roots.to_logical("/mnt/projects/x") == ("projects", "/x")
    assert roots.to_logical("/mnt/other/x") == ("all", "/other/x")
    assert roots.to_logical("/elsewhere") is None


def test_exact_name():
    roots = RootMap(ROOTS, platform="linux")
    assert roots.exact_name("Z:/projects") == "projects"
    assert roots.exact_name("/mnt/projects/") == "projects"
    assert roots.exact_name("/mnt/projects/dragonfire") is None
    assert roots.exact_name(5) is None


# --- PathResolver -----------------------------------------------------------------------------------------

CTX = {"project": "dragonfire", "shot": "SH010"}


def test_resolve_uses_this_platforms_root(write_templates):
    for platform, expected in (("windows", "Z:/projects"), ("linux", "/mnt/projects"), ("darwin", "/Volumes/projects")):
        resolver = make_resolver(write_templates, platform)
        assert resolver.resolve("t", {**CTX, "root": "projects"}) == f"{expected}/dragonfire/SH010/work.ma"


def test_literal_roots_still_work(write_templates):
    resolver = make_resolver(write_templates)
    assert resolver.resolve("t", {**CTX, "root": "/anywhere"}) == "/anywhere/dragonfire/SH010/work.ma"


def test_default_root_name_from_template(write_templates):
    resolver = make_resolver(write_templates, text='t: {pattern: "' + PATTERN + '", defaults: {root: projects}}')
    assert resolver.resolve("t", CTX) == "/mnt/projects/dragonfire/SH010/work.ma"


def test_underscore_root_tokens_are_mapped(write_templates):
    resolver = make_resolver(write_templates, text='t: {pattern: "{project_root}/{shot}"}')
    assert resolver.resolve("t", {"project_root": "renders", "shot": "s"}) == "/mnt/renders/s"


def test_only_root_tokens_are_mapped(write_templates):
    resolver = make_resolver(write_templates, text='t: {pattern: "{root}/{shot}"}')
    assert resolver.resolve("t", {"root": "projects", "shot": "projects"}) == "/mnt/projects/projects"


def test_missing_mount_for_this_platform(write_templates):
    resolver = make_resolver(write_templates, platform="darwin")
    with pytest.raises(RootMapError):
        resolver.resolve("t", {**CTX, "root": "renders"})


def test_hooks_see_the_name_before_and_the_path_after(write_templates):
    resolver = make_resolver(write_templates)
    seen = {}
    resolver.hooks.register("before", "resolve", lambda ctx: seen.setdefault("before", ctx["root"]))
    resolver.hooks.register("after", "resolve", lambda path, ctx: seen.setdefault("after", ctx["root"]))
    resolver.resolve("t", {**CTX, "root": "projects"})
    assert seen == {"before": "projects", "after": "/mnt/projects"}


def test_mapped_roots_still_pass_safety_checks(write_templates):
    resolver = make_resolver(write_templates, roots={"bad": {"linux": "/mnt/../etc"}})
    with pytest.raises(UnsafeContextValueError):
        resolver.resolve("t", {**CTX, "root": "bad"})


def test_find_versions_and_resolve_from_dict_map_roots(write_templates, tmp_path):
    resolver = make_resolver(write_templates, roots={"disk": {"linux": str(tmp_path).replace("\\", "/")}},
                             text='t: {pattern: "{root}/v{version:03}"}')
    (tmp_path / "v002").mkdir()
    assert [v for v, _ in resolver.find_versions("t", {"root": "disk"})] == [2]
    assert resolver.resolve_from_dict("{root}/x", {"root": "disk"}) == str(tmp_path).replace("\\", "/") + "/x"


def test_parse_reports_roots_by_name_on_any_platform(write_templates):
    linux = make_resolver(write_templates, "linux")
    for path in ("/mnt/projects/dragonfire/SH010/work.ma", "Z:/projects/dragonfire/SH010/work.ma",
                 "Z:\\projects\\dragonfire\\SH010\\work.ma", "/Volumes/projects/dragonfire/SH010/work.ma"):
        assert linux.parse("t", path) == {"root": "projects", "project": "dragonfire", "shot": "SH010"}


def test_parse_leaves_unknown_roots_alone(write_templates):
    resolver = make_resolver(write_templates)
    assert resolver.parse("t", "/other/place/dragonfire/SH010/work.ma")["root"] == "/other/place"


def test_roundtrip_across_platforms(write_templates):
    windows = make_resolver(write_templates, "windows")
    linux = make_resolver(write_templates, "linux")
    windows_path = windows.resolve("t", {**CTX, "root": "projects"})
    context = linux.parse("t", windows_path)                  # parsed on a Linux node
    assert context["root"] == "projects"
    assert linux.resolve("t", context) == "/mnt/projects/dragonfire/SH010/work.ma"
    assert linux.translate(windows_path) == linux.resolve("t", context)


def test_find_template_reports_root_names(write_templates):
    resolver = make_resolver(write_templates)
    name, context = resolver.find_template("Z:/projects/dragonfire/SH010/work.ma")
    assert (name, context["root"]) == ("t", "projects")


def test_translate_needs_a_root_map(write_templates):
    loader = TemplateLoader([write_templates(TEMPLATES)], logger=logging.getLogger("conflux.tests.roots"))
    resolver = PathResolver(loader, logger=logging.getLogger("conflux.tests.roots"))
    with pytest.raises(RootMapError):
        resolver.translate("/x")
    assert resolver.parse("t", "/mnt/projects/p/s/work.ma")["root"] == "/mnt/projects"   # no map: raw path


def test_roots_must_be_a_root_map(write_templates):
    loader = TemplateLoader([write_templates(TEMPLATES)], logger=logging.getLogger("conflux.tests.roots"))
    with pytest.raises(TypeError):
        PathResolver(loader, roots={"projects": {}})


# --- CLI --------------------------------------------------------------------------------------------------

def test_cli_roots_option(monkeypatch, write_templates, tmp_path, caplog):
    import yaml
    roots_file = tmp_path / "roots.yaml"
    roots_file.write_text(yaml.safe_dump({"roots": {"projects": {p: "/studio/projects" for p in ("windows", "linux", "darwin")}}}))
    monkeypatch.setattr(sys, "argv", [
        "resolve_path.py", "--template", "t", "--templates", write_templates(TEMPLATES),
        "--roots", str(roots_file), "--data", json.dumps({**CTX, "root": "projects"}),
    ])
    with caplog.at_level(logging.INFO):
        resolve_path.main()
    assert "/studio/projects/dragonfire/SH010/work.ma" in caplog.text


def test_cli_bad_roots_file_exits(monkeypatch, write_templates, tmp_path):
    monkeypatch.setattr(sys, "argv", [
        "resolve_path.py", "--template", "t", "--templates", write_templates(TEMPLATES),
        "--roots", str(tmp_path / "nope.yaml"), "--data", "a=1",
    ])
    with pytest.raises(SystemExit) as info:
        resolve_path.main()
    assert info.value.code == 1
