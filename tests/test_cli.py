import json
import os

import pytest

from conflux_path_resolver import cli

TEMPLATE = 't: {pattern: "{root}/{shot}.ma"}'


def run(monkeypatch, *args):
    cli.main(list(args))


def test_parse_json_string():
    assert cli.parse_context_arg('{"a": 1}') == {"a": 1}


def test_parse_key_value_pairs():
    assert cli.parse_context_arg("a=1 b=two") == {"a": "1", "b": "two"}


def test_parse_json_file(tmp_path):
    f = tmp_path / "ctx.json"
    f.write_text(json.dumps({"a": 1}), encoding="utf-8")
    assert cli.parse_context_arg(str(f)) == {"a": 1}


def test_parse_invalid_pair():
    with pytest.raises(ValueError):
        cli.parse_context_arg("not-a-pair")


def test_validate_template_files(tmp_path):
    with pytest.raises(FileNotFoundError):
        cli.validate_template_files([str(tmp_path / "nope.yaml")])


def test_main_resolves(monkeypatch, write_templates, capsys):
    path = write_templates(TEMPLATE)
    run(monkeypatch, "--template", "t", "--templates", path, "--data", "root=/r shot=SH010")
    assert capsys.readouterr().out.strip() == "/r/SH010.ma"


def test_main_error_goes_to_stderr(write_templates):
    import subprocess
    import sys
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    out = subprocess.run(
        [sys.executable, "-m", "conflux_path_resolver", "--template", "t", "--templates", write_templates(TEMPLATE),
         "--strict", "--data", "root=/r"],
        cwd=root, capture_output=True, text=True)
    assert out.returncode == 1
    assert out.stdout == ""
    assert "resolve failed" in out.stderr


def test_version_flag(capsys):
    import conflux_path_resolver
    with pytest.raises(SystemExit) as info:
        cli.main(["--version"])
    assert info.value.code == 0
    assert conflux_path_resolver.__version__ in capsys.readouterr().out


def test_python_dash_m_entry_point():
    import subprocess
    import sys
    import conflux_path_resolver
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    out = subprocess.run([sys.executable, "-m", "conflux_path_resolver", "--version"],
                         cwd=root, capture_output=True, text=True)
    assert out.returncode == 0
    assert conflux_path_resolver.__version__ in out.stdout


def test_pyproject_declares_entry_point():
    import re
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    text = open(os.path.join(root, "pyproject.toml"), encoding="utf-8").read()
    assert 'conflux-resolve = "conflux_path_resolver.cli:main"' in text
    assert callable(cli.main)


@pytest.mark.parametrize("data", ["root=/r", "broken"])
def test_main_exits_nonzero_on_bad_input(monkeypatch, write_templates, data):
    path = write_templates(TEMPLATE)
    with pytest.raises(SystemExit) as info:
        run(monkeypatch, "--template", "t", "--templates", path, "--strict", "--data", data)
    assert info.value.code == 1


def test_main_exits_on_missing_template_file(monkeypatch, tmp_path):
    with pytest.raises(SystemExit) as info:
        run(monkeypatch, "--template", "t", "--templates", str(tmp_path / "x.yaml"), "--data", "a=1")
    assert info.value.code == 1


# --- subcommands ------------------------------------------------------------------------------------------

VERSIONED = 't: {pattern: "{root}/{shot}_v{version:03}.ma"}'


def test_explicit_resolve_subcommand(write_templates, capsys):
    cli.main(["resolve", "--template", "t", "--templates", write_templates(TEMPLATE), "--data", "root=/r shot=A"])
    assert capsys.readouterr().out.strip() == "/r/A.ma"


def test_parse_subcommand_prints_json(write_templates, capsys):
    cli.main(["parse", "--template", "t", "--templates", write_templates(TEMPLATE), "--path", "/r/SH010.ma"])
    assert json.loads(capsys.readouterr().out) == {"root": "/r", "shot": "SH010"}


def test_parse_subcommand_bad_path_exits(write_templates):
    with pytest.raises(SystemExit) as info:
        cli.main(["parse", "--template", "t", "--templates", write_templates(TEMPLATE), "--path", "/elsewhere/x.txt"])
    assert info.value.code == 1


def test_find_subcommand(write_templates, capsys):
    cli.main(["find", "--templates", write_templates(TEMPLATE), "--path", "/r/SH010.ma"])
    found = json.loads(capsys.readouterr().out)
    assert found["template"] == "t" and found["context"]["shot"] == "SH010"


def test_find_all_lists_matches(write_templates, capsys):
    cli.main(["find", "--all", "--templates", write_templates(TEMPLATE), "--path", "/r/SH010.ma"])
    assert [m["template"] for m in json.loads(capsys.readouterr().out)] == ["t"]


def test_find_no_match_exits(write_templates):
    with pytest.raises(SystemExit) as info:
        cli.main(["find", "--templates", write_templates(TEMPLATE), "--path", "/r/nothing.txt"])
    assert info.value.code == 1


def test_versions_subcommand(write_templates, tmp_path, capsys):
    for v in ("001", "003", "002"):
        (tmp_path / f"A_v{v}.ma").write_text("")
    args = ["--template", "t", "--templates", write_templates(VERSIONED), "--data", f"root={tmp_path.as_posix()} shot=A"]
    cli.main(["versions", *args])
    lines = capsys.readouterr().out.split()
    assert [os.path.basename(x) for x in lines] == ["A_v003.ma", "A_v002.ma", "A_v001.ma"]

    cli.main(["versions", "--latest", *args])
    assert capsys.readouterr().out.strip().endswith("A_v003.ma")


def test_versions_latest_with_none_exits(write_templates, tmp_path):
    with pytest.raises(SystemExit) as info:
        cli.main(["versions", "--latest", "--template", "t", "--templates", write_templates(VERSIONED),
                  "--data", f"root={tmp_path.as_posix()} shot=A"])
    assert info.value.code == 1


def test_translate_subcommand(tmp_path, capsys):
    import yaml
    roots_file = tmp_path / "roots.yaml"
    roots_file.write_text(yaml.safe_dump({"roots": {"p": {"windows": "Z:/p", "linux": "/mnt/p"}}}))
    cli.main(["translate", "--roots", str(roots_file), "--to", "linux",
             "--path", "Z:" + chr(92) + "p" + chr(92) + "a" + chr(92) + "b.ma"])
    assert capsys.readouterr().out.strip() == "/mnt/p/a/b.ma"


def test_translate_without_roots_exits():
    with pytest.raises(SystemExit) as info:
        cli.main(["translate", "--path", "/a/b"])
    assert info.value.code == 1


def test_no_arguments_prints_help_and_exits(capsys):
    with pytest.raises(SystemExit) as info:
        cli.main([])
    assert info.value.code == 1
    assert "resolve" in capsys.readouterr().out
