# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

Software engineers who use AI coding agents (such as Claude Code, Codex, Cursor, and similar harnesses) and want reliable, repeatable file edits without changing their current harness or workflow.

## Product Purpose

**Aaah** (**AAAH as a Harness**) is an agent harness powered by Ansible automation. It replaces ad-hoc inline editing scripts with one planned, pre-validated, idempotent Ansible JSONL task batch per chore.

Success on this website means a visitor understands why Aaah works with their existing harness in seconds, installs it with `pip install aaah`, and hooks their repository with `aaah --init`.

## Positioning

Aaah does not ask teams to replace their coding agent or learn a custom patch format. You keep your current harness and workflows untouched, add a few lines to `AGENTS.md`, and let frontier models write Ansible tasks they are already trained on — gaining idempotency, pre-write syntax checks, single-batch execution, fewer round trips, and `aaah undo`.

## Operating Context

- Installed once with `pip install aaah` (PyPI: `https://pypi.org/project/aaah/`).
- Hooked into any repository with `aaah --init` via `AGENTS.md`.
- Runs real `ansible-core` in-process with built-in roles (`aider_edit`, `text_replace`, `ast_refactor`, `ast_restructure`) across Python, Go, and JS/TS, plus standard Ansible modules (`copy`, `file`, etc.).
- Hosted as a static Hugo website (`gh-pages` branch, `https://muayyad-alsadi.github.io/aaah/`).

## Capabilities and Constraints

- Static site with zero backend dependencies, zero cookies, zero `localStorage`/`sessionStorage`, and zero analytics or tracking scripts.
- Supports light mode and dark mode, defaulting to system preference (`prefers-color-scheme`).
- Copy is written in ASD-STE100 Simplified Technical English: short, clear sentences for global readers.
- Source repository: `https://github.com/muayyad-alsadi/aaah`.

## Brand Commitments

- **Name:** `Aaah` — recursive acronym for **AAAH as a Harness**.
- **Logo:** Uppercase `A`, two stacked lowercase `a`s (one on top of the other), and lowercase `h` inside a cyan curly-brace speech bubble (`aaah-logo.jpg`, with transparent light/dark PNGs in `assets/images/logo.png` and `assets/images/logo-dark.png`).
- **Voice:** Direct, technical, and honest. Explain what the tool does without hype.

## Evidence on Hand

- Real CLI workflows, JSONL batch examples, and feature facts from the `aaah` repository README.
- Linked research background on bash-first agent harnesses (Microsoft Research, CMU, Google DeepMind) in the `aaah` repo README.
- Official brand artwork: `aaah-logo.jpg`, `assets/images/logo.png`, `assets/images/logo-dark.png`, `assets/images/favicon.png`, `assets/images/og-image.png`.
- **Do not fabricate:** No invented benchmarks, user counts, customer logos, or testimonials.

## Product Principles

- **Keep the user's harness untouched:** Aaah is a drop-in layer via `AGENTS.md`, never a replacement IDE or agent lock-in.
- **Use what models already know:** Build on real Ansible tasks instead of inventing fragile custom tool schemas.
- **Safety before speed, speed through batching:** Pre-validate in memory, commit cleanly, verify automatically, and support instant `aaah undo`.
- **Honest evidence only:** Show real commands, real outputs, and verified capabilities.

## Accessibility & Inclusion

- Readable contrast in both light and dark modes (WCAG AA body contrast).
- Clear keyboard focus indicators and semantic HTML structure.
- Plain, short English sentences (ASD-STE100) for readers who use English as a second language.
