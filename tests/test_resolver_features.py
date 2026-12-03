import os

import pytest

from conflux_path_resolver.context import Context
from conflux_path_resolver.exceptions import ContextValidationError, ResolveError
from conflux_path_resolver.resolver_utils import contains_wildcard, expand_wildcards, extract_tokens, pad_frame

PATTERN = 't: {pattern: "{root}/{shot}/v{version:03}/{shot}.ma"}'


def make_versions(tmp_path, *numbers):
    for n in numbers:
        folder = tmp_path / "SH010" / f"v{n:03}"
        folder.mkdir(parents=True)
        (folder / "SH010.ma").write_text("x")


def test_find_versions_newest_first(make_resolver, tmp_path):
    make_versions(tmp_path, 1, 3, 10)
    (tmp_path / "SH010" / "vfoo").mkdir()  # not a version: ignored
    resolver = make_resolver(PATTERN)
    found = resolver.find_versions("t", {"root": str(tmp_path), "shot": "SH010"})
    assert [v for v, _ in found] == [10, 3, 1]
    assert all(os.path.isfile(p) for _, p in found)


def test_find_versions_ignores_supplied_version(make_resolver, tmp_path):
    make_versions(tmp_path, 2)
    resolver = make_resolver(PATTERN)
    found = resolver.find_versions("t", {"root": str(tmp_path), "shot": "SH010", "version": 99})
    assert [v for v, _ in found] == [2]


def test_find_versions_none_on_disk(make_resolver, tmp_path):
    assert make_resolver(PATTERN).find_versions("t", {"root": str(tmp_path), "shot": "SH010"}) == []


def test_find_versions_pattern_without_token(make_resolver, tmp_path):
    resolver = make_resolver('t: {pattern: "{root}/file.txt"}')
    assert resolver.find_versions("t", {"root": str(tmp_path)}) == []
    (tmp_path / "file.txt").write_text("x")
    assert resolver.find_versions("t", {"root": str(tmp_path)}) == [(0, f"{tmp_path}/file.txt")]


def test_wildcard_resolves_first_sorted_match(make_resolver, tmp_path):
    for name in ("b.txt", "a.txt"):
        (tmp_path / name).write_text("x")
    resolver = make_resolver('t: {pattern: "{root}/*.txt"}')
    assert resolver.resolve("t", {"root": str(tmp_path)}).endswith("a.txt")


def test_wildcard_without_match_raises(make_resolver, tmp_path):
    with pytest.raises(ResolveError):
        make_resolver('t: {pattern: "{root}/*.nope"}').resolve("t", {"root": str(tmp_path)})


def test_env_vars_expand(make_resolver, monkeypatch):
    monkeypatch.setenv("CONFLUX_TEST_ROOT", "/studio")
    resolver = make_resolver('t: {pattern: "$CONFLUX_TEST_ROOT/{project}"}', strict=False)
    assert resolver.resolve("t", {"project": "p"}) == "/studio/p"


FILE = 't: {pattern: "{root}/a/b/file.txt"}'


def test_resolve_is_pure_by_default(make_resolver, tmp_path):
    make_resolver(FILE).resolve("t", {"root": str(tmp_path)})
    assert not (tmp_path / "a").exists()


def test_resolve_create_true(make_resolver, tmp_path):
    make_resolver(FILE).resolve("t", {"root": str(tmp_path)}, create=True)
    assert (tmp_path / "a" / "b").is_dir()
    assert not (tmp_path / "a" / "b" / "file.txt").exists()  # only the folder, never the file


def test_ensure_dirs(make_resolver, tmp_path):
    resolver = make_resolver(FILE)
    path = resolver.resolve("t", {"root": str(tmp_path)})
    assert resolver.ensure_dirs(path) == os.path.dirname(path)
    assert (tmp_path / "a" / "b").is_dir()
    assert resolver.ensure_dirs("file.txt") is None  # no folder part


def test_deprecated_auto_create_folders_still_works(make_resolver, tmp_path):
    with pytest.warns(DeprecationWarning):
        resolver = make_resolver(FILE, auto_create_folders=True)
    resolver.resolve("t", {"root": str(tmp_path)})
    assert (tmp_path / "a" / "b").is_dir()


def test_create_false_overrides_deprecated_flag(make_resolver, tmp_path):
    with pytest.warns(DeprecationWarning):
        resolver = make_resolver(FILE, auto_create_folders=True)
    resolver.resolve("t", {"root": str(tmp_path)}, create=False)
    assert not (tmp_path / "a").exists()


def test_rejecting_after_hook_prevents_folder_creation(make_resolver, tmp_path):
    from conflux_path_resolver.exceptions import HookExecutionError

    def reject(path, ctx):
        raise ValueError("no")

    resolver = make_resolver(FILE)
    resolver.hooks.register("after", "resolve", reject)
    with pytest.raises(HookExecutionError):
        resolver.resolve("t", {"root": str(tmp_path)}, create=True)
    assert not (tmp_path / "a").exists()


def test_non_strict_missing_key_raises_resolve_error(make_resolver):
    with pytest.raises(ResolveError):
        make_resolver('t: {pattern: "{root}/{x}"}', strict=False).resolve("t", {"root": "r"})


def test_resolve_from_dict(make_resolver):
    strict = make_resolver("t: {pattern: x}")
    assert strict.resolve_from_dict("{a}/{b}", {"a": 1, "b": 2}) == "1/2"
    with pytest.raises(ResolveError):
        strict.resolve_from_dict("{a}/{b}", {"a": 1})
    lax = make_resolver("t: {pattern: x}", strict=False)
    assert lax.resolve_from_dict("{a}/{b}", {"a": 1}) == "{a}/{b}"


def test_loader_type_checked(make_resolver):
    from conflux_path_resolver.resolver import PathResolver
    with pytest.raises(TypeError):
        PathResolver(loader="not a loader")


def test_utils(tmp_path):
    assert pad_frame(5, 4) == "0005"
    assert extract_tokens("a/{b}/{c_d}.{e}") == ["b", "c_d", "e"]
    assert contains_wildcard("a/*.exr") and not contains_wildcard("a/b.exr")
    (tmp_path / "x.txt").write_text("x")
    assert expand_wildcards(str(tmp_path / "*.txt")) == [str(tmp_path / "x.txt")]
    assert expand_wildcards(str(tmp_path / "*.nope")) == []


def test_context_dot_notation():
    ctx = Context({"shot": {"name": "SH010"}})
    assert ctx.get("shot.name") == "SH010"
    assert ctx.get("shot.missing", "d") == "d"
    ctx.set("asset.type", "char")
    ctx.update({"a.b": 1})
    assert ctx["asset.type"] == "char" and ctx["a.b"] == 1
    assert "asset.type" in ctx and "nope" not in ctx


# --- wildcards: only the pattern's own wildcards count -----------------------------------------------------

@pytest.mark.parametrize("path,expected", [
    ("a/*.txt", True), ("a/?.txt", True), ("a/v[0-9]/x", True), ("a/[!x]/y", True),
    ("a/b.txt", False), ("a/odd[name", False), ("a/name]", False), ("a/[]/b", False), ("a/[/b]", False),
])
def test_contains_wildcard(path, expected):
    assert contains_wildcard(path) is expected


def test_lone_bracket_in_a_value_is_not_a_wildcard(make_resolver):
    resolver = make_resolver('t: {pattern: "{root}/{shot}/file.ma"}')
    assert resolver.resolve("t", {"root": "/r", "shot": "odd[name"}) == "/r/odd[name/file.ma"


@pytest.mark.parametrize("value", ["*", "?", "a[1]", "v[0-9]", "what?", "*.ma"])
def test_wildcard_characters_in_values_are_literal(make_resolver, value):
    # Without a wildcard in the pattern nothing is globbed, so nothing needs to exist on disk
    resolver = make_resolver('t: {pattern: "{root}/{shot}/file.ma"}')
    assert resolver.resolve("t", {"root": "/r", "shot": value}) == f"/r/{value}/file.ma"


def test_value_wildcards_never_widen_a_pattern_wildcard(make_resolver, tmp_path):
    (tmp_path / "a[1]").mkdir()
    (tmp_path / "a[1]" / "x.txt").write_text("x")
    (tmp_path / "a1").mkdir()
    (tmp_path / "a1" / "y.txt").write_text("y")
    resolver = make_resolver('t: {pattern: "{root}/{folder}/*.txt"}')
    # "a[1]" must match the folder literally named a[1], not the glob class that would select a1
    assert resolver.resolve("t", {"root": str(tmp_path), "folder": "a[1]"}).endswith("x.txt")
    with pytest.raises(ResolveError):
        resolver.resolve("t", {"root": str(tmp_path), "folder": "*"})   # no folder literally called "*"


def test_root_with_brackets_still_globs(make_resolver, tmp_path):
    root = tmp_path / "proj [x86]"
    root.mkdir()
    (root / "a.txt").write_text("x")
    resolver = make_resolver('t: {pattern: "{root}/*.txt"}')
    assert resolver.resolve("t", {"root": str(root)}).endswith("a.txt")


def test_character_class_in_pattern_resolves_and_parses(make_resolver, tmp_path):
    (tmp_path / "v2").mkdir()
    (tmp_path / "v2" / "x.ma").write_text("x")
    (tmp_path / "vx").mkdir()
    resolver = make_resolver('t: {pattern: "{root}/v[0-9]/x.ma"}')
    assert resolver.resolve("t", {"root": str(tmp_path)}).endswith("x.ma")
    assert resolver.parse("t", f"{tmp_path}/v7/x.ma") == {"root": str(tmp_path).replace("\\", "/")}
    from conflux_path_resolver.exceptions import ParseError
    with pytest.raises(ParseError):
        resolver.parse("t", f"{tmp_path}/vx/x.ma")


def test_resolve_from_dict_value_wildcards_are_literal(make_resolver):
    resolver = make_resolver("t: {pattern: x}")
    assert resolver.resolve_from_dict("{root}/{shot}", {"root": "/r", "shot": "*"}) == "/r/*"


# --- environment variables: only the pattern's own count ---------------------------------------------------

def test_env_vars_in_values_are_not_expanded(make_resolver, monkeypatch):
    monkeypatch.setenv("CONFLUX_SECRET", "leaked")
    resolver = make_resolver('t: {pattern: "{root}/{shot}"}')
    assert resolver.resolve("t", {"root": "/r", "shot": "$CONFLUX_SECRET"}) == "/r/$CONFLUX_SECRET"


def test_env_value_containing_braces_does_not_break_formatting(make_resolver, monkeypatch):
    monkeypatch.setenv("CONFLUX_ODD", "a{b}c")
    resolver = make_resolver('t: {pattern: "$CONFLUX_ODD/{project}"}')
    assert resolver.resolve("t", {"project": "p"}) == "a{b}c/p"


def test_find_versions_expands_env_vars(make_resolver, tmp_path, monkeypatch):
    monkeypatch.setenv("CONFLUX_VROOT", str(tmp_path))
    (tmp_path / "v002").mkdir()
    resolver = make_resolver('t: {pattern: "$CONFLUX_VROOT/v{version:03}"}')
    assert [v for v, _ in resolver.find_versions("t", {})] == [2]


# --- documented environment-variable behaviour (README: "Environment variables") --------------------------

def test_env_var_in_pattern_is_read_on_every_call(make_resolver, monkeypatch):
    resolver = make_resolver('t: {pattern: "$CONFLUX_ENV/{project}"}')
    monkeypatch.setenv("CONFLUX_ENV", "/one")
    assert resolver.resolve("t", {"project": "p"}) == "/one/p"
    monkeypatch.setenv("CONFLUX_ENV", "/two")
    assert resolver.resolve("t", {"project": "p"}) == "/two/p"


def test_env_var_in_defaults_is_not_expanded(make_resolver, monkeypatch):
    monkeypatch.setenv("CONFLUX_ENV", "/studio")
    resolver = make_resolver('t: {pattern: "{root}/{project}", defaults: {root: "$CONFLUX_ENV"}}')
    assert resolver.resolve("t", {"project": "p"}) == "$CONFLUX_ENV/p"


def test_parse_expands_env_var_to_its_current_value(make_resolver, monkeypatch):
    from conflux_path_resolver.exceptions import ParseError
    monkeypatch.setenv("CONFLUX_ENV", "/studio")
    resolver = make_resolver('t: {pattern: "$CONFLUX_ENV/{project}/file"}')
    assert resolver.parse("t", "/studio/p/file") == {"project": "p"}
    with pytest.raises(ParseError):
        resolver.parse("t", "/other/p/file")


@pytest.mark.skipif(os.name != "nt", reason="%VAR% is expanded on Windows only")
def test_percent_syntax_on_windows(make_resolver, monkeypatch):
    monkeypatch.setenv("CONFLUX_ENV", "/studio")
    resolver = make_resolver('t: {pattern: "%CONFLUX_ENV%cache/{project}"}')
    assert resolver.resolve("t", {"project": "p"}) == "/studiocache/p"


# --- unset variables are errors, and ${VAR} is supported ---------------------------------------------------

def test_unset_env_var_is_an_error(make_resolver, monkeypatch):
    from conflux_path_resolver.exceptions import UnsetEnvironmentVariableError
    monkeypatch.delenv("CONFLUX_UNSET", raising=False)
    resolver = make_resolver('t: {pattern: "$CONFLUX_UNSET/{project}"}')
    with pytest.raises(UnsetEnvironmentVariableError) as info:
        resolver.resolve("t", {"project": "p"})
    assert info.value.names == ["CONFLUX_UNSET"]
    assert "CONFLUX_UNSET" in str(info.value)


def test_unset_env_var_error_is_a_resolve_error_and_lists_every_name(make_resolver, monkeypatch):
    from conflux_path_resolver.exceptions import UnsetEnvironmentVariableError
    monkeypatch.delenv("CONFLUX_A", raising=False)
    monkeypatch.delenv("CONFLUX_B", raising=False)
    resolver = make_resolver('t: {pattern: "$CONFLUX_A/${CONFLUX_B}/$CONFLUX_A/{project}"}')
    with pytest.raises(ResolveError) as info:
        resolver.resolve("t", {"project": "p"})
    assert isinstance(info.value, UnsetEnvironmentVariableError)
    assert info.value.names == ["CONFLUX_A", "CONFLUX_B"]     # in order, no duplicates


def test_braced_env_syntax(make_resolver, monkeypatch):
    monkeypatch.setenv("CONFLUX_ENV", "/studio")
    resolver = make_resolver('t: {pattern: "${CONFLUX_ENV}/{project}"}')
    assert resolver.resolve("t", {"project": "p"}) == "/studio/p"
    assert resolver.loader.get("t").tokens == ["project"]        # the variable is not a token


def test_braced_env_syntax_allows_text_right_after_the_name(make_resolver, monkeypatch):
    monkeypatch.setenv("CONFLUX_ENV", "/studio")
    resolver = make_resolver('t: {pattern: "${CONFLUX_ENV}_cache/{project}"}')
    assert resolver.resolve("t", {"project": "p"}) == "/studio_cache/p"


def test_dollar_before_a_token_with_a_format_spec_is_still_a_token(make_resolver):
    resolver = make_resolver('t: {pattern: "{root}/cost_${amount:03}"}')
    assert resolver.resolve("t", {"root": "/r", "amount": 7}) == "/r/cost_$007"


def test_a_dollar_not_followed_by_a_name_stays_literal(make_resolver):
    assert make_resolver('t: {pattern: "{root}/$5/{project}"}').resolve("t", {"root": "/r", "project": "p"}) == "/r/$5/p"


def test_tilde_is_not_expanded(make_resolver):
    assert make_resolver('t: {pattern: "~/{project}"}').resolve("t", {"project": "p"}) == "~/p"


def test_unset_env_var_in_find_versions_and_resolve_from_dict(make_resolver, monkeypatch):
    from conflux_path_resolver.exceptions import UnsetEnvironmentVariableError
    monkeypatch.delenv("CONFLUX_UNSET", raising=False)
    resolver = make_resolver('t: {pattern: "$CONFLUX_UNSET/v{version:03}"}')
    with pytest.raises(UnsetEnvironmentVariableError):
        resolver.find_versions("t", {})
    with pytest.raises(UnsetEnvironmentVariableError):
        resolver.resolve_from_dict("$CONFLUX_UNSET/{x}", {"x": "1"})


def test_non_strict_resolve_from_dict_returns_the_pattern_as_given(make_resolver):
    lax = make_resolver("t: {pattern: x}", strict=False)
    assert lax.resolve_from_dict("$HOME/{a}/{b}", {"a": 1}) == "$HOME/{a}/{b}"


def test_parse_with_an_unset_env_var_is_an_error_but_lookups_skip_the_template(make_resolver, monkeypatch):
    from conflux_path_resolver.exceptions import ParseError, UnsetEnvironmentVariableError
    monkeypatch.delenv("CONFLUX_UNSET", raising=False)
    monkeypatch.setenv("CONFLUX_ENV", "/studio")
    resolver = make_resolver("""
        needs_env: {pattern: "$CONFLUX_UNSET/{project}"}
        ok: {pattern: "$CONFLUX_ENV/{project}"}
    """)
    with pytest.raises(UnsetEnvironmentVariableError):
        resolver.parse("needs_env", "/anything/p")
    # a path lookup across all templates is not derailed by the template that cannot be expanded
    assert [name for name, _ in resolver.find_templates("/studio/p")] == ["ok"]
    with pytest.raises(ParseError):
        resolver.find_template("/nowhere/p")


@pytest.mark.skipif(os.name != "nt", reason="%VAR% is expanded on Windows only")
def test_unset_percent_variable_on_windows(make_resolver, monkeypatch):
    from conflux_path_resolver.exceptions import UnsetEnvironmentVariableError
    monkeypatch.delenv("CONFLUX_UNSET", raising=False)
    with pytest.raises(UnsetEnvironmentVariableError):
        make_resolver('t: {pattern: "%CONFLUX_UNSET%/{project}"}').resolve("t", {"project": "p"})
