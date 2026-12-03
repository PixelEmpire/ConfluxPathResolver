import pytest

from conflux_path_resolver.exceptions import HookExecutionError
from conflux_path_resolver.hooks import HookManager


def test_before_hook_can_modify_context(make_resolver):
    resolver = make_resolver('t: {pattern: "{root}/{name}"}')
    resolver.hooks.register("before", "resolve", lambda ctx: ctx.update(name="changed"))
    assert resolver.resolve("t", {"root": "r", "name": "orig"}) == "r/changed"


def test_after_hook_receives_path_and_context(make_resolver):
    resolver = make_resolver('t: {pattern: "{root}/f"}')
    seen = []
    resolver.hooks.register("after", "resolve", lambda path, ctx: seen.append((path, ctx["root"])))
    resolver.resolve("t", {"root": "r"})
    assert seen == [("r/f", "r")]


def test_failing_hook_blocks_resolution_and_keeps_cause(make_resolver):
    resolver = make_resolver('t: {pattern: "{root}/f"}')

    def boom(ctx):
        raise RuntimeError("nope")

    resolver.hooks.register("before", "resolve", boom)
    with pytest.raises(HookExecutionError) as info:
        resolver.resolve("t", {"root": "r"})
    assert isinstance(info.value.__cause__, RuntimeError)


def test_register_invalid_phase():
    with pytest.raises(ValueError):
        HookManager().register("during", "x", print)
    with pytest.raises(ValueError):
        HookManager().unregister("during", "x", print)


def test_unregister_and_clear():
    hm = HookManager()
    hm.register("before", "x", print)
    hm.unregister("before", "x", print)
    hm.unregister("before", "x", print)  # already gone: must not raise
    hm.unregister("after", "unknown", print)
    assert hm.list_hooks()["before"]["x"] == []
    hm.register("after", "x", print)
    hm.clear_hooks()
    assert hm.list_hooks() == {"before": {}, "after": {}}


def test_load_from_dict_imports_function():
    hm = HookManager()
    hm.load_from_dict({"hooks": {"before": {"resolve": ["conflux_path_resolver.hooks.example_hook"]}}})
    assert len(hm.list_hooks()["before"]["resolve"]) == 1
