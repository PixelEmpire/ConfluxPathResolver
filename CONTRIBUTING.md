<h1 align="center">Contributing to ConfluxPathResolver</h1>

<p align="center">
  Thank you for considering a contribution. This page covers how to set up the project,<br>
  what a good change looks like, and how to get it merged.
</p>

---

## Contents

1. [Getting started](#getting-started)
2. [Making a change](#making-a-change)
3. [Project conventions](#project-conventions)
4. [Pull request checklist](#pull-request-checklist)
5. [Reporting issues](#reporting-issues)
6. [License](#license)

---

## Getting started

Fork the repository on GitHub, then clone your fork and install the project with its test dependencies:

```bash
git clone https://github.com/your-username/ConfluxPathResolver.git
cd ConfluxPathResolver
pip install -e ".[test]"
```

Run the test suite to confirm everything works before you change anything:

```bash
pytest
```

The project needs Python 3.9 or newer. CI runs the tests on Linux and Windows for Python 3.9 to 3.13, so avoid
anything that only works on one platform. The [README](README.md) explains how the library works, and the
[project layout](README.md#project-layout) shows where each part lives.

## Making a change

1. **Create a branch** for your work:
   ```bash
   git checkout -b feature/your-feature-name
   ```
2. **Make your changes**, following the [conventions](#project-conventions) below.
3. **Write or update tests** for new features and bug fixes.
4. **Run the tests** and make sure they pass:
   ```bash
   pytest
   ```
5. **Commit** with a clear, descriptive message:
   ```bash
   git add .
   git commit -m "Add feature: your-feature-name"
   ```
6. **Push** the branch to your fork:
   ```bash
   git push origin feature/your-feature-name
   ```
7. **Open a pull request** on GitHub. Describe what changed and why, and link any related issues.
8. **Respond to review.** The maintainers may ask for changes. Please reply to their comments and push updates to the
   same branch.

## Project conventions

| Area | Convention |
|---|---|
| **Code style** | Follow the style already used in the project and PEP 8. |
| **Docstrings** | Document public classes, methods and modules. The project uses the `:param name:` / `:return:` / `:raises:` style. |
| **Tests** | Use pytest. Put tests in `tests/test_*.py`, and reuse the fixtures in `tests/conftest.py` (`write_templates`, `make_resolver`) to build templates from YAML text. Cover both the success path and the error path. |
| **Errors** | Raise the specific exceptions from `conflux_path_resolver/exceptions.py` rather than a bare `Exception`, and add a test for each one. |
| **Documentation** | The README is the reference documentation. If your change alters behaviour, update the matching section, and check that any example you add actually runs. |
| **Dependencies** | The library depends only on PyYAML. Please discuss any new runtime dependency in an issue first. |

## Pull request checklist

Before you submit, make sure that:

- [ ] The change is covered by tests, and `pytest` passes locally.
- [ ] The code follows the project's style and public APIs have docstrings.
- [ ] The README is updated if behaviour or usage changed.
- [ ] The pull request description explains the change and links related issues.

## Reporting issues

If you find a bug or want to suggest a feature, please open an issue in the repository. Include as much detail as you
can:

- The steps to reproduce the problem
- The behavior you expected
- The behavior you actually saw
- Logs, tracebacks or screenshots, if they help
- Your Python version and operating system

## License

By contributing to this project, you agree that your contributions will be licensed under the same license as the
project: the MIT License. See [LICENSE](LICENSE).

---

Thank you for contributing!
