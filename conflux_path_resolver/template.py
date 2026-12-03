# template.py

import os
import re
import string
from typing import Dict, Optional, List, Any
from .exceptions import InvalidTemplateError, ContextValidationError, SchemaValidationError
from .schema import TokenSchema
from .exceptions import UnsetEnvironmentVariableError
from .resolver_utils import (
    extract_tokens, check_context_values, expand_pattern_env, find_unset_env_vars, glob_to_regex, is_path_token,
)


class Template:
    """
        Represents a path template with optional inheritance, metadata, and validation.
    """

    def __init__(
        self,
        name: str,
        pattern: str,
        defaults: Optional[Dict[str, Any]] = None,
        root: Optional[str] = None,
        parent: Optional[str] = None,
        tags: Optional[List[str]] = None,
        metadata: Optional[Dict[str, Any]] = None,
        path_tokens: Optional[List[str]] = None,
        schema: Optional[Dict[str, Dict[str, Any]]] = None,
    ):
        self.name = name # Template name
        self.pattern = pattern # Template pattern string
        self.defaults = dict(defaults or {}) # Default values for tokens
        self.root = root # Default value for the {root} token (the pattern, not the resolver, places it)
        if root is not None:
            self.defaults.setdefault("root", root)
        self.parent = parent # Parent template name for inheritance
        self.tags = tags or [] # Tags associated with the template
        self.metadata = metadata or {} # Metadata dictionary for additional information
        self.path_tokens = path_tokens or [] # Extra tokens allowed to contain path separators
        self.schema_spec = dict(schema or {}) # Raw per-token rules, as written in the YAML
        self.schema = {token: TokenSchema(token, spec) for token, spec in self.schema_spec.items()}
        try:
            self.tokens = extract_tokens(pattern) # Extract tokens from the pattern
        except ValueError as e:
            raise InvalidTemplateError(f"Template '{name}' has an invalid pattern {pattern!r}: {e}") from e

    def validate_context(self, context: Dict[str, Any]):
        """
            Ensure all required tokens are present in the context.

            :param context: The context dictionary to validate.
            :raises ContextValidationError: If any required tokens are missing.
        """
        missing = [token for token in self.tokens if token not in context]
        if missing:
            raise ContextValidationError(
                f"Template '{self.name}' missing context keys: {missing}"
            )

    def check_values(self, context: Dict[str, Any]):
        """
            Ensure the context values used by this template cannot escape their place in the path.
            See resolver_utils.check_context_values for the rules.

            :param context: The context dictionary to check.
            :raises UnsafeContextValueError: If a value contains '..', a null byte, or (for
                                             non-path tokens) a path separator.
        """
        check_context_values(self.tokens, context, self.path_tokens)

    def _compile(self):
        """
            Build the regular expression that matches paths produced by this template.

            Every token becomes a capture group (a repeated token is matched with a back-reference, so it has to be
            the same everywhere). Ordinary tokens cannot span folders; path tokens (see is_path_token) can.
            Tokens with a numeric format spec ('{version:03}', '{frame:04d}') only match digits.
            Glob characters in the pattern ('v*', 'v[0-9]') match loosely, and $ENV vars are expanded as in resolve().

            :return: (compiled regex, {token: group name}, set of numeric tokens, number of literal characters)
        """
        pattern = expand_pattern_env(self.pattern).replace("\\", "/")
        groups: Dict[str, str] = {}
        numeric = set()
        parts = []
        literal_length = 0

        for literal, field, spec, _ in string.Formatter().parse(pattern):
            literal_length += len(literal)
            parts.append(glob_to_regex(literal))
            if field is None:
                continue
            if field == "":  # positional "{}" cannot be named; match anything
                parts.append(".+?")
                continue
            if field in groups:
                parts.append(f"(?P={groups[field]})")
                continue

            group = f"t{len(groups)}"
            groups[field] = group
            rule = self.schema.get(field)
            hint = rule.regex_hint() if rule else None
            if rule and rule.type == "int":
                regex = r"[+-]?\d+"
            elif hint:
                regex = hint
            elif spec.endswith("d") or re.fullmatch(r"0>?\d+", spec):
                numeric.add(field)
                regex = r"\d+"
            elif is_path_token(field, self.path_tokens):
                regex = ".+?"
            else:
                regex = "[^/]+?"
            parts.append(f"(?P<{group}>{regex})")

        flags = re.IGNORECASE if os.name == "nt" else 0
        return re.compile("".join(parts), flags), groups, numeric, literal_length

    def match(self, path: str) -> Optional[Dict[str, Any]]:
        """
            Reverse of resolving: extract the context values from a path built with this template.
            Both '/' and '\\' are accepted as separators in the path; path tokens such as root come back with '/'.
            Tokens with a numeric spec ('{version:03}') or an int schema come back as int, all others as str.
            Values that break the template's schema count as no match, and so does a pattern that uses an
            environment variable which is not set.
            Only the tokens used in the pattern are returned (defaults that never reached the path cannot be known).

            When values can themselves contain the characters around a token (e.g. '_' between shot and task),
            the shortest possible value is chosen for each token, left to right.

            :param path: The path to parse.
            :return: The context dictionary, or None if the path doesn't match this template.
        """
        try:
            regex, groups, numeric, _ = self._compile()
        except UnsetEnvironmentVariableError:
            return None  # the pattern cannot be expanded here, so no path can be matched against it
        matched = regex.fullmatch(str(path).replace("\\", "/"))
        if not matched:
            return None
        result = {}
        for token, group in groups.items():
            value = raw = matched.group(group)
            rule = self.schema.get(token)
            if rule:
                value, problems = rule.check(raw)
                if problems:
                    return None
            if token in numeric and (rule is None or rule.type is None):
                value = int(raw)
            result[token] = value
        return result

    def unset_env_vars(self) -> List[str]:
        """
            The environment variables this template's pattern uses that are not set.
        """
        return find_unset_env_vars(self.pattern)

    def literal_length(self) -> int:
        """
            Number of fixed characters in the pattern: a rough measure of how specific the template is.
        """
        return self._compile()[3]

    def apply_schema(self, context: Dict[str, Any]) -> Dict[str, Any]:
        """
            Check the context against the template's schema and return a copy with int tokens converted to int
            (so '4' formats correctly with a '{version:03}' spec). Tokens missing from the context are skipped;
            presence is validate_context's job.

            :param context: The context dictionary to check.
            :return: The checked (and converted) context.
            :raises SchemaValidationError: Listing every rule that was broken.
        """
        checked = dict(context)
        problems = []
        for token in self.tokens:
            rule = self.schema.get(token)
            if rule is None or token not in checked:
                continue
            checked[token], found = rule.check(checked[token])
            problems.extend(found)
        if problems:
            raise SchemaValidationError(f"Template '{self.name}' rejected the context: " + "; ".join(problems))
        return checked

    def choices(self, token: str) -> Optional[List[Any]]:
        """
            The values a token is restricted to by an `enum` in the schema, e.g. to fill a dropdown.

            :param token: The token name.
            :return: A copy of the enum list, or None if the token has no enum.
        """
        rule = self.schema.get(token)
        return list(rule.enum) if rule and rule.enum else None

    def apply_defaults(self, context: Dict[str, Any]) -> Dict[str, Any]:
        """
            Return a new context with defaults merged into missing keys.

            :param context: The context dictionary to merge with defaults.
            :return: A new context dictionary with defaults applied.
        """
        merged = dict(self.defaults)
        merged.update(context)
        return merged

    def get_resolved_pattern(self) -> str:
        """
            Return the raw pattern string.
            This is useful for debugging or logging purposes.
        """
        return self.pattern

    def describe(self) -> Dict[str, Any]:
        """
            Return a summary of this template.
            This includes its name, pattern, tokens, root, parent, tags, metadata, and defaults.

            :return: A dictionary containing the template's details.
        """
        return {
            "name": self.name,
            "pattern": self.pattern,
            "tokens": self.tokens,
            "root": self.root,
            "parent": self.parent,
            "tags": self.tags,
            "metadata": self.metadata,
            "path_tokens": self.path_tokens,
            "schema": self.schema_spec,
            "defaults": self.defaults,
        }
