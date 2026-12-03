# schema.py

import re
from typing import Any, Dict, List, Optional, Tuple

from .exceptions import InvalidTemplateError

_KEYS = {"type", "enum", "regex", "min", "max"}
_TYPES = {"str", "int"}


def _to_int(value: Any) -> Optional[int]:
    """
        Convert an int, or a string of digits with an optional sign ('004', '-3'), to an int.
        Anything else (bool, float, other strings) returns None.
    """
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and re.fullmatch(r"[+-]?\d+", value):
        return int(value)
    return None


class TokenSchema:
    """
        Rules for the values one token may take. Declared per token under a template's `schema:` key:

            schema:
              shot:    {regex: "SH\\d{3}"}
              task:    {enum: [comp, anim, light]}
              version: {type: int, min: 1}

        Supported keys:
            type  - "int" or "str". "int" accepts an int or a string of digits and converts it to an int.
            enum  - the only values allowed.
            regex - the value must match this expression in full (no anchors needed).
            min / max - bounds, for type "int" only.
    """

    def __init__(self, token: str, spec: Dict[str, Any]):
        if not isinstance(spec, dict):
            raise InvalidTemplateError(f"Schema for token '{token}' must be a mapping, got {spec!r}")
        unknown = set(spec) - _KEYS
        if unknown:
            raise InvalidTemplateError(
                f"Schema for token '{token}' has unknown keys {sorted(unknown)} (allowed: {sorted(_KEYS)})"
            )

        self.token = token
        self.type: Optional[str] = spec.get("type")
        if self.type is not None and self.type not in _TYPES:
            raise InvalidTemplateError(f"Schema for token '{token}' has unknown type {self.type!r} (use int or str)")

        self.enum: Optional[List[Any]] = spec.get("enum")
        if self.enum is not None:
            if not isinstance(self.enum, (list, tuple)) or not self.enum:
                raise InvalidTemplateError(f"Schema for token '{token}': enum must be a non-empty list")
            if self.type == "int" and any(_to_int(item) is None for item in self.enum):
                raise InvalidTemplateError(f"Schema for token '{token}': enum values must be integers for type int")

        self.regex: Optional[str] = spec.get("regex")
        self._compiled = None
        if self.regex is not None:
            try:
                self._compiled = re.compile(str(self.regex))
            except re.error as e:
                raise InvalidTemplateError(f"Schema for token '{token}' has an invalid regex {self.regex!r}: {e}") from e

        self.min = spec.get("min")
        self.max = spec.get("max")
        for bound in (self.min, self.max):
            if bound is not None and (self.type != "int" or _to_int(bound) is None or isinstance(bound, str)):
                raise InvalidTemplateError(f"Schema for token '{token}': min and max need type int and integer bounds")
        if self.min is not None and self.max is not None and self.min > self.max:
            raise InvalidTemplateError(f"Schema for token '{token}': min {self.min} is greater than max {self.max}")

    def check(self, value: Any) -> Tuple[Any, List[str]]:
        """
            Check a value against the rules.

            :param value: The value to check.
            :return: (value to use, problems). The value is converted to int for type int, and is otherwise
                     unchanged. The problems list is empty when the value is acceptable.
        """
        problems: List[str] = []
        raw = str(value)
        token = self.token
        result = value

        if self.type == "int":
            number = _to_int(value)
            if number is None:
                return value, [f"'{token}' must be an integer (got {value!r})"]
            result = number
            if self.min is not None and number < self.min:
                problems.append(f"'{token}' must be >= {self.min} (got {number})")
            if self.max is not None and number > self.max:
                problems.append(f"'{token}' must be <= {self.max} (got {number})")

        if self._compiled is not None and not self._compiled.fullmatch(raw):
            problems.append(f"'{token}' must match '{self.regex}' (got {raw!r})")

        if self.enum is not None:
            if self.type == "int":
                allowed = result in [_to_int(item) for item in self.enum] if isinstance(result, int) else False
            else:
                allowed = raw in [str(item) for item in self.enum]
            if not allowed:
                problems.append(f"'{token}' must be one of {list(self.enum)} (got {raw!r})")

        return result, problems

    def regex_hint(self) -> Optional[str]:
        """
            A regular expression fragment that matches the allowed values, used when parsing paths so that
            the token is matched precisely instead of as 'anything without a slash'.
            None when the rules don't narrow the text (or the token is an int, which parses as digits).
        """
        if self.type == "int":
            return None
        if self.enum is not None:
            options = sorted((re.escape(str(item)) for item in self.enum), key=len, reverse=True)
            return "(?:" + "|".join(options) + ")"
        if self.regex is not None:
            return f"(?:{self.regex})"
        return None
