# exceptions.py

class ResolveError(Exception):
    """
        Raised when path resolution fails.
    """
    pass


class TemplateNotFoundError(Exception):
    """
        Raised when a named template is not found.
    """
    pass


class HookExecutionError(Exception):
    """
        Raised when a before/after hook fails.
    """
    pass


class InvalidTemplateError(Exception):
    """
        Raised when a template is invalid or incomplete.
    """
    pass


class ContextValidationError(Exception):
    """
        Raised when a context fails validation for a template.
    """
    pass


class ParseError(ResolveError):
    """
        Raised when a path does not match the template it is being parsed with, or matches no template.
    """
    pass


class SchemaValidationError(ContextValidationError):
    """
        Raised when context values break the rules a template's schema declares for them.
    """
    pass


class UnsetEnvironmentVariableError(ResolveError):
    """
        Raised when a pattern uses an environment variable ($VAR, ${VAR} or %VAR%) that is not set.
    """

    def __init__(self, names, pattern=None):
        self.names = list(names)
        self.pattern = pattern
        message = f"Environment variable(s) not set: {', '.join(self.names)}"
        if pattern is not None:
            message += f" (used in pattern {pattern!r})"
        super().__init__(message)


class RootMapError(Exception):
    """
        Raised when a root map is invalid, a root name is unknown, or a path cannot be translated between platforms.
    """
    pass


class UnsafeContextValueError(ContextValidationError):
    """
        Raised when a context value could escape its place in the path (e.g. '../x' or a value containing a separator).
    """
    pass
