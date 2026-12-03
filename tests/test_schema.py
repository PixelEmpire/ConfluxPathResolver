import pytest

from conflux_path_resolver.exceptions import ContextValidationError, InvalidTemplateError, ParseError, SchemaValidationError
from conflux_path_resolver.schema import TokenSchema
from conflux_path_resolver.template import Template
from conflux_path_resolver.template_loader import TemplateLoader

# Single-quoted YAML keeps backslashes in regexes literal.
SHOT = r"""
shot_work:
  pattern: "{root}/{sequence}/{shot}/{task}/v{version:03}/{shot}_{task}.{ext}"
  schema:
    sequence: {regex: 'SQ\d{3}'}
    shot:     {regex: 'SH\d{3}'}
    task:     {enum: [comp, anim, light]}
    version:  {type: int, min: 1, max: 999}
    ext:      {enum: [nk, ma]}
"""

GOOD = {"root": "/p", "sequence": "SQ001", "shot": "SH010", "task": "comp", "version": 4, "ext": "nk"}


@pytest.fixture
def resolver(make_resolver):
    return make_resolver(SHOT)


# --- validation while resolving ---------------------------------------------------------------------------

def test_valid_context_resolves(resolver):
    assert resolver.resolve("shot_work", GOOD) == "/p/SQ001/SH010/comp/v004/SH010_comp.nk"


@pytest.mark.parametrize("field,bad", [
    ("shot", "SH10"), ("shot", "sh010"), ("sequence", "SQ0001"),
    ("task", "paint"), ("ext", "mb"),
    ("version", 0), ("version", 1000), ("version", "abc"), ("version", 4.5), ("version", True),
])
def test_invalid_value_rejected(resolver, field, bad):
    with pytest.raises(SchemaValidationError):
        resolver.resolve("shot_work", {**GOOD, field: bad})


def test_all_problems_reported_together(resolver):
    with pytest.raises(SchemaValidationError) as info:
        resolver.resolve("shot_work", {**GOOD, "shot": "SH10", "task": "paint", "version": 0})
    message = str(info.value)
    assert "'shot'" in message and "'task'" in message and "'version'" in message


def test_is_a_context_validation_error(resolver):
    with pytest.raises(ContextValidationError):
        resolver.resolve("shot_work", {**GOOD, "task": "paint"})


def test_checked_even_when_not_strict(make_resolver):
    with pytest.raises(SchemaValidationError):
        make_resolver(SHOT, strict=False).resolve("shot_work", {**GOOD, "task": "paint"})


def test_int_type_accepts_digit_strings_and_pads(resolver):
    assert resolver.resolve("shot_work", {**GOOD, "version": "4"}).endswith("v004/SH010_comp.nk")
    assert resolver.resolve("shot_work", {**GOOD, "version": "004"}).endswith("v004/SH010_comp.nk")


def test_defaults_are_validated_too(make_resolver):
    resolver = make_resolver("""
        t:
          pattern: "{root}/{task}"
          defaults: {task: paint}
          schema: {task: {enum: [comp, anim]}}
    """)
    with pytest.raises(SchemaValidationError):
        resolver.resolve("t", {"root": "/r"})
    assert resolver.resolve("t", {"root": "/r", "task": "comp"}) == "/r/comp"


def test_hooks_cannot_bypass_schema(resolver):
    resolver.hooks.register("before", "resolve", lambda ctx: ctx.update(task="paint"))
    with pytest.raises(SchemaValidationError):
        resolver.resolve("shot_work", GOOD)


def test_after_hooks_see_converted_values(resolver):
    seen = []
    resolver.hooks.register("after", "resolve", lambda path, ctx: seen.append(ctx["version"]))
    resolver.resolve("shot_work", {**GOOD, "version": "4"})
    assert seen == [4]


def test_tokens_without_rules_and_absent_tokens_are_left_alone(make_resolver):
    resolver = make_resolver("""
        t:
          pattern: "{root}/{a}/{b}"
          schema: {a: {enum: [x]}, not_in_pattern: {enum: [y]}}
    """)
    assert resolver.resolve("t", {"root": "/r", "a": "x", "b": "anything"}) == "/r/x/anything"


def test_find_versions_applies_schema(make_resolver, tmp_path):
    resolver = make_resolver("""
        t:
          pattern: "{root}/{task}/v{version:03}"
          schema: {task: {enum: [comp]}}
    """)
    with pytest.raises(SchemaValidationError):
        resolver.find_versions("t", {"root": str(tmp_path), "task": "paint"})
    (tmp_path / "comp" / "v003").mkdir(parents=True)
    assert [v for v, _ in resolver.find_versions("t", {"root": str(tmp_path), "task": "comp"})] == [3]


# --- declaration errors -----------------------------------------------------------------------------------

@pytest.mark.parametrize("spec", [
    {"colour": "red"},                       # unknown key
    {"type": "float"},                       # unknown type
    {"enum": []},                            # empty
    {"enum": "comp"},                        # not a list
    {"regex": "("},                          # invalid regex
    {"min": 1},                              # bounds need type int
    {"type": "int", "min": "1"},             # bound must be an integer
    {"type": "int", "min": 5, "max": 1},     # min > max
    {"type": "int", "enum": [1, "x"]},       # non-integer enum for int
    "comp",                                  # not a mapping
])
def test_invalid_declarations_rejected(spec):
    with pytest.raises(InvalidTemplateError):
        TokenSchema("t", spec)


def test_invalid_schema_in_yaml_fails_at_load(write_templates):
    with pytest.raises(InvalidTemplateError):
        TemplateLoader([write_templates('t: {pattern: "{a}", schema: {a: {enum: []}}}')])


# --- inheritance ------------------------------------------------------------------------------------------

def test_schema_inherited_and_merged_per_token(write_templates):
    loader = TemplateLoader([write_templates("""
        base:
          pattern: "{root}/{task}/{ext}"
          schema:
            task: {enum: [comp, anim]}
            ext:  {enum: [nk]}
        child:
          parent: base
          pattern: "{root}/{task}/{ext}/c"
          schema:
            task: {enum: [light]}
    """)])
    child = loader.get("child")
    assert child.choices("task") == ["light"]    # child replaces the whole entry for that token
    assert child.choices("ext") == ["nk"]        # untouched token inherited
    assert loader.get("base").choices("task") == ["comp", "anim"]


def test_choices_and_describe():
    t = Template("t", "{task}", schema={"task": {"enum": ["a", "b"]}, "x": {"regex": "a+"}})
    assert t.choices("task") == ["a", "b"]
    assert t.choices("x") is None and t.choices("nope") is None
    assert t.describe()["schema"] == {"task": {"enum": ["a", "b"]}, "x": {"regex": "a+"}}


# --- parsing ----------------------------------------------------------------------------------------------

def test_parse_roundtrip(resolver):
    path = resolver.resolve("shot_work", GOOD)
    assert resolver.parse("shot_work", path) == GOOD


def test_parse_rejects_paths_that_break_the_schema(resolver):
    assert resolver.parse("shot_work", "/p/SQ001/SH010/comp/v004/SH010_comp.nk")["version"] == 4
    for bad in (
        "/p/SQ001/SH010/paint/v004/SH010_paint.nk",   # task not in enum
        "/p/SQ001/SH10/comp/v004/SH10_comp.nk",       # shot regex
        "/p/SQ001/SH010/comp/v000/SH010_comp.nk",     # version below min
    ):
        with pytest.raises(ParseError):
            resolver.parse("shot_work", bad)


def test_enum_resolves_ambiguous_splits():
    # Without a schema "{shot}_{task}" splits at the first "_" (shot="SH010", task="comp_v2").
    # With an enum on task the split is the only one that fits.
    plain = Template("t", "{root}/{shot}_{task}.ma")
    assert plain.match("/r/SH010_comp_v2.ma") == {"root": "/r", "shot": "SH010", "task": "comp_v2"}

    typed = Template("t", "{root}/{shot}_{task}.ma", schema={"task": {"enum": ["comp_v2", "comp"]}})
    assert typed.match("/r/SH010_comp_v2.ma") == {"root": "/r", "shot": "SH010", "task": "comp_v2"}

    both = Template("t", "{root}/{shot}_{task}.ma", schema={"shot": {"regex": r"SH\d+_?\w*"}, "task": {"enum": ["v2"]}})
    assert both.match("/r/SH010_comp_v2.ma") == {"root": "/r", "shot": "SH010_comp", "task": "v2"}


def test_int_schema_gives_int_without_a_format_spec_and_keeps_signs():
    t = Template("t", "{root}/v{version}", schema={"version": {"type": "int", "min": -5}})
    assert t.match("/r/v-3") == {"root": "/r", "version": -3}
    assert t.match("/r/v-9") is None


def test_explicit_str_type_keeps_padding():
    t = Template("t", "{root}/v{version:03}", schema={"version": {"type": "str", "regex": r"\d{3}"}})
    assert t.match("/r/v004") == {"root": "/r", "version": "004"}


def test_find_template_uses_schemas_to_tell_templates_apart(make_resolver):
    resolver = make_resolver(r"""
        shots:
          pattern: "{root}/{name}/work.ma"
          schema: {name: {regex: 'SH\d+'}}
        assets:
          pattern: "{root}/{name}/work.ma"
          schema: {name: {regex: '[a-z]+'}}
    """)
    assert resolver.find_template("/p/SH010/work.ma")[0] == "shots"
    assert resolver.find_template("/p/orc/work.ma")[0] == "assets"
    with pytest.raises(ParseError):
        resolver.find_template("/p/???/work.ma")
