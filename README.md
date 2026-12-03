<p align="center">
  <img src="https://raw.githubusercontent.com/PixelEmpire/ConfluxPathResolver/main/Conflux_Path_Resolver_Logo.png" alt="ConfluxPathResolver" width="360">
</p>

<h1 align="center">ConfluxPathResolver</h1>

<p align="center">
  Template-driven path resolution for production pipelines.<br>
  Build paths from context, and read the context back out of paths.
</p>

<p align="center">
  <img alt="Build Status" src="https://img.shields.io/github/actions/workflow/status/PixelEmpire/ConfluxPathResolver/ci.yml?branch=main">
  <img alt="License" src="https://img.shields.io/github/license/PixelEmpire/ConfluxPathResolver">
  <img alt="Python" src="https://img.shields.io/badge/python-3.9%2B-blue">
  <img alt="Last Commit" src="https://img.shields.io/github/last-commit/PixelEmpire/ConfluxPathResolver">
</p>

---

## Overview

Studios keep hundreds of files in predictable places: `.../sequences/SQ001/SH010/work/comp/SH010_comp_v004.nk`.
ConfluxPathResolver describes those layouts once, in YAML, and then works in both directions:

- **Resolve**: `shot=SH010, task=comp, version=4` into a path.
- **Parse**: a path back into `shot=SH010, task=comp, version=4`, and which template it belongs to.

On top of that it validates what goes into a path, finds existing versions on disk, translates paths between
Windows, Linux and macOS, and lets you hook into the process. It is built for VFX and animation pipelines but
knows nothing about any particular DCC or studio: the conventions live in your templates.

| Capability | What it gives you |
|---|---|
| **Templates in YAML** | One readable definition per kind of path, with defaults and inheritance. |
| **Reverse parsing** | `parse()` and `find_template()` turn paths back into context. |
| **Token schemas** | Per-token rules (enum, regex, integer range) declared in the template. |
| **Safe by default** | Values can never add folder levels or escape their place with `..`. |
| **Root mapping** | Name a storage root once, map it per OS, translate paths between platforms. |
| **Version discovery** | Find every version of a path on disk, newest first. |
| **Wildcards and env vars** | Glob patterns and `$VARS` written in the template, never injected by values. See [Wildcards](#wildcards) and [Environment variables](#environment-variables). |
| **Hooks** | Run your own code before and after each resolution. |
| **Side-effect free** | Resolving only computes a path. Folders are created only when you ask. |

## At a glance

```yaml
# templates.yaml
shot_workfile:
  pattern: "{root}/{project}/{sequence}/{shot}/{task}/v{version:03}/{shot}_{task}.{ext}"
  defaults: {ext: nk, version: 1}
  schema:
    shot:    {regex: 'SH\d{3}'}
    task:    {enum: [comp, anim, lighting]}
    version: {type: int, min: 1}
```

```python
from conflux_path_resolver import PathResolver, TemplateLoader

resolver = PathResolver(TemplateLoader(["templates.yaml"]))

path = resolver.resolve("shot_workfile", {
    "root": "/mnt/projects", "project": "dragonfire", "sequence": "SQ001",
    "shot": "SH010", "task": "comp", "version": 4,
})
# /mnt/projects/dragonfire/SQ001/SH010/comp/v004/SH010_comp.nk

resolver.parse("shot_workfile", path)
# {'root': '/mnt/projects', 'project': 'dragonfire', 'sequence': 'SQ001',
#  'shot': 'SH010', 'task': 'comp', 'version': 4, 'ext': 'nk'}

resolver.resolve("shot_workfile", {..., "task": "paint"})
# SchemaValidationError: Template 'shot_workfile' rejected the context:
#   'task' must be one of ['comp', 'anim', 'lighting'] (got 'paint')
```

## Contents

1. [Installation](#installation)
2. [Core concepts](#core-concepts)
3. [How it works](#how-it-works)
4. [Quick start](#quick-start)
5. [Writing templates](#writing-templates)
6. [Guides](#guides)
   - [Resolving and strict mode](#resolving-and-strict-mode)
   - [Token schemas](#token-schemas)
   - [Roots and platforms](#roots-and-platforms)
   - [Parsing paths](#parsing-paths)
   - [Finding versions](#finding-versions)
   - [Hooks](#hooks)
   - [Creating folders](#creating-folders)
   - [Wildcards](#wildcards)
   - [Environment variables](#environment-variables)
   - [Safety rules](#safety-rules)
   - [Resolving raw patterns](#resolving-raw-patterns)
7. [Command line](#command-line)
8. [API reference](#api-reference)
9. [Errors](#errors)
10. [Shipped templates](#shipped-templates)
11. [Troubleshooting](#troubleshooting)
12. [Project layout](#project-layout)
13. [Testing](#testing)
14. [Contributing and license](#contributing-and-license)

---

## Installation

Requires Python 3.9 or newer and [PyYAML](https://pypi.org/project/PyYAML/).

```bash
git clone https://github.com/PixelEmpire/ConfluxPathResolver.git
cd ConfluxPathResolver
pip install -e .
```

This installs the `conflux_path_resolver` package and the `conflux-resolve` command (see
[Command line](#command-line)). For development add the test dependencies: `pip install -e ".[test]"`. Check the
install with:

```bash
conflux-resolve --version
python -c "import conflux_path_resolver; print(conflux_path_resolver.__version__)"
```

Everything public is importable from the package root:

```python
from conflux_path_resolver import PathResolver, TemplateLoader, RootMap, TokenSchema, HookManager
from conflux_path_resolver import ResolveError, ParseError   # and the other exceptions
```

The shipped `templates/` and `examples/` folders are part of the repository, not of the installed package.

## Core concepts

| Term | Meaning |
|---|---|
| **Template** | A named recipe for one kind of path, written in YAML: a pattern plus optional defaults, schema and parent. |
| **Pattern** | The path text with `{tokens}` in it: `{root}/{project}/{shot}_v{version:03}.{ext}`. |
| **Token** | A named placeholder in a pattern. Tokens accept Python format specs such as `{version:03}`. |
| **Context** | The dictionary of values you supply for the tokens. |
| **Defaults** | Values a template supplies when the context leaves a token out. |
| **Schema** | Rules for what a token may contain (enum, regex, integer range). |
| **Root** | The storage location a path starts from. The `{root}` token, or any token ending in `_root`. |
| **RootMap** | Optional configuration naming roots and giving each one's path on every platform. |
| **Hook** | A function you register to run before or after a resolution. |
| **Loader** | `TemplateLoader`: reads YAML files and resolves template inheritance. |
| **Resolver** | `PathResolver`: the object you call to resolve, parse, translate and search. |

## How it works

### Resolving

`resolver.resolve(template_name, context)` runs these steps in order. Anything that fails stops the process with an
exception, and nothing has been written to disk unless you asked for folders to be created.

```mermaid
flowchart TD
    A["resolve(template, context)"] --> B["Look up the template"]
    B --> C["Fill missing tokens from the template defaults"]
    C --> D{"strict mode?"}
    D -- yes --> E["Every token present? else ContextValidationError"]
    D -- no --> F
    E --> F["Run before-hooks (they may edit the context)"]
    F --> G["Replace root names with this platform's path (RootMap)"]
    G --> H["Safety check: no .. or path separators in values"]
    H --> I["Schema check: enum, regex, int range; ints converted"]
    I --> J["Expand environment variables in the pattern"]
    J --> K["Fill in the tokens"]
    K --> L{"pattern has wildcards?"}
    L -- yes --> M["Glob the disk, take the first sorted match"]
    L -- no --> N
    M --> N["Run after-hooks (they may reject the path)"]
    N --> O{"create folders requested?"}
    O -- yes --> P["Create the parent folder"]
    O -- no --> Q
    P --> Q["Return the path"]
```

A few consequences worth knowing:

- Before-hooks see the context as the caller wrote it (including root *names*); after-hooks see the final values.
- The safety and schema checks run after the hooks, so a hook cannot introduce a bad value.
- Environment variables and wildcards come only from the pattern. Context values are always literal.

### Parsing

`resolver.parse(template_name, path)` and `resolver.find_template(path)` run the pattern backwards:

```mermaid
flowchart TD
    A["parse(template, path)"] --> B["Turn the pattern into a regular expression"]
    B --> C["Each token becomes a capture group"]
    C --> D["Match the whole path, either slash style"]
    D --> E{"matched?"}
    E -- no --> X["ParseError"]
    E -- yes --> F["Check each value against its schema"]
    F --> G{"schema satisfied?"}
    G -- no --> X
    G -- yes --> H["Convert int tokens"]
    H --> I["Report roots by name (RootMap)"]
    I --> J["Return the context"]
```

`find_template(path)` does this for every loaded template and returns the most specific match.

## Quick start

**1. Describe your paths** in a YAML file, `templates.yaml`:

```yaml
shot_output:
  pattern: "{project_root}/{sequence}/{shot}/output/v{version:03}/{shot}_{task}.{ext}"
  defaults:
    task: comp
    ext: nk
    version: 1
```

**2. Load the templates and create a resolver:**

```python
from conflux_path_resolver import PathResolver, TemplateLoader

loader = TemplateLoader(["templates.yaml"])      # a list of YAML files
resolver = PathResolver(loader)                  # strict by default
```

**3. Resolve a path:**

```python
context = {
    "project_root": "/mnt/projects/dragonfire",
    "sequence": "SQ001",
    "shot": "SH010",
    "version": 4,            # task and ext come from the defaults
}

path = resolver.resolve("shot_output", context)
# /mnt/projects/dragonfire/SQ001/SH010/output/v004/SH010_comp.nk
```

**4. Go the other way:**

```python
resolver.parse("shot_output", path)
# {'project_root': '/mnt/projects/dragonfire', 'sequence': 'SQ001', 'shot': 'SH010',
#  'version': 4, 'task': 'comp', 'ext': 'nk'}
```

**5. Create the folder when you are ready to write a file:**

```python
resolver.resolve("shot_output", context, create=True)
```

A runnable script using the shipped templates, hooks and roots is in [examples/run_resolver.py](https://github.com/PixelEmpire/ConfluxPathResolver/blob/main/examples/run_resolver.py).

## Writing templates

A template file is a YAML mapping of template name to definition. Several files can be loaded together; a later file
overrides an earlier template with the same name. To load a whole folder use
`loader.add_template_files_from_directory("templates/")`.

### Template keys

| Key | Required | Meaning |
|---|---|---|
| `pattern` | yes | The path with `{tokens}`. |
| `parent` | no | Name of a template to inherit from. See [Inheritance](#inheritance). |
| `defaults` | no | Values used when the context does not supply a token. |
| `schema` | no | Per-token rules. See [Token schemas](#token-schemas). |
| `root` | no | A default value for the `{root}` token. It is only a default; the pattern decides where `{root}` goes. |
| `path_tokens` | no | Extra tokens that may contain `/` (see [Safety rules](#safety-rules)). |
| `tags` | no | A list of labels for your own tooling (`["publish", "shot"]`). Not used by the resolver. |
| `metadata` | no | A free-form mapping for your own tooling. Not used by the resolver. |

Tags and metadata are read from the template object, which makes them handy for filtering:

```python
publishes = [name for name, t in loader.all().items() if "publish" in t.tags]
```

### Tokens and format specs

Tokens use Python's [format mini-language](https://docs.python.org/3/library/string.html#format-specification-mini-language):

| Pattern | Context value | Result |
|---|---|---|
| `{shot}` | `"SH010"` | `SH010` |
| `v{version:03}` | `4` | `v004` |
| `{frame:04d}` | `7` | `0007` |
| `{frame}` | `"####"` | `####` (a placeholder for a whole sequence) |

> **Pad integers, not strings.** `{version:03}` zero-pads an integer, but with a *string* such as `"4"` Python 3.10+
> pads on the right (`"400"`) and Python 3.9 raises an error. Give such tokens `type: int` in the
> [schema](#token-schemas) and the resolver converts `"4"` to `4` for you.

To write a literal brace use `{{` and `}}`.

### Inheritance

A template can name a `parent`. It inherits the parent's pattern, `defaults`, `schema`, `metadata`, `tags`, `root`
and `path_tokens`, and overrides whatever it sets itself. `defaults`, `schema` and `metadata` are **merged** (the
child wins per key); everything else is replaced.

```yaml
base:
  pattern: "{root}/{project}"
  defaults: {root: /mnt/projects}
  schema: {project: {regex: '[A-Za-z0-9_-]+'}}

asset_workfile:
  parent: base
  pattern: "{root}/{project}/assets/{asset_name}/{asset_name}_v{version:03}.{ext}"
  defaults: {ext: ma, version: 1}        # root is still inherited
```

Circular inheritance and a missing parent are errors (`InvalidTemplateError`, `TemplateNotFoundError`).
Rules declared on a base apply to every template that inherits it, even though a child's pattern may not use the token.

## Guides

### Resolving and strict mode

```python
resolver = PathResolver(loader, strict=True)    # the default
```

- **Strict** (default): before anything else, every token in the pattern must be in the context (after defaults),
  otherwise `ContextValidationError` lists the missing ones. Tokens with format specs are checked too.
- **Non-strict**: that up-front check is skipped. A missing token then raises `ResolveError` when the pattern is
  formatted. [`resolve_from_dict`](#resolving-raw-patterns) is the exception: it returns the pattern unchanged.

Partial resolution (leaving unfilled tokens in the path) is not supported. The safety and schema checks run in both modes.

### Token schemas

A template can declare what each token may contain under `schema:`. Bad values are rejected before a path is built,
and the same rules make [parsing](#parsing-paths) more precise.

```yaml
shot_workfile:
  pattern: "{root}/{sequence}/{shot}/{task}/v{version:03}/{shot}_{task}.{ext}"
  schema:
    sequence: {regex: 'SQ\d{3}'}
    shot:     {regex: 'SH\d{3}'}
    task:     {enum: [comp, anim, light]}
    version:  {type: int, min: 1, max: 999}
    ext:      {enum: [nk, ma]}
```

| Key | Meaning |
|---|---|
| `type` | `int` accepts an int or a string of digits (`"4"`, `"004"`) and converts it to an int. Floats and booleans are rejected. `str` (the default) leaves the value alone. |
| `enum` | The only values allowed. |
| `regex` | The value must match **in full**; no `^` or `$` needed. Use single-quoted YAML so backslashes stay literal. |
| `min` / `max` | Integer bounds, for `type: int` only. |

```python
resolver.resolve("shot_workfile", {..., "shot": "SH10", "task": "paint", "version": 0})
# SchemaValidationError: Template 'shot_workfile' rejected the context: 'shot' must match 'SH\d{3}' (got 'SH10');
#   'task' must be one of ['comp', 'anim', 'light'] (got 'paint'); 'version' must be >= 1 (got 0)
```

- Every broken rule is reported at once. `SchemaValidationError` is a `ContextValidationError`.
- Defaults are validated too, and hooks cannot bypass the check.
- Schemas are inherited and merged per token: a child's entry for a token replaces the parent's entry for that token.
- When parsing, a path that breaks the schema does not match. Enums and regexes also guide the split, so
  `{shot}_{task}` parses correctly even when a task contains an underscore.
- `type: int` tokens parse back as `int`. Give them a format spec (`{version:03}`) to keep the padding on the way back.
- `template.choices("task")` returns an enum's values, for filling a dropdown. `template.describe()` includes the schema.
- Rules for tokens that are not in the pattern are ignored.

### Roots and platforms

A **root** is where a path starts: the `{root}` token, or any token whose name ends in `_root`. When people work on
Windows, Linux and macOS, the same storage is mounted in different places. A `RootMap` names each root once and records
where it lives on every platform.

```yaml
# roots.yaml
roots:
  projects:
    windows: "Z:/projects"
    linux:   /mnt/projects
    darwin:  /Volumes/projects
  renders:
    windows: "//nas/renders"
    linux:   /mnt/renders        # not mounted on macOS: that is allowed
```

```python
from conflux_path_resolver import RootMap

resolver = PathResolver(loader, roots=RootMap.from_file("roots.yaml"))

resolver.resolve("shot_workfile", {"root": "projects", ...})
# Z:/projects/...   on Windows
# /mnt/projects/... on Linux
```

**What it does**

- **Names become paths.** A root token whose value is a configured name is replaced by this machine's path.
  Any other value (a literal path) is used as is, so existing code keeps working. You can give a template a default
  root by name: `defaults: {root: projects}`.
- **Translation.** `resolver.translate(path, to="linux")` rewrites a path under any known root for another platform.
  The longest matching root wins, Windows roots compare case-insensitively, and both slash styles are accepted.
  The target defaults to the running platform.
  ```python
  resolver.translate("Z:\\projects\\dragonfire\\x.nk", to="linux")   # /mnt/projects/dragonfire/x.nk
  ```
- **Parsing by name.** `parse()` and `find_template()` report a root that is exactly a configured root, on *any*
  platform, by its name. A path written on Windows parses to `root: "projects"` on a Linux node, and
  `resolve(parse(path))` gives that node's own path.
- **Errors.** An unknown platform, or a root with no mount for the current platform, raises `RootMapError`
  (for example resolving `renders` on macOS above).

To work for another platform than the one you run on (say, preparing paths for a farm), pass it explicitly:
`RootMap(..., platform="windows")`. Platform names are `windows`, `linux` and `darwin`.

`RootMap` can also be used on its own: `local(name)`, `names()`, `translate(path, to)`, `to_logical(path)`.

A ready-made file to copy is [`templates/roots.yaml`](https://github.com/PixelEmpire/ConfluxPathResolver/blob/main/templates/roots.yaml): a `projects` root mounted on all three
platforms and a `renders` root with a UNC path and no macOS mount. Its paths are placeholders for your own storage.
[`examples/run_resolver.py`](https://github.com/PixelEmpire/ConfluxPathResolver/blob/main/examples/run_resolver.py) uses it to resolve one context on three platforms, parse a
Windows path on "Linux", and translate it.

### Parsing paths

Templates work in both directions.

```python
path = "Z:/projects/dragonfire/sequences/SQ001/SH010/work/comp/SH010_comp_v004.nk"

resolver.parse("shot_workfile", path)          # the context, or ParseError
resolver.find_template(path)                    # ('shot_workfile', {...context...})
resolver.find_templates(path)                   # every match, most specific first
```

- Tokens with a numeric spec (`{version:03}`, `{frame:04d}`) or an `int` schema come back as `int`; everything else as `str`.
- A token repeated in a pattern (`{shot}` in the folder and in the filename) must have the same value everywhere.
- Ordinary tokens cannot span folders. Root-style [path tokens](#safety-rules) can.
- Both `/` and `\` are accepted in the path. Path tokens such as `root` come back with `/`.
- `resolve(name, parse(name, path))` gives the path back (apart from slash style in roots).
- Only tokens used in the pattern are returned. Defaults that never reached the path cannot be known.
- Where values could contain the characters around a token (an `_` between `{shot}` and `{task}`), the shortest value
  is chosen, left to right. Schemas remove the ambiguity.
- `find_template` ranks by the amount of fixed text in the pattern. Templates that begin with a root token, like
  `base` (`{root}/{project}`), can match almost any path, so use `find_template` rather than a lone `parse` to *identify* a path.
- A failed match raises `ParseError`.

### Finding versions

`find_versions` looks on disk for every existing version of a template and returns `(version, path)` tuples,
newest first.

```python
resolver.find_versions("shot_workfile", context)
# [(4, '/mnt/projects/.../v004/...'), (3, '.../v003/...'), (1, '.../v001/...')]
```

The version token is `version` by default (`token="..."` to change it) and any value in the context is ignored.
The token can sit in a folder or in a file name; the rest of the pattern is filled in from the context. If the
pattern has no such token it returns `[(0, path)]` when the path exists, else `[]`.

### Hooks

Hooks run your code on every `resolve()`. The resolver owns a `HookManager` (`resolver.hooks`); the hooks fired are
the ones named `"resolve"`.

```python
def require_published_shot(context):          # before-hook: receives the context
    if context["shot"] in BLOCKED:
        raise ValueError("shot is locked")

def log_result(path, context):                # after-hook: receives the path and the context
    print("Resolved", path)

resolver.hooks.register("before", "resolve", require_published_shot)
resolver.hooks.register("after", "resolve", log_result)
```

- **Before-hooks** get the context with template defaults applied and may modify it in place. They run after
  strict-mode presence checks, so they cannot supply a missing required key. They see root *names*, not mapped paths.
- **After-hooks** get the final path and the final context. They run before folders are created, so raising from one
  prevents the folder being made.
- A hook that raises blocks the resolution and surfaces as `HookExecutionError` with the original exception as its cause.
- Safety and schema checks run after the before-hooks, so a hook cannot sneak in an invalid value.
- Hooks can be loaded from a dictionary, for example parsed from YAML, with `resolver.hooks.load_from_dict(data)`:
  ```yaml
  hooks:
    before:
      resolve: ["my_hooks.require_published_shot"]
  ```
  The dotted paths are imported, so only load hook configuration you trust.
- `register`, `unregister`, `clear_hooks` and `list_hooks` manage the registry.

### Creating folders

`resolve()` only computes a path. To create the parent folder:

```python
path = resolver.resolve("shot_output", context, create=True)     # per call

path = resolver.resolve("shot_output", context)
resolver.ensure_dirs(path)                                       # or separately
```

Only the folder is created, never the file. `create=False` never creates, and folders are made after the after-hooks
accept the path. The older `PathResolver(auto_create_folders=True)` flag still works but is deprecated.

### Wildcards

Wildcards written in a pattern are expanded against the disk: `*`, `?`, `[0-9]` and `[!x]`.

```yaml
latest_comp:
  pattern: "{root}/{shot}/comp/v*/{shot}_comp.nk"
```

The first match, sorted alphabetically, is returned; no match raises `ResolveError`. A sorted match is not necessarily
the newest version, so use [`find_versions`](#finding-versions) for that.

Only the pattern decides what is a wildcard. Characters in context values are always literal: `shot="odd[name"` or
`shot="*"` resolve to exactly that text, and in a pattern that does contain a wildcard a value like `a[1]` matches the
folder named `a[1]`, never a wider set. A lone `[` is not a wildcard.

### Environment variables

Write an environment variable in a template's **pattern** to pull a location from the environment, for example a
studio-wide mount that is set per machine:

```yaml
studio_cache:
  pattern: "$STUDIO_ROOT/{project}/cache/{shot}"
```

```python
# with STUDIO_ROOT=/studio in the environment
resolver.resolve("studio_cache", {"project": "dragonfire", "shot": "SH010"})
# /studio/dragonfire/cache/SH010
```

**Syntax**

| Form | Works on | Notes |
|---|---|---|
| `$VAR` | every platform | The name is letters, digits and `_`, and ends at the first other character, so `$STUDIO_ROOT/{project}` is fine. |
| `${VAR}` | every platform | Use this to put text straight after the name: `${STUDIO_ROOT}_cache/{project}`. |
| `%VAR%` | Windows only | Same idea: `%STUDIO_ROOT%cache`. |

A `{NAME}` that comes directly after a `$` is an environment variable, never a token. That is the only reading of
`${NAME}`, so a pattern cannot have a token with a `$` right in front of it, unless the token has a format spec
(`${amount:03}` is a token). A `$` that is not followed by a name (`$5`) stays as plain text.

**Where it applies**

- **The pattern only.** Variables are read from the fixed text of a template's `pattern` (and from the pattern given
  to `resolve_from_dict`). They are not expanded in context values, in a template's `defaults:` (so
  `defaults: {root: $STUDIO_ROOT}` gives the literal text `$STUDIO_ROOT`), in `schema:` rules, or in roots files.
  A context value like `shot="$SECRET"` therefore can never leak an environment variable into a path.
- **If you want a variable as the `root`,** either put it in the pattern (`pattern: "$STUDIO_ROOT/{project}"`, with no
  `{root}` token), or read it in your code: `{"root": os.environ["STUDIO_ROOT"]}`. When the location differs per OS,
  a [`RootMap`](#roots-and-platforms) is usually the better tool.
- **Read on every call,** not when the template loads, so changing the environment takes effect immediately.
- **Everywhere a pattern is used:** `resolve()`, `find_versions()`, `resolve_from_dict()`, and also `parse()` and
  `find_template()`, which expand the variable to its current value before matching. A path therefore only parses
  if it starts with the *current* value (a path under `/other/...` raises `ParseError` while `STUDIO_ROOT=/studio`).
- **An unset variable is an error.** `resolve()`, `find_versions()`, `resolve_from_dict()` and `parse()` raise
  `UnsetEnvironmentVariableError` (a `ResolveError`) naming every variable that is missing, so a path is never built
  with a literal `$STUDIO_ROOT` in it. `find_template()` / `find_templates()` simply skip a template whose variable is
  unset, because no path can match it, so one unset variable does not stop a lookup across all your templates.
- A value that contains braces is inserted literally; it cannot break the pattern.

**Things to watch for**

- **`~` is not expanded.** Use `os.path.expanduser` in your code.
- **Text cannot follow a bare `$VAR`.** `$STUDIO_ROOT_x` is read as a variable named `STUDIO_ROOT_x` (and fails as
  unset). Write `${STUDIO_ROOT}_x`.
- An exception that says a variable is not set means it is missing from the environment of the *process that is
  resolving*, which is not always your shell: services, farm jobs and DCC launchers each have their own environment.

### Safety rules

Context values are checked before a path is built (in `resolve()`, `find_versions()` and `resolve_from_dict()`), in
strict and non-strict mode. A value is rejected with `UnsafeContextValueError` (a `ContextValidationError`) if it
contains a null byte or a `..` segment, or, for ordinary tokens, a `/` or `\`. So `shot="../../etc"` or `task="a/b"`
cannot add, remove or escape folder levels, and cannot create folders outside the root with `create=True`.

Tokens that hold a whole path may contain separators (but never `..`): `root`, anything ending in `_root`, and any names
listed in a template's `path_tokens`:

```yaml
cache_path:
  pattern: "{root}/{project}/{sub_path}/{shot}"
  path_tokens: [sub_path]      # sub_path may be "a/b"; shot may not
```

Values are checked after the before-hooks run and after root names are mapped, so neither can introduce an unsafe value.

### Resolving raw patterns

For a one-off pattern with no template:

```python
resolver.resolve_from_dict("{root}/{shot}/file.ma", {"root": "/r", "shot": "SH010"})
```

It expands environment variables and wildcards and applies the root mapping and the safety checks, but has no
defaults, schema, hooks or inheritance. A missing key raises `ResolveError` in strict mode; in non-strict mode the
pattern is returned unchanged.

## Command line

`conflux-resolve` is installed with the package (`python -m conflux_path_resolver` runs the same thing without relying
on your `PATH`). It has one subcommand for each thing the library does:

| Subcommand | Does | Prints |
|---|---|---|
| `resolve` | Builds a path from a template and context. | The path. |
| `parse` | Turns a path back into its context. | JSON. |
| `find` | Finds which template a path belongs to. | JSON. |
| `versions` | Lists the versions that exist on disk. | One path per line, newest first. |
| `translate` | Rewrites a path for another platform. | The path. |

```bash
# resolve
conflux-resolve resolve --template shot_workfile   --templates templates/base.yaml templates/shots.yaml --roots templates/roots.yaml   --data "root=projects project=dragonfire sequence=SQ001 shot=SH010 task=comp version=004"

# parse a path back into a context, or find its template
conflux-resolve parse --template shot_workfile --templates templates/base.yaml templates/shots.yaml   --path /mnt/projects/dragonfire/sequences/SQ001/SH010/work/comp/SH010_comp_v004.nk
conflux-resolve find --templates templates/base.yaml templates/shots.yaml --path /mnt/projects/dragonfire/sequences/SQ001/SH010/work/comp/SH010_comp_v004.nk

# the newest version on disk
conflux-resolve versions --latest --template shot_workfile --templates templates/base.yaml templates/shots.yaml   --data "root=/mnt/projects project=dragonfire sequence=SQ001 shot=SH010 task=comp"

# a Windows path as seen from Linux
conflux-resolve translate --roots templates/roots.yaml --to linux --path "Z:/projects/dragonfire/a.nk"
```

Leaving out the subcommand is the same as `resolve`, so `conflux-resolve --template ... --templates ... --data ...`
from earlier versions still works.

**Options**

| Option | Used by | Meaning |
|---|---|---|
| `--template NAME` | `resolve`, `parse`, `versions` | The template to use. Required. |
| `--templates FILE [FILE ...]` | all except `translate` | One or more template YAML files. |
| `--data VALUE` | `resolve`, `versions` | The context: a JSON file, a JSON string, or space-separated `key=value` pairs. Required. |
| `--path PATH` | `parse`, `find`, `translate` | The path to work on. Required. |
| `--roots FILE` | all | A roots YAML file ([Roots and platforms](#roots-and-platforms)). Required by `translate`. |
| `--strict` | all | Turn on strict validation. The CLI is non-strict by default. |
| `--all` | `find` | List every matching template, best match first, instead of just the best. |
| `--latest` | `versions` | Print only the newest version's path. Exits `1` if there are none. |
| `--token NAME` | `versions` | The version token's name (default `version`). |
| `--to PLATFORM` | `translate` | `windows`, `linux` or `darwin` (default: this machine). |
| `--verbose` | all | Show the library's debug log and full tracebacks on errors. |
| `--version` | | Print the version and exit. |

Results are the only thing printed to **stdout**, so they can be used directly in scripts, for example
`NEWEST=$(conflux-resolve versions --latest ...)`. Errors go to **stderr** and the exit code is `1`. That includes a
`parse` or `find` with no match.

> Put `--path` before or after `--templates`, either works. Quote a `--data` value that contains spaces
> (`--data "root=/r shot=A"`) so that it arrives as one argument.

## API reference

### `PathResolver(loader, strict=True, logger=None, roots=None)`

| Member | Purpose |
|---|---|
| `resolve(template, context, create=None)` | Build a path. |
| `parse(template, path)` | Read the context out of a path built with a template. |
| `find_template(path)` / `find_templates(path)` | Which template(s) a path belongs to, most specific first. |
| `find_versions(template, context, token="version")` | Existing versions on disk, newest first. |
| `translate(path, to=None)` | Rewrite a path for another platform (needs `roots`). |
| `ensure_dirs(path)` | Create a path's parent folder. |
| `resolve_from_dict(pattern, context)` | Resolve a raw pattern. |
| `hooks` | The `HookManager`. |

### `TemplateLoader(template_files=None, template_file=None, logger=None)`

| Member | Purpose |
|---|---|
| `get(name)` | The resolved `Template`, or `TemplateNotFoundError`. |
| `all()` | Every template, by name. |
| `add_template_file(path)` | Load another file. |
| `add_template_files_from_directory(dir)` | Load every `.yaml` file in a folder. |

### `Template`

`name`, `pattern`, `defaults`, `schema`, `tags`, `metadata`, `tokens` (the token names in the pattern),
`path_tokens`; and `describe()`, `choices(token)`, `match(path)`, `apply_defaults(context)`, `validate_context(context)`,
`check_values(context)` and `apply_schema(context)`.

### `RootMap(roots, platform=None)`

`RootMap.from_file(path)`, `names()`, `local(name, platform=None)`, `resolve_name(value)`,
`translate(path, to=None)`, `to_logical(path)`, `exact_name(value)`.

### `HookManager`

`register(phase, name, func)`, `unregister(phase, name, func)`, `run_before`, `run_after`, `load_from_dict(data)`,
`clear_hooks()`, `list_hooks()`.

### Other

- `Context` (`conflux_path_resolver/context.py`) is a small dictionary wrapper with dot-notation access (`ctx.get("shot.name")`).
  The resolver itself works on plain dictionaries and does not use it.
- `conflux_path_resolver.resolver_utils` holds the helpers (`extract_tokens`, `expand_wildcards`, `pad_frame`, and so on).

## Errors

All exceptions live in `conflux_path_resolver/exceptions.py` and are importable from `conflux_path_resolver`.

| Exception | Raised when |
|---|---|
| `TemplateNotFoundError` | A template name, template file or parent template does not exist. |
| `InvalidTemplateError` | A template has no pattern, a malformed pattern, an invalid schema, or circular inheritance. |
| `ContextValidationError` | In strict mode, tokens are missing from the context. |
| `SchemaValidationError` | (subclass of `ContextValidationError`) Values break the template's schema. |
| `UnsafeContextValueError` | (subclass of `ContextValidationError`) A value contains `..`, a null byte, or a separator where none is allowed. |
| `ResolveError` | A token is missing in non-strict mode, or a wildcard pattern matches nothing. |
| `UnsetEnvironmentVariableError` | (subclass of `ResolveError`) A pattern uses an environment variable that is not set. |
| `ParseError` | (subclass of `ResolveError`) A path does not match the template, or matches no template. |
| `HookExecutionError` | A before- or after-hook raised. The original error is the `__cause__`. |
| `RootMapError` | A roots configuration is invalid, a root is unknown or not mounted on the platform, or a path cannot be translated. |

## Shipped templates

[`templates/`](https://github.com/PixelEmpire/ConfluxPathResolver/tree/main/templates) is a working starting point for a shot and asset pipeline:

| File | Contents |
|---|---|
| `base.yaml` | `base`: `{root}/{project}`, with the `project` and `version` rules. |
| `assets.yaml` | `asset_base`, `asset_workfile`, `asset_publish`. |
| `shots.yaml` | `sequence_base`, `shot_base`, `shot_workfile`, `shot_publish`, `review_mov`, `render_frames`. |
| `pipeline_template.yaml` | All of the above plus `cache_publish`, as one standalone file. |
| `roots.yaml` | An example [roots file](#roots-and-platforms) (not a template file): named storage roots with a path per platform. |

Load `base.yaml`, `assets.yaml` and `shots.yaml` together, or `pipeline_template.yaml` alone. `roots.yaml` is loaded
separately with `RootMap.from_file`, and is optional: the templates' default root is a literal path
(`/mnt/projects`), so they work with or without it. Pass a root *name* such as `"projects"` as `root` to use it.

By default sequences look like `SQ001`, shots like `SH010`, and `frame` is a number or a `####` placeholder.
Shared rules sit on the base templates and each template adds its own `ext` list. Adjust the `schema:` blocks to your
studio's conventions.

**Versions are zero-padded strings.** The pattern uses a plain `v{version}`, the default is `"001"`, and the rule on
`base` is `version: {regex: '\d{3,}'}` (at least three digits). So you pass `"004"`, `"012"` or `"1000"`, and
`parse()` gives the same string back. A bare `4` or `"4"` is rejected rather than quietly padded, which keeps every
file name on the same convention. To change it, edit that one rule: `'\d{4}'` for `v0001`, or
`'\d{3}[a-z]?'` to allow a suffix such as `v004b`.

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `ContextValidationError: missing context keys: ['root']` | Strict mode and no value or default for `root`. Pass it, or add `defaults: {root: ...}` to the template or its parent. |
| `UnsafeContextValueError: 'shot' contains a path separator` | A value has `/` or `\`. Fix the value, or if the token is meant to hold a sub-path add it to the template's `path_tokens`. |
| `SchemaValidationError` | A value broke a rule. The message lists each one with the offending value. |
| `SchemaValidationError: 'version' must match '\d{3,}' (got '4')` | The shipped templates want zero-padded versions: pass `"004"`, not `4` (see [Shipped templates](#shipped-templates)). |
| `ResolveError: No matches found for wildcard path` | The pattern contains a wildcard and nothing on disk matches it. |
| `ParseError` on a path you expect to match | The path differs from the pattern, a value breaks the schema, or the version has a different width than the `:03` spec expects. |
| `version` parses as `4` but resolves as `v4` | A `type: int` token without a format spec. Use `{version:03}`. |
| `RootMapError: Root 'x' has no path configured for darwin` | That root has no entry for the current platform in the roots file. |
| `UnsetEnvironmentVariableError: Environment variable(s) not set: STUDIO_ROOT` | The pattern uses `$STUDIO_ROOT` and the process resolving it does not have that variable. Set it, or see [Environment variables](#environment-variables) for other ways to supply a root. |
| `DeprecationWarning: auto_create_folders` | Use `resolve(..., create=True)` or `ensure_dirs(path)`. |
| Noisy `DEBUG` log output | Pass your own logger: `PathResolver(loader, logger=logging.getLogger("mine"))`, and the same to `TemplateLoader`. |

## Project layout

```plaintext
ConfluxPathResolver/
├── conflux_path_resolver/   # The installable package
│   ├── __init__.py          # Public API and __version__
│   ├── __main__.py          # python -m conflux_path_resolver
│   ├── cli.py               # Command line interface (conflux-resolve and its subcommands)
│   ├── resolver.py          # PathResolver: resolve, parse, find, translate
│   ├── template_loader.py   # TemplateLoader: reads YAML, resolves inheritance
│   ├── template.py          # Template: pattern, defaults, validation, matching
│   ├── schema.py            # TokenSchema: per-token rules
│   ├── roots.py             # RootMap: named roots and platform translation
│   ├── hooks.py             # HookManager
│   ├── resolver_utils.py    # Token, wildcard, environment and safety helpers
│   ├── context.py           # Context: dot-notation dictionary wrapper
│   └── exceptions.py        # All exception classes
├── templates/               # Shipped example templates and an example roots file
├── examples/run_resolver.py # Runnable example
├── tests/                   # Test suite
├── pyproject.toml           # Packaging and pytest configuration
├── requirements.txt         # Runtime dependencies
├── requirements-dev.txt     # Runtime and test dependencies
└── .github/workflows/ci.yml # Tests on Linux and Windows
```

## Testing

```bash
pip install -e ".[test]"
pytest
```

The suite covers template loading and inheritance, resolution against the shipped templates, schemas, safety rules,
roots and translation, parsing, wildcards and environment variables, version discovery, hooks and the command line.
CI runs it on Linux and Windows for Python 3.9 to 3.13.

## Contributing and license

Contributions are welcome. Please fork the repository and open a pull request, and see
[CONTRIBUTING.md](https://github.com/PixelEmpire/ConfluxPathResolver/blob/main/CONTRIBUTING.md) for the guidelines. Bug reports and feature requests go in the issue tracker.

Released under the MIT License. See [LICENSE](https://github.com/PixelEmpire/ConfluxPathResolver/blob/main/LICENSE).
