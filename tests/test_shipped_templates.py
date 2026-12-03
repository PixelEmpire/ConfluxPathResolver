import logging
import os

import pytest

from conflux_path_resolver.exceptions import ParseError, SchemaValidationError
from conflux_path_resolver.resolver import PathResolver
from conflux_path_resolver.template_loader import TemplateLoader

TEMPLATES = os.path.join(os.path.dirname(__file__), "..", "templates")
QUIET = logging.getLogger("conflux.tests.shipped")


def make(*names):
    loader = TemplateLoader([os.path.join(TEMPLATES, n) for n in names], logger=QUIET)
    return PathResolver(loader, logger=QUIET)


@pytest.fixture(params=["split", "single"])
def resolver(request):
    """The split files together, and the standalone single-file set, must behave the same."""
    if request.param == "split":
        return make("base.yaml", "assets.yaml", "shots.yaml")
    return make("pipeline_template.yaml")


SHOT = {"project": "dragonfire", "sequence": "SQ001", "shot": "SH010", "task": "comp"}
ASSET = {"project": "dragonfire", "asset_type": "char", "asset_name": "orc", "task": "model"}


def test_defaults_still_apply(resolver):
    assert resolver.resolve("shot_workfile", SHOT) == (
        "/mnt/projects/dragonfire/sequences/SQ001/SH010/work/comp/SH010_comp_v001.nk")
    assert resolver.resolve("asset_workfile", ASSET).endswith("/orc_model_v001.ma")


@pytest.mark.parametrize("version", ["004", "012", "1000"])
def test_version_is_a_zero_padded_string(resolver, version):
    assert resolver.resolve("shot_workfile", {**SHOT, "version": version}).endswith(f"SH010_comp_v{version}.nk")


@pytest.mark.parametrize("version", [4, "4", "04", "v004", "0a1", "", 0])
def test_unpadded_or_malformed_versions_rejected(resolver, version):
    with pytest.raises(SchemaValidationError):
        resolver.resolve("shot_workfile", {**SHOT, "version": version})


def test_frame_accepts_numbers_and_placeholders(resolver):
    assert resolver.resolve("render_frames", {**SHOT, "frame": 1001}).endswith(".1001.exr")
    assert resolver.resolve("render_frames", SHOT).endswith(".####.exr")


@pytest.mark.parametrize("template,context", [
    ("shot_workfile", {**SHOT, "shot": "SH10"}),                  # too few digits
    ("shot_workfile", {**SHOT, "shot": "sh010"}),                 # wrong case
    ("shot_workfile", {**SHOT, "sequence": "SEQ1"}),
    ("shot_workfile", {**SHOT, "task": "model"}),                 # an asset task, not a shot task
    ("shot_workfile", {**SHOT, "ext": "exr"}),                    # not a workfile extension
    ("shot_workfile", {**SHOT, "project": "-bad"}),
    ("render_frames", {**SHOT, "frame": "abc"}),
    ("render_frames", {**SHOT, "ext": "nk"}),
    ("asset_workfile", {**ASSET, "asset_type": "creature"}),
    ("asset_workfile", {**ASSET, "task": "comp"}),
    ("asset_publish", {**ASSET, "ext": "ma"}),
    ("asset_workfile", {**ASSET, "asset_name": "1orc"}),
])
def test_bad_values_rejected(resolver, template, context):
    with pytest.raises(SchemaValidationError):
        resolver.resolve(template, context)


def test_inherited_rules_apply_to_child_templates(resolver):
    # shot/sequence rules are declared once on the bases but guard every shot template
    for name in ("shot_publish", "review_mov", "render_frames"):
        with pytest.raises(SchemaValidationError):
            resolver.resolve(name, {**SHOT, "shot": "bad"})


def test_choices_for_dropdowns(resolver):
    loader = resolver.loader
    assert "comp" in loader.get("shot_workfile").choices("task")
    assert "model" not in loader.get("shot_workfile").choices("task")
    assert loader.get("asset_workfile").choices("asset_type")[0] == "char"
    assert loader.get("shot_workfile").choices("shot") is None   # a regex, not an enum


def test_cache_and_review_templates(resolver):
    assert resolver.resolve("review_mov", SHOT).endswith("/review/SQ001/SH010/SH010_comp_v001.mov")


def test_parse_and_find_template_tell_shots_from_assets(resolver):
    shot_path = resolver.resolve("shot_workfile", {**SHOT, "version": "003"})
    asset_path = resolver.resolve("asset_publish", {**ASSET, "version": "007"})
    name, context = resolver.find_template(shot_path)
    assert (name, context["shot"], context["version"]) == ("shot_workfile", "SH010", "003")
    name, context = resolver.find_template(asset_path)
    assert (name, context["asset_name"], context["version"]) == ("asset_publish", "orc", "007")
    with pytest.raises(ParseError):
        resolver.parse("shot_workfile", asset_path)


def test_parse_rejects_paths_with_invalid_names(resolver):
    path = resolver.resolve("shot_workfile", SHOT)
    assert resolver.parse("shot_workfile", path)["task"] == "comp"
    with pytest.raises(ParseError):
        resolver.parse("shot_workfile", path.replace("SH010", "SH10"))


def test_pipeline_cache_template():
    resolver = make("pipeline_template.yaml")
    path = resolver.resolve("cache_publish", {**ASSET, "version": "002"})
    assert path == "/mnt/projects/dragonfire/cache/char/orc/model/v002/orc_model.abc"
    assert resolver.parse("cache_publish", path)["version"] == "002"


# --- the shipped roots file and the example script ---------------------------------------------------------

ROOTS_FILE = os.path.join(TEMPLATES, "roots.yaml")
SHOT_PATH = "dragonfire/sequences/SQ001/SH010/work/comp/SH010_comp_v001.nk"


def with_roots(platform):
    from conflux_path_resolver.roots import RootMap
    loader = TemplateLoader([os.path.join(TEMPLATES, n) for n in ("base.yaml", "assets.yaml", "shots.yaml")], logger=QUIET)
    return PathResolver(loader, roots=RootMap.from_file(ROOTS_FILE, platform=platform), logger=QUIET)


@pytest.mark.parametrize("platform,root", [
    ("windows", "Z:/projects"), ("linux", "/mnt/projects"), ("darwin", "/Volumes/projects"),
])
def test_shipped_roots_resolve_per_platform(platform, root):
    assert with_roots(platform).resolve("shot_workfile", {**SHOT, "root": "projects"}) == f"{root}/{SHOT_PATH}"


def test_shipped_roots_parse_and_translate_across_platforms():
    windows_path = with_roots("windows").resolve("shot_workfile", {**SHOT, "root": "projects"})
    linux = with_roots("linux")
    assert linux.parse("shot_workfile", windows_path)["root"] == "projects"
    assert linux.translate(windows_path) == f"/mnt/projects/{SHOT_PATH}"
    assert linux.find_template(windows_path)[0] == "shot_workfile"


def test_shipped_renders_root_is_not_mounted_on_macos():
    from conflux_path_resolver.exceptions import RootMapError
    assert with_roots("linux").roots.local("renders") == "/mnt/renders"
    assert with_roots("windows").roots.local("renders") == "//nas/renders"
    with pytest.raises(RootMapError):
        with_roots("darwin").roots.local("renders")


def test_shipped_templates_still_work_without_roots(resolver):
    # the default root is a literal path, so no RootMap is needed
    assert resolver.resolve("shot_workfile", SHOT).startswith("/mnt/projects/dragonfire/")


def test_example_script_runs(capsys):
    import importlib.util
    spec = importlib.util.spec_from_file_location("run_resolver_example", os.path.join(TEMPLATES, "..", "examples", "run_resolver.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.main()
    out = capsys.readouterr().out
    assert "Shot workfile : Z:/projects/dragonfire/sequences/SQ001/SH010/work/comp/SH010_comp_v001.nk" in out
    assert "linux   : /mnt/projects/dragonfire/" in out
    assert "Parsed on Linux : {'root': 'projects'" in out
    assert "Translated      : /mnt/projects/dragonfire/" in out
