"""
Command line interface: ``conflux-resolve`` (or ``python -m conflux_path_resolver``).

Subcommands: ``resolve``, ``parse``, ``find``, ``versions`` and ``translate``. Results go to stdout, errors to
stderr with exit code 1, so the output can be used directly in scripts. Calling it without a subcommand
(``conflux-resolve --template ...``) is the same as ``resolve``.
"""
import argparse
import json
import logging
import os
import sys
from typing import Any, Dict, List, Optional

from . import __version__
from .exceptions import RootMapError
from .resolver import PathResolver
from .roots import RootMap
from .template_loader import TemplateLoader


def parse_context_arg(data_arg: str) -> Dict[str, Any]:
    """
        Parses the context argument, which can be a JSON file, a JSON string, or key=value pairs.

        :param data_arg: The context data as a file path, JSON string, or key=value pairs.

        :returns: Parsed context data as a dictionary.

        :raises ValueError: If the input format is invalid.
    """
    if os.path.isfile(data_arg):
        with open(data_arg, 'r', encoding='utf-8') as f:
            return json.load(f)

    try:
        return json.loads(data_arg)
    except json.JSONDecodeError:
        context = {}
        for pair in data_arg.strip().split():
            if "=" not in pair:
                raise ValueError(f"Invalid context pair: '{pair}' (expected key=value)")
            key, value = pair.split("=", 1)
            context[key.strip()] = value.strip()
        return context


def validate_template_files(template_files: list) -> None:
    """
        Validates that all template files exist.

        :param template_files: List of template file paths.

        :raises FileNotFoundError: If any template file does not exist.
    """
    for file in template_files:
        if not os.path.isfile(file):
            raise FileNotFoundError(f"Template file '{file}' does not exist.")


COMMANDS = ("resolve", "parse", "find", "versions", "translate")


def build_parser() -> argparse.ArgumentParser:
    """Builds the argument parser for ``conflux-resolve``."""
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--templates", nargs="+", help="List of template files.")
    common.add_argument("--roots", help="YAML file mapping root names to per-platform paths.")
    common.add_argument("--strict", action="store_true", help="Enable strict mode.")
    common.add_argument("--verbose", action="store_true", help="Show the library's debug log and full tracebacks.")

    parser = argparse.ArgumentParser(
        prog="conflux-resolve",
        description="Resolve and parse paths using templates. Without a subcommand, 'resolve' is assumed.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", metavar="{" + ",".join(COMMANDS) + "}")

    p = sub.add_parser("resolve", parents=[common], help="Build a path from a template and context.")
    p.add_argument("--template", required=True, help="Name of the template to use.")
    p.add_argument("--data", required=True, help="Context data (JSON file, JSON string, or key=value pairs).")

    p = sub.add_parser("parse", parents=[common], help="Turn a path back into its context (JSON).")
    p.add_argument("--template", required=True, help="Name of the template the path was built with.")
    p.add_argument("--path", required=True, help="The path to parse.")

    p = sub.add_parser("find", parents=[common], help="Find which template a path belongs to (JSON).")
    p.add_argument("--path", required=True, help="The path to look up.")
    p.add_argument("--all", action="store_true", help="List every matching template, best match first.")

    p = sub.add_parser("versions", parents=[common], help="List existing versions on disk, newest first.")
    p.add_argument("--template", required=True, help="Name of the template to search.")
    p.add_argument("--data", required=True, help="Context for every token except the version token.")
    p.add_argument("--token", default="version", help="Name of the version token (default: version).")
    p.add_argument("--latest", action="store_true", help="Print only the newest version's path.")

    p = sub.add_parser("translate", parents=[common], help="Rewrite a path for another platform (needs --roots).")
    p.add_argument("--path", required=True, help="The path to translate.")
    p.add_argument("--to", choices=("windows", "linux", "darwin"), help="Target platform (default: this machine).")
    return parser


def _build_resolver(args, logger) -> PathResolver:
    roots = RootMap.from_file(args.roots) if args.roots else None
    if args.command == "translate":
        if roots is None:
            raise ValueError("translate needs --roots")
        return PathResolver(loader=TemplateLoader(logger=logger), roots=roots, logger=logger)
    if not args.templates:
        raise ValueError("--templates is required")
    validate_template_files(args.templates)
    loader = TemplateLoader(args.templates, logger=logger)
    return PathResolver(loader=loader, strict=args.strict, roots=roots, logger=logger)


def _run(args, resolver: PathResolver) -> str:
    """Runs the chosen subcommand and returns the text to print."""
    if args.command == "resolve":
        return resolver.resolve(args.template, parse_context_arg(args.data))
    if args.command == "parse":
        return json.dumps(resolver.parse(args.template, args.path), indent=2, default=str)
    if args.command == "find":
        matches = resolver.find_templates(args.path)
        if not matches:
            raise ValueError(f"No template matches '{args.path}'")
        if not args.all:
            matches = matches[:1]
        found = [{"template": name, "context": ctx} for name, ctx in matches]
        return json.dumps(found if args.all else found[0], indent=2, default=str)
    if args.command == "versions":
        found = resolver.find_versions(args.template, parse_context_arg(args.data), token=args.token)
        if args.latest:
            if not found:
                raise ValueError("No versions found")
            return found[0][1]
        return "\n".join(path for _, path in found)
    return resolver.translate(args.path, to=args.to)


def main(argv: Optional[List[str]] = None) -> None:
    """
        Entry point. Exits with status 1 if the command fails.

        :param argv: Arguments to parse; defaults to ``sys.argv[1:]``.
    """
    argv = list(sys.argv[1:] if argv is None else argv)
    # Backwards compatible form: `conflux-resolve --template ...` means `conflux-resolve resolve --template ...`.
    if argv and argv[0] not in COMMANDS and argv[0] not in ("-h", "--help", "--version"):
        argv.insert(0, "resolve")

    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help()
        sys.exit(1)

    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.WARNING,
                        format="%(levelname)s: %(message)s")
    library_logger = logging.getLogger("conflux_path_resolver.cli")
    library_logger.setLevel(logging.DEBUG if args.verbose else logging.WARNING)

    try:
        output = _run(args, _build_resolver(args, library_logger))
    except Exception as e:
        logging.error("%s failed: %s", args.command, e, exc_info=args.verbose)
        sys.exit(1)

    if output:
        print(output)


if __name__ == "__main__":
    main()
