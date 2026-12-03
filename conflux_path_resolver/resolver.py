import os
import re
import glob
import logging
import warnings

from typing import Dict, Any, List, Optional, Tuple
from .template_loader import TemplateLoader
from .exceptions import ResolveError, ParseError
from .resolver_utils import (
    expand_pattern_env, expand_wildcards, extract_tokens, check_context_values, render_pattern,
    is_path_token,
)
from .hooks import HookManager
from .roots import RootMap
from .exceptions import RootMapError, UnsetEnvironmentVariableError


class PathResolver:
    """
        Path resolution using YAML templates.
        This class resolves paths based on templates defined in a YAML file.
        It supports context validation, environment variable expansion,
        wildcard expansion, and hook management.

        :param loader: An instance of TemplateLoader to load templates.
        :param strict: If True, raises an error if the context is missing required keys.
        :param auto_create_folders: Deprecated. If True, every resolve() creates the path's parent folder.
                                    Prefer resolve(..., create=True) or ensure_dirs().
        :param logger: An optional external logger. If not provided, a default logger is created.
        :param roots: An optional RootMap. Root names in the context are replaced by this platform's path,
                      and parse() reports roots by name.
    """
    def __init__(
        self,
        loader: TemplateLoader,
        strict: bool = True,
        auto_create_folders: bool = False,
        logger: logging.Logger = None,
        roots: Optional[RootMap] = None,
    ):
        """
            Initializes the PathResolver with a TemplateLoader instance.

            :param loader: An instance of TemplateLoader to load templates.
            :param strict: If True, raises an error if the context is missing required keys.
            :param auto_create_folders: Deprecated. If True, every resolve() creates the path's parent folder.
                                        Prefer resolve(..., create=True) or ensure_dirs().
            :param logger: An optional external logger. If not provided, a default logger is created.
            :param roots: An optional RootMap (see class docs).

            raises: TypeError: If loader is not an instance of TemplateLoader, or roots is not a RootMap.
        """
        # Use the provided logger or create a default one
        self.logger = logger or self._create_default_logger()

        if loader is None:
            loader = TemplateLoader(logger=self.logger)
        elif not isinstance(loader, TemplateLoader):
            raise TypeError("loader must be an instance of TemplateLoader")

        self.loader = loader
        if roots is not None and not isinstance(roots, RootMap):
            raise TypeError("roots must be an instance of RootMap")
        self.roots = roots
        self.hooks = HookManager()
        self.strict = strict
        self.auto_create_folders = auto_create_folders
        if auto_create_folders:
            warnings.warn(
                "auto_create_folders is deprecated; resolve() will stop creating folders by default. "
                "Use resolve(..., create=True) or PathResolver.ensure_dirs(path) instead.",
                DeprecationWarning,
                stacklevel=2,
            )

    def _create_default_logger(self) -> logging.Logger:
        """
            Creates a default logger for the PathResolver.
        """
        logger = logging.getLogger("PathResolver")
        logger.setLevel(logging.DEBUG)

        if not logger.hasHandlers():
            handler = logging.StreamHandler()
            handler.setFormatter(logging.Formatter("%(asctime)s - %(name)s - %(levelname)s - %(message)s"))
            logger.addHandler(handler)

        return logger

    def _map_roots(self, context: Dict[str, Any]) -> Dict[str, Any]:
        """
            Replace root names with this platform's path, for 'root' and every token ending in '_root'.
            Values that are not configured names (literal paths) are left alone.
        """
        if self.roots is None:
            return context
        return {k: self.roots.resolve_name(v) if is_path_token(k) else v for k, v in context.items()}

    def _name_roots(self, context: Dict[str, Any]) -> Dict[str, Any]:
        """
            Reverse of _map_roots for parse(): a root token whose value is exactly a configured root
            (on any platform) is reported by its name.
        """
        if self.roots is None:
            return context
        named = {}
        for key, value in context.items():
            name = self.roots.exact_name(value) if is_path_token(key) else None
            named[key] = name if name is not None else value
        return named

    def translate(self, path: str, to: Optional[str] = None) -> str:
        """
            Rewrite a path under a configured root so it is valid on another platform (see RootMap.translate).

            :param path: The path to translate.
            :param to: The target platform: 'windows', 'linux' or 'darwin'. Defaults to this machine's.
            :raises RootMapError: If no RootMap is configured, the path is under no root, or the root has no
                                  path on the target platform.
        """
        if self.roots is None:
            raise RootMapError("translate() needs a RootMap: pass roots=RootMap(...) to PathResolver")
        return self.roots.translate(path, to)

    def resolve(self, template_name: str, context: Dict[str, Any], create: Optional[bool] = None) -> str:
        """
            Resolves a path template with given context.
            Resolving only computes the path (wildcards are matched against the disk, which is read-only).
            Folders are created only when asked to, after the after-hooks have accepted the path.

            :param template_name: The name of the template to resolve.
            :param context: A dictionary containing the context for the template.
            :param create: True to create the path's parent folder, False to never create it.
                           None (default) follows the deprecated auto_create_folders setting.
            :return: The resolved path as a string.
        """
        self.logger.debug(f"Resolving template '{template_name}' with context: {context}")
        template = self.loader.get(template_name)
        full_context = template.apply_defaults(context)

        if self.strict:
            template.validate_context(full_context)

        # HOOKS — BEFORE RESOLVE
        self.hooks.run_before("resolve", full_context)

        # Root names become this platform's paths. Done after the hooks (they see the names the caller used),
        # and before the checks below, which therefore see the final values.
        full_context = self._map_roots(full_context)

        # Checked after the hooks so a hook cannot introduce an unsafe or invalid value either
        template.check_values(full_context)
        full_context = template.apply_schema(full_context)

        try:
            resolved_path, is_glob = render_pattern(template.get_resolved_pattern(), full_context)
        except KeyError as e:
            raise ResolveError(f"Missing key '{e.args[0]}' in context for template '{template_name}'")

        # Only wildcards written in the template are expanded; wildcard characters in context values are literal
        if is_glob:
            matches = expand_wildcards(resolved_path)
            if not matches:
                raise ResolveError(f"No matches found for wildcard path: {resolved_path}")
            resolved_path = matches[0]

        # HOOKS — AFTER RESOLVE (a hook can still reject the path before anything is written)
        self.hooks.run_after("resolve", resolved_path, full_context)

        if self.auto_create_folders if create is None else create:
            self.ensure_dirs(resolved_path)

        self.logger.info(f"Resolved path: {resolved_path}")

        return resolved_path

    def ensure_dirs(self, path: str) -> Optional[str]:
        """
            Creates the parent folder of a resolved path if it doesn't exist.

            :param path: A resolved file path.
            :return: The folder that was ensured, or None if the path has no folder part.
        """
        folder = os.path.dirname(path)
        if not folder:
            return None
        os.makedirs(folder, exist_ok=True)
        self.logger.info(f"Ensured directories for path: {folder}")
        return folder

    def parse(self, template_name: str, path: str) -> Dict[str, Any]:
        """
            Reverse of resolve(): extract the context from a path built with a template.
            Tokens with a numeric format spec ('{version:03}') come back as int, all others as str.
            resolve(template_name, parse(template_name, path)) gives the path back
            (apart from separators, which are normalised to '/' in path tokens such as root).

            :param template_name: The name of the template the path was built with.
            With a RootMap, a root that is exactly one of the configured roots (on any platform) comes back
            as its name, so the result is the same on every OS.

            :param path: The path to parse.
            :return: The context values found in the path.
            :raises ParseError: If the path doesn't match the template.
            :raises UnsetEnvironmentVariableError: If the pattern uses an environment variable that is not set.
        """
        template = self.loader.get(template_name)
        unset = template.unset_env_vars()
        if unset:
            raise UnsetEnvironmentVariableError(unset, template.pattern)
        context = template.match(path)
        if context is None:
            raise ParseError(f"Path does not match template '{template_name}': {path}")
        return self._name_roots(context)

    def find_templates(self, path: str) -> List[Tuple[str, Dict[str, Any]]]:
        """
            Finds every template a path matches, most specific first (most fixed characters in the pattern).
            Templates that start with a path token such as {root} can match many paths, so a path shared by
            a general and a specific template lists the specific one first.

            :param path: The path to look up.
            :return: A list of (template name, context) tuples, possibly empty.
        """
        found = []
        for name, template in self.loader.all().items():
            context = template.match(path)
            if context is not None:
                found.append((template.literal_length(), name, self._name_roots(context)))
        found.sort(key=lambda item: -item[0])  # stable: ties keep the order templates were loaded in
        return [(name, context) for _, name, context in found]

    def find_template(self, path: str) -> Tuple[str, Dict[str, Any]]:
        """
            Finds the most specific template a path matches, and the context it was built from.

            :param path: The path to look up.
            :return: A (template name, context) tuple.
            :raises ParseError: If no template matches.
        """
        matches = self.find_templates(path)
        if not matches:
            raise ParseError(f"No template matches path: {path}")
        return matches[0]

    def find_versions(self, template_name: str, context: Dict[str, Any], token: str = "version") -> List[Tuple[int, str]]:
        """
            Finds the existing paths for every version of a template on disk.
            The version token (e.g. "v{version:03}") is matched against folders/files that exist,
            so this follows whatever layout the template defines.

            :param template_name: The name of the template to search.
            :param context: Context for every token except the version token.
            :param token: Name of the version token in the pattern.
            :return: List of (version, path) tuples, newest version first.
        """
        template = self.loader.get(template_name)
        full_context = template.apply_defaults(context)
        full_context.pop(token, None)

        if self.strict:
            template.validate_context({**full_context, token: 0})

        full_context = self._map_roots(full_context)
        template.check_values(full_context)
        full_context = template.apply_schema(full_context)

        # Swap the version token for a marker, fill in the rest, then glob for the marker
        marker = "__CONFLUX_VERSION__"
        pattern = re.sub(r"\{" + re.escape(token) + r"(:[^}]*)?\}", marker, expand_pattern_env(template.get_resolved_pattern()))

        try:
            resolved = pattern.format(**full_context)
        except KeyError as e:
            raise ResolveError(f"Missing key '{e.args[0]}' in context for template '{template_name}'")

        if marker not in resolved:
            return [(0, resolved)] if os.path.exists(resolved) else []

        # Turn the resolved path into a regex that captures the version number
        version_regex = re.compile(
            "^" + re.escape(os.path.normpath(resolved)).replace(re.escape(marker), r"(\d+)") + "$",
            re.IGNORECASE if os.name == "nt" else 0,
        )

        versions = []
        for match in glob.glob(glob.escape(resolved).replace(marker, "*")):
            parsed = version_regex.match(os.path.normpath(match))
            if parsed:
                versions.append((int(parsed.group(1)), match))

        return sorted(versions, key=lambda item: item[0], reverse=True)

    def resolve_from_dict(self, pattern: str, context: Dict[str, Any]) -> str:
        """
            Resolves a raw pattern with given context.

            :param pattern: The raw pattern to resolve.
            :param context: A dictionary containing the context for the pattern.
            :return : The resolved path as a string.
            :raises ResolveError: If a key in the pattern is missing in the context or if no matches
                                are found for a wildcard path.
        """
        context = self._map_roots(context)
        check_context_values(extract_tokens(pattern), context)

        try:
            resolved_path, is_glob = render_pattern(pattern, context)
        except KeyError as e:
            if self.strict:
                raise ResolveError(f"Missing key '{e.args[0]}' in context for raw pattern")
            return pattern  # non-strict: hand back the pattern as it was given

        if is_glob:
            matches = expand_wildcards(resolved_path)
            if not matches:
                raise ResolveError(f"No wildcard match found for: {resolved_path}")
            resolved_path = matches[0]

        return resolved_path
