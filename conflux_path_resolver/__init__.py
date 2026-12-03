"""Template-driven path resolution for production pipelines."""

__version__ = "0.1.0"

from .context import Context
from .exceptions import *  # noqa: F401,F403
from .hooks import HookManager
from .resolver import PathResolver
from .roots import RootMap
from .schema import TokenSchema
from .template import Template
from .template_loader import TemplateLoader

from . import exceptions as _exceptions

__all__ = [
    "__version__", "Context", "HookManager", "PathResolver", "RootMap", "TokenSchema", "Template", "TemplateLoader",
] + [n for n in dir(_exceptions) if n.endswith(("Error", "Exception")) and not n.startswith("_")]
