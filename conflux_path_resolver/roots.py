# roots.py

import re
import sys
from typing import Any, Dict, List, Optional, Tuple

import yaml

from .exceptions import RootMapError

PLATFORMS = ("windows", "linux", "darwin")


def current_platform() -> str:
    """
        The name this library uses for the running OS: 'windows', 'darwin' (macOS) or 'linux' (everything else).
    """
    if sys.platform.startswith("win"):
        return "windows"
    if sys.platform == "darwin":
        return "darwin"
    return "linux"


def normalise(path: Any) -> str:
    """
        Normalise a path for comparison: forward slashes only, repeated slashes collapsed
        (a leading '//' for UNC paths is kept) and no trailing slash ('Z:/' becomes 'Z:', '/' stays '/').
    """
    text = str(path).replace("\\", "/")
    unc = text.startswith("//")
    text = re.sub(r"/{2,}", "/", text)
    if unc:
        text = "/" + text
    if len(text) > 1:
        text = text.rstrip("/") or "/"
    return text


class RootMap:
    """
        Named storage roots and where each one is mounted on every platform, so one template set works on
        Windows, Linux and macOS and paths can be translated between them.

            roots:
              projects:
                windows: "Z:/projects"
                linux:   /mnt/projects
                darwin:  /Volumes/projects

        Use the name wherever a root is expected (the `root` token, or any token ending in `_root`) and the
        resolver substitutes this machine's path. Anything that is not a configured name is used as a literal path.

        :param roots: {root name: {platform: path}}. Platforms are 'windows', 'linux' and 'darwin'; a root only
                      needs the platforms it is actually mounted on.
        :param platform: The platform this process runs on. Defaults to the running OS; pass one to
                         resolve for another platform (e.g. when preparing paths for a farm).
        :raises RootMapError: If the configuration is invalid.
    """

    def __init__(self, roots: Dict[str, Dict[str, str]], platform: Optional[str] = None):
        if not isinstance(roots, dict) or not roots:
            raise RootMapError("Roots must be a non-empty mapping of root name to {platform: path}")

        self.platform = platform or current_platform()
        if self.platform not in PLATFORMS:
            raise RootMapError(f"Unknown platform {self.platform!r} (use one of {list(PLATFORMS)})")

        self._roots: Dict[str, Dict[str, str]] = {}
        for name, paths in roots.items():
            if not isinstance(paths, dict) or not paths:
                raise RootMapError(f"Root '{name}' must map platforms to paths, got {paths!r}")
            unknown = set(paths) - set(PLATFORMS)
            if unknown:
                raise RootMapError(f"Root '{name}' has unknown platforms {sorted(unknown)} (use {list(PLATFORMS)})")
            for platform_name, path in paths.items():
                if not isinstance(path, str) or not path.strip():
                    raise RootMapError(f"Root '{name}' needs a non-empty path for {platform_name}, got {path!r}")
            self._roots[str(name)] = {p: normalise(path) for p, path in paths.items()}

    @classmethod
    def from_file(cls, file_path: str, platform: Optional[str] = None) -> "RootMap":
        """
            Load a YAML file with a top-level `roots:` mapping (or the mapping itself).

            :param file_path: Path to the YAML file.
            :param platform: See the class docs.
            :raises RootMapError: If the file is missing or invalid.
        """
        try:
            with open(file_path, "r", encoding="utf-8") as f:
                data = yaml.safe_load(f)
        except OSError as e:
            raise RootMapError(f"Cannot read roots file {file_path}: {e}") from e
        if isinstance(data, dict) and isinstance(data.get("roots"), dict):
            data = data["roots"]
        return cls(data, platform=platform)

    # -- lookups ------------------------------------------------------------------------------------------------

    def names(self) -> List[str]:
        """
            The configured root names.
        """
        return list(self._roots)

    def __contains__(self, name: object) -> bool:
        return name in self._roots

    def __repr__(self) -> str:
        return f"<RootMap {self.names()} on {self.platform}>"

    def local(self, name: str, platform: Optional[str] = None) -> str:
        """
            The path of a root on a platform.

            :param name: The root name.
            :param platform: The platform to look up. Defaults to this process's platform.
            :raises RootMapError: If the root is unknown or isn't mounted on that platform.
        """
        if name not in self._roots:
            raise RootMapError(f"Unknown root '{name}' (known: {self.names()})")
        platform = platform or self.platform
        if platform not in PLATFORMS:
            raise RootMapError(f"Unknown platform {platform!r} (use one of {list(PLATFORMS)})")
        try:
            return self._roots[name][platform]
        except KeyError:
            raise RootMapError(f"Root '{name}' has no path configured for {platform}") from None

    def resolve_name(self, value: Any) -> Any:
        """
            Turn a root name into this platform's path. Anything that is not a configured name
            (a literal path, a non-string) is returned unchanged.
        """
        if isinstance(value, str) and value in self._roots:
            return self.local(value)
        return value

    # -- reverse lookups ----------------------------------------------------------------------------------------

    def _match(self, path: Any) -> Optional[Tuple[str, str]]:
        """
            Find the configured root a path lives under (on any platform, longest root wins).
            Windows roots compare case-insensitively.

            :return: (root name, remainder of the path after the root, starting with '/' or empty), or None.
        """
        normalised = normalise(path)
        best = None
        for name, paths in self._roots.items():
            for platform_name, root in paths.items():
                subject, prefix = (normalised.lower(), root.lower()) if platform_name == "windows" else (normalised, root)
                base = prefix.rstrip("/")
                if subject == prefix or subject.startswith(base + "/"):
                    if best is None or len(root) > len(best[0]):
                        best = (root, name, normalised[len(root.rstrip("/")):])
        return (best[1], best[2]) if best else None

    def to_logical(self, path: Any) -> Optional[Tuple[str, str]]:
        """
            Split a path into the root it lives under and the rest.

            :return: (root name, remainder starting with '/', or '' for the root itself), or None if the path
                     is not under any configured root.
        """
        return self._match(path)

    def exact_name(self, value: Any) -> Optional[str]:
        """
            The root name a path is exactly equal to (on any platform), or None.
        """
        found = self._match(value) if isinstance(value, str) else None
        return found[0] if found and found[1] == "" else None

    def translate(self, path: Any, to: Optional[str] = None) -> str:
        """
            Rewrite a path that lives under a configured root so it is valid on another platform.
            Separators come out as '/'.

            :param path: A path under any platform's mount of a root.
            :param to: The target platform. Defaults to this process's platform.
            :raises RootMapError: If the path is not under a configured root, or the root has no path on the target.
        """
        found = self._match(path)
        if found is None:
            raise RootMapError(f"Path is not under any configured root: {path}")
        name, remainder = found
        target = self.local(name, to).rstrip("/")
        return (target + remainder) or "/"
