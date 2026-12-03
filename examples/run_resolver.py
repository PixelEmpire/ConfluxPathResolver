"""
Example usage of ConfluxPathResolver with the templates shipped in ../templates.

Run from anywhere:  python examples/run_resolver.py
Nothing is written to disk.
"""
import logging
import os
import sys

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, REPO_ROOT)  # lets the example run without `pip install`

from resolver import PathResolver  # noqa: E402
from roots import RootMap  # noqa: E402
from template_loader import TemplateLoader  # noqa: E402

TEMPLATES_DIR = os.path.join(REPO_ROOT, "templates")


def basics(loader, logger):
    resolver = PathResolver(loader, strict=True, logger=logger)

    shot = {"root": "Z:/projects", "project": "dragonfire", "sequence": "SQ001", "shot": "SH010", "task": "comp"}

    # Defaults from the template (ext, version) fill in what we leave out.
    print("Shot workfile :", resolver.resolve("shot_workfile", shot))
    print("Asset publish :", resolver.resolve("asset_publish", {
        "root": "Z:/projects", "project": "dragonfire", "asset_type": "char", "asset_name": "orc", "task": "model",
    }))

    # The frame number can be a real frame or a placeholder (defaults to "####").
    print("Frame sequence:", resolver.resolve("render_frames", {**shot, "task": "lighting"}))
    print("Single frame  :", resolver.resolve("render_frames", {**shot, "task": "lighting", "frame": "1001"}))

    # The same templates work backwards: from a path to its template and context.
    name, context = resolver.find_template(resolver.resolve("shot_workfile", {**shot, "version": "004"}))
    print("Parsed        :", name, context)

    # Hooks run on every resolve(): "before" may modify the context, "after" sees the result.
    def force_uppercase_shot(context):
        context["shot"] = context["shot"].upper()

    resolver.hooks.register("before", "resolve", force_uppercase_shot)
    resolver.hooks.register("after", "resolve", lambda path, context: print("  hook saw:", path))
    print("With hooks    :", resolver.resolve("shot_workfile", {**shot, "shot": "sh020"}))


def roots(loader, logger):
    """
        Roots are named storage locations with a path per platform (see templates/roots.yaml).
        Callers pass the name and each machine gets its own path.
    """
    roots_file = os.path.join(TEMPLATES_DIR, "roots.yaml")
    shot = {"root": "projects", "project": "dragonfire", "sequence": "SQ001", "shot": "SH010", "task": "comp"}

    print("\nOne context, three platforms:")
    for platform in ("windows", "linux", "darwin"):
        resolver = PathResolver(loader, roots=RootMap.from_file(roots_file, platform=platform), logger=logger)
        print(f"  {platform:8}:", resolver.resolve("shot_workfile", shot))

    # From here on, act as a Linux machine.
    resolver = PathResolver(loader, roots=RootMap.from_file(roots_file, platform="linux"), logger=logger)

    # A path written on Windows parses to the same context, with the root reported by name...
    windows_path = "Z:\\projects\\dragonfire\\sequences\\SQ001\\SH010\\work\\comp\\SH010_comp_v004.nk"
    print("\nParsed on Linux :", resolver.parse("shot_workfile", windows_path))

    # ...and can be translated into this machine's path.
    print("Translated      :", resolver.translate(windows_path))
    print("To macOS        :", resolver.translate(windows_path, to="darwin"))


def main():
    # Quiet logger: the library logs every step at DEBUG/INFO by default.
    logger = logging.getLogger("conflux.example")

    templates = [os.path.join(TEMPLATES_DIR, name) for name in ("base.yaml", "assets.yaml", "shots.yaml")]
    loader = TemplateLoader(templates, logger=logger)

    basics(loader, logger)
    roots(loader, logger)


if __name__ == "__main__":
    main()
