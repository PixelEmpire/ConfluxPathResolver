import pytest

from conflux_path_resolver.exceptions import ContextValidationError, InvalidTemplateError, ResolveError, UnsafeContextValueError
from conflux_path_resolver.resolver_utils import check_context_values, extract_tokens, is_path_token
from conflux_path_resolver.template import Template

PATTERN = 't: {pattern: "{root}/{shot}/{task}.ma"}'


@pytest.fixture
def resolver(make_resolver):
    return make_resolver(PATTERN)


@pytest.mark.parametrize("bad", [
    "../x", "..", "a/../b", "..\\x", "a/b", "a\\b", "/etc", "C:\\x", "SH\x0010",
])
def test_unsafe_shot_rejected(resolver, bad):
    with pytest.raises(UnsafeContextValueError):
        resolver.resolve("t", {"root": "/r", "shot": bad, "task": "comp"})


@pytest.mark.parametrize("good", ["SH010", "sh_010", "SH.010", "..shot", "a..b", "v1.2.3", 10, "####"])
def test_safe_values_accepted(resolver, good):
    assert resolver.resolve("t", {"root": "/r", "shot": good, "task": "comp"}).startswith("/r/")


def test_root_may_contain_separators_but_not_dotdot(resolver):
    assert resolver.resolve("t", {"root": "Z:\\projects/x", "shot": "s", "task": "t"}).startswith("Z:\\projects/x/")
    with pytest.raises(UnsafeContextValueError):
        resolver.resolve("t", {"root": "/mnt/../etc", "shot": "s", "task": "t"})


def test_error_lists_every_offender(resolver):
    with pytest.raises(UnsafeContextValueError) as info:
        resolver.resolve("t", {"root": "/r", "shot": "../a", "task": "b/c"})
    assert "'shot'" in str(info.value) and "'task'" in str(info.value)


def test_is_a_context_validation_error(resolver):
    with pytest.raises(ContextValidationError):
        resolver.resolve("t", {"root": "/r", "shot": "..", "task": "t"})


def test_checked_even_when_not_strict(make_resolver):
    resolver = make_resolver(PATTERN, strict=False)
    with pytest.raises(UnsafeContextValueError):
        resolver.resolve("t", {"root": "/r", "shot": "../a", "task": "t"})


def test_unsafe_default_is_rejected(make_resolver):
    resolver = make_resolver('t: {pattern: "{root}/{shot}", defaults: {shot: "../x"}}')
    with pytest.raises(UnsafeContextValueError):
        resolver.resolve("t", {"root": "/r"})


def test_before_hook_cannot_introduce_unsafe_value(resolver):
    resolver.hooks.register("before", "resolve", lambda ctx: ctx.update(shot="../x"))
    with pytest.raises(UnsafeContextValueError):
        resolver.resolve("t", {"root": "/r", "shot": "ok", "task": "t"})


def test_unsafe_value_never_creates_folders(resolver, tmp_path):
    with pytest.raises(UnsafeContextValueError):
        resolver.resolve("t", {"root": str(tmp_path / "proj"), "shot": "../../evil", "task": "t"}, create=True)
    assert not (tmp_path / "proj").exists()
    assert not (tmp_path.parent / "evil").exists()


def test_value_with_format_spec_is_checked(make_resolver):
    resolver = make_resolver('t: {pattern: "{root}/{name:>5}"}')
    with pytest.raises(UnsafeContextValueError):
        resolver.resolve("t", {"root": "/r", "name": "../"})


def test_path_tokens_per_template_and_inherited(make_resolver):
    resolver = make_resolver("""
        base:
          pattern: "{root}/{sub}/{shot}"
          path_tokens: [sub]
        child:
          parent: base
          pattern: "{root}/{sub}/{shot}/c"
    """)
    assert resolver.resolve("base", {"root": "/r", "sub": "a/b", "shot": "s"}) == "/r/a/b/s"
    assert resolver.resolve("child", {"root": "/r", "sub": "a/b", "shot": "s"}) == "/r/a/b/s/c"
    with pytest.raises(UnsafeContextValueError):
        resolver.resolve("child", {"root": "/r", "sub": "a/b", "shot": "s/t"})


def test_underscore_root_tokens_are_paths(make_resolver):
    resolver = make_resolver('t: {pattern: "{project_root}/{shot}"}')
    assert resolver.resolve("t", {"project_root": "/mnt/projects/x", "shot": "s"}) == "/mnt/projects/x/s"


def test_resolve_from_dict_checked(make_resolver):
    resolver = make_resolver("t: {pattern: x}")
    with pytest.raises(UnsafeContextValueError):
        resolver.resolve_from_dict("{root}/{shot}", {"root": "/r", "shot": "../x"})


def test_find_versions_checked(make_resolver, tmp_path):
    resolver = make_resolver('t: {pattern: "{root}/{shot}/v{version:03}"}')
    with pytest.raises(UnsafeContextValueError):
        resolver.find_versions("t", {"root": str(tmp_path), "shot": "../x"})


def test_is_path_token():
    assert is_path_token("root") and is_path_token("project_root") and is_path_token("x", ["x"])
    assert not is_path_token("shot") and not is_path_token("rooted") and not is_path_token("root_dir")


def test_check_context_values_ignores_missing_tokens():
    check_context_values(["a", "b"], {"a": "ok"})


# --- tokens with format specs are now seen by strict validation -------------------------------------------

def test_extract_tokens_with_specs_and_nesting():
    assert extract_tokens("{a}/{b:03}/{c!r}/{d:>{w}}/{a}") == ["a", "b", "c", "d", "w"]
    assert extract_tokens("no tokens {{literal}}") == []


def test_strict_mode_now_catches_missing_token_with_spec(make_resolver):
    resolver = make_resolver('t: {pattern: "{root}/v{version:03}"}')
    with pytest.raises(ContextValidationError) as info:
        resolver.resolve("t", {"root": "/r"})
    assert "version" in str(info.value)
    assert resolver.resolve("t", {"root": "/r", "version": 4}) == "/r/v004"


def test_malformed_pattern_is_an_invalid_template(write_templates):
    from conflux_path_resolver.template_loader import TemplateLoader
    with pytest.raises(InvalidTemplateError):
        TemplateLoader([write_templates('t: {pattern: "{root"}')])
    with pytest.raises(InvalidTemplateError):
        Template("t", "a}b")
