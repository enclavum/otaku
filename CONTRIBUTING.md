# Contributing to otaku

Thanks for your interest in otaku: bug reports, fixes and ideas are all welcome.

At this stage of the project, though, until the core features have fully settled, I'd like to add
new features or update existing ones myself. Feel free to request them in issues.

## Development setup

With the repo cloned, create a virtual environment with Python 3.11+ — whichever kind you like —
activate it, and install otaku with its development tools:

```bash
pip install -e . --group dev
```

## Before opening a PR

Run the whole safety net — lint, strict typing, unit tests, and the scenario suite:

```bash
make lint typecheck tests scenarios
```

There are two suites, with a deliberate division of labor:

- **Unit tests** (`tests/`, `make tests`) exist ONLY for pure functions — no disk, network,
  database, or terminal. They are written from a module's documented contract, never by reading
  its code, and the tree mirrors the package: `tests/context/test_assembler.py` covers
  `otaku/context/assembler.py`. The one declared exception is
  `tests/test_architecture.py`, whose subject is the source tree itself — it holds the
  package layout, so an import that crosses a layer fails the suite.
- **Scenario tests** (`scenarios/`, `make scenarios`) play user stories against the real
  application: the real launch composition over a throwaway state dir, a scripted
  OpenAI-compatible server as the model, prompt_toolkit screens driven by real keystrokes, and a
  few journeys running the actual binary in a pty. Deterministic and offline. Two markers name
  the slow ends: the `live` smokes (`scenarios/live/`, one module per provider) talk to real
  providers and each skips itself when its server or API key is absent —
  `scripts/live-providers.sh` launches the local engines; the `cli` ones (`scenarios/cli/`)
  drive the real binary in a subprocess or a pty, which costs seconds per test. The fast offline
  suite is `-m "not live and not cli"`.

A behavior change comes with the scenario that proves it — red first against the unfixed code
where practical. No test may touch your real home directory, keychain, or network.

## Style

- Ruff owns formatting and lint (line length 100) — let it do the work; `mypy` runs strict.
- Keep dependencies minimal: prefer the standard library; a new runtime dependency needs a real
  justification.
- Match the surrounding code: full type hints, small focused modules, module docstrings that say
  what the module owns.

## Reporting bugs and requesting features

Open an issue describing what you ran, what you expected, and what happened — including your
provider (Ollama, oMLX, LM Studio, llama.cpp, KoboldCpp, OpenRouter, NanoGPT) and the model. For
security issues, see [SECURITY.md](SECURITY.md) instead of the public tracker.

## License

By contributing, you agree that your contributions are licensed under the project's
[AGPL-3.0-only license](LICENSE).
