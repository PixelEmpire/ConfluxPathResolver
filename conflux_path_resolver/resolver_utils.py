# resolver_utils.py

import os
import glob
import re
import string
from typing import Any, Dict, Iterable, List, Tuple

from .exceptions import UnsafeContextValueError, UnsetEnvironmentVariableError


def expand_env_vars(path: str) -> str:
    """
        Expand $VAR or ${VAR} from environment variables in the path.
        Example: $HOME or ${HOME} will be replaced with the value of the HOME environment variable.

        :param path: The path to expand.
    """
    return os.path.expandvars(path)


def expand_wildcards(path: str) -> List[str]:
    """
        Expand wildcard patterns using glob and return all matches, sorted for determinism.
        If no match is found, return an empty list.

        :param path: The path to expand.
        :return: Sorted list of matching paths (empty if none).
    """
    return sorted(glob.glob(path))


def pad_frame(frame: int, padding: int) -> str:
    """
        Return the frame number zero-padded to the given width.
        Example: pad_frame(5, 4) returns '0005'.

        :param frame: The frame number to pad.
        :param padding: The total width of the padded string.
    """
    return str(frame).zfill(padding)


def contains_wildcard(path: str) -> bool:
    """
        Check if the path contains glob wildcards: '*', '?' or a '[...]' character class.
        A lone '[' or ']' is an ordinary character.

        :param path: The path to check.
        :return: True if the path contains wildcards, False otherwise.
    """
    return "*" in path or "?" in path or re.search(r"\[[^\]/\\]+\]", path) is not None


_ENV_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
# $NAME everywhere, %NAME% on Windows only (like os.path.expandvars). Unlike expandvars, '$' followed by
# something that is not a name stays literal.
_ENV_TEXT = re.compile(
    r"\$([A-Za-z_][A-Za-z0-9_]*)" + (r"|%([A-Za-z_][A-Za-z0-9_()]*)%" if os.name == "nt" else "")
)


def _pattern_parts(pattern: str) -> list:
    """
        Split a pattern into ('text', str), ('env', name) and ('token', name, format_spec, conversion) parts.
        A '{NAME}' written directly after a '$' and without a format spec is an environment variable
        ('${STUDIO_ROOT}'), not a token. Every other '{...}' is a token.

        :raises ValueError: If the pattern is not a valid format string (e.g. an unmatched brace).
    """
    parts = []
    for literal, field_name, format_spec, conversion in string.Formatter().parse(pattern):
        is_env = (
            field_name is not None and literal.endswith("$") and not format_spec and not conversion
            and _ENV_NAME.fullmatch(field_name) is not None
        )
        parts.append(("text", literal[:-1] if is_env else literal))
        if field_name is None:
            continue
        parts.append(("env", field_name) if is_env else ("token", field_name, format_spec, conversion))
    return parts


def _expand_pattern(pattern: str) -> Tuple[str, List[str]]:
    """
        Expand the environment variables in the fixed parts of a pattern.

        :return: (the pattern as a format string, the names of variables that are not set, in order).
    """
    missing: List[str] = []

    def lookup(name: str, original: str) -> str:
        value = os.environ.get(name)
        if value is None:
            if name not in missing:
                missing.append(name)
            return original
        return value

    def escape(text: str) -> str:
        return text.replace("{", "{{").replace("}", "}}")

    out = []
    for part in _pattern_parts(pattern):
        if part[0] == "text":
            expanded = _ENV_TEXT.sub(lambda m: lookup(m.group(1) or m.group(2), m.group(0)), part[1])
            out.append(escape(expanded))
        elif part[0] == "env":
            out.append(escape(lookup(part[1], "${" + part[1] + "}")))
        else:
            _, name, spec, conversion = part
            out.append("{" + name + (f"!{conversion}" if conversion else "") + (f":{spec}" if spec else "") + "}")
    return "".join(out), missing


def find_unset_env_vars(pattern: str) -> List[str]:
    """
        The environment variables a pattern uses that are not set.

        :param pattern: The pattern to check.
        :return: The variable names, in order of appearance (empty if all are set).
    """
    return _expand_pattern(pattern)[1]


def expand_pattern_env(pattern: str) -> str:
    """
        Expand environment variables in the fixed parts of a pattern: '$VAR', '${VAR}', and '%VAR%' on Windows.
        Tokens are left alone, so context values are never expanded, and braces that an expanded value
        contains are escaped so the result is still a valid format string.

        :param pattern: The pattern, e.g. '$STUDIO_ROOT/{project}/{shot}'.
        :return: The pattern with environment variables filled in.
        :raises UnsetEnvironmentVariableError: If a variable the pattern uses is not set.
    """
    expanded, missing = _expand_pattern(pattern)
    if missing:
        raise UnsetEnvironmentVariableError(missing, pattern)
    return expanded


def pattern_has_wildcard(pattern: str) -> bool:
    """
        Whether the fixed parts of a pattern contain glob wildcards. Only these count: wildcard characters
        that come from context values are ordinary characters.

        :param pattern: The pattern to check.
    """
    return any(contains_wildcard(literal) for literal, _, _, _ in string.Formatter().parse(pattern))


def render_pattern(pattern: str, context: Dict[str, Any]) -> Tuple[str, bool]:
    """
        Fill in a pattern. Environment variables and wildcards are read from the fixed parts of the pattern only.
        When the pattern has wildcards, string values are glob-escaped, so a value like 'a[1]' or '*' matches
        itself and never widens the match.

        :param pattern: The pattern to fill in.
        :param context: The values for its tokens.
        :return: (the filled-in path, whether it is a glob that still has to be expanded).
        :raises KeyError: If a token is missing from the context.
    """
    pattern = expand_pattern_env(pattern)
    is_glob = pattern_has_wildcard(pattern)
    values = {k: glob.escape(v) if isinstance(v, str) else v for k, v in context.items()} if is_glob else context
    return pattern.format(**values), is_glob


def glob_to_regex(literal: str) -> str:
    """
        Convert the glob syntax in a fixed piece of a pattern to a regular expression that matches
        within a single folder: '*' -> any run of characters, '?' -> one character, '[abc]' / '[!abc]' -> a class.
        Everything else matches itself.

        :param literal: The fixed text.
    """
    out = []
    for index, piece in enumerate(re.split(r"(\[[^\]/\\]+\])", literal)):
        if index % 2:  # a [...] class
            body = piece[1:-1]
            body = ("^" + body[1:] if body.startswith("!") else body).replace("\\", "\\\\").replace("[", "\\[")
            out.append(f"[{body}]")
        else:
            out.extend("[^/]*" if c == "*" else "[^/]" if c == "?" else re.escape(c) for c in piece)
    return "".join(out)


def extract_tokens(template_str: str) -> list:
    """
        Extract all token names from a string like 'foo/{bar}/baz'.
        Tokens with a format spec or conversion ('{version:03}', '{name!r}') are included by name,
        and so are tokens nested inside a spec ('{x:{width}}').
        A '{NAME}' directly after a '$' ('${STUDIO_ROOT}') is an environment variable, not a token.
        Returns the unique token names in order of appearance, e.g., ['bar'].

        :param template_str: The string containing tokens.
        :return: A list of token names.
        :raises ValueError: If the string is not a valid format string (e.g. an unmatched brace).
    """
    tokens: List[str] = []
    for part in _pattern_parts(template_str):
        if part[0] != "token":
            continue
        _, name, format_spec, _ = part
        if name == "":  # positional "{}" has no name to report
            continue
        if name not in tokens:
            tokens.append(name)
        if format_spec and "{" in format_spec:
            tokens.extend(t for t in extract_tokens(format_spec) if t not in tokens)
    return tokens


def is_path_token(name: str, extra: Iterable[str] = ()) -> bool:
    """
        Whether a token is meant to hold a whole path (and so may contain separators).
        True for 'root', anything ending in '_root', and the names listed in `extra`.

        :param name: The token name.
        :param extra: Additional token names to treat as paths (a template's `path_tokens`).
    """
    return name == "root" or name.endswith("_root") or name in extra


def check_context_values(tokens: Iterable[str], context: Dict[str, Any], path_tokens: Iterable[str] = ()) -> None:
    """
        Reject context values that could escape their place in the path.
        Only the given tokens are checked. For every value:
          - null bytes are rejected;
          - a '..' segment is rejected;
          - unless the token is a path token (see is_path_token), '/' and '\\' are rejected too,
            so a shot or asset name can never add or remove folder levels.

        :param tokens: The token names used by the pattern.
        :param context: The context to check.
        :param path_tokens: Extra token names allowed to contain separators.
        :raises UnsafeContextValueError: Listing every offending token.
    """
    problems = []
    for token in tokens:
        if token not in context:
            continue
        value = str(context[token])
        if "\x00" in value:
            problems.append(f"'{token}' contains a null byte")
        elif ".." in re.split(r"[\\/]", value):
            problems.append(f"'{token}' contains a '..' segment: {value!r}")
        elif not is_path_token(token, path_tokens) and ("/" in value or "\\" in value):
            problems.append(f"'{token}' contains a path separator: {value!r}")
    if problems:
        raise UnsafeContextValueError("Unsafe context value(s): " + "; ".join(problems))
