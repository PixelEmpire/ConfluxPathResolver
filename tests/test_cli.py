import json
import logging
import sys

import pytest

import resolve_path

TEMPLATE = 't: {pattern: "{root}/{shot}.ma"}'


def run(monkeypatch, *args):
    monkeypatch.setattr(sys, "argv", ["resolve_path.py", *args])
    resolve_path.main()


def test_parse_json_string():
    assert resolve_path.parse_context_arg('{"a": 1}') == {"a": 1}


def test_parse_key_value_pairs():
    assert resolve_path.parse_context_arg("a=1 b=two") == {"a": "1", "b": "two"}


def test_parse_json_file(tmp_path):
    f = tmp_path / "ctx.json"
    f.write_text(json.dumps({"a": 1}), encoding="utf-8")
    assert resolve_path.parse_context_arg(str(f)) == {"a": 1}


def test_parse_invalid_pair():
    with pytest.raises(ValueError):
        resolve_path.parse_context_arg("not-a-pair")


def test_validate_template_files(tmp_path):
    with pytest.raises(FileNotFoundError):
        resolve_path.validate_template_files([str(tmp_path / "nope.yaml")])


def test_main_resolves(monkeypatch, write_templates, caplog):
    path = write_templates(TEMPLATE)
    with caplog.at_level(logging.INFO):
        run(monkeypatch, "--template", "t", "--templates", path, "--data", "root=/r shot=SH010")
    assert "Resolved Path: /r/SH010.ma" in caplog.text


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
