---
# Hero well
hero:
  title: "AAAH as a Harness"
  subtitle: "An agent harness powered by Ansible automation. Edits are batched in one round trip. Reliable, idempotent, verifiable."
  note: "100% of Aaah was written by Aaah itself."

# Banner (intro + terminal section)
banner:
  title: "Keep your harness. Upgrade how agents edit."
  content: "Keep your current harness and workflows untouched. Hook it with a couple of lines in `AGENTS.md`, and let agents write Ansible tasks they already know."
  button:
    enable: true
    label: "Quick Start"
    link: "#quick-start"
  secondary_button:
    enable: true
    label: "Join Discussions"
    link: "https://github.com/muayyad-alsadi/aaah/discussions/"

# Benefits
benefits:
  title: "Why Aaah?"
  subtitle: "Agents are already trained on writing Ansible. You just ask for it — and you win reliability on every edit."
  items:
    - title: "Keep your current harness"
      description: "Do not replace your coding agent, IDE, or workflow. Hook `aaah` in with a couple of lines in `AGENTS.md`."
    - title: "Idempotent by default"
      description: "Run the same task list twice and get the same state. Every batch is verified automatically before you move on."
    - title: "Instant undo"
      description: "Made a mistake? Run `aaah undo` to restore the last batch cleanly without digging through git stashes."
    - title: "Pre-write verification"
      description: "Edits are syntax-checked and matched in memory first. If one chunk fails, zero files are half-written."
    - title: "Single-batch execution"
      description: "Create, edit, refactor, and delete files in one planned JSONL batch. Fewer tool calls, fewer round trips."
    - title: "Zero custom training"
      description: "Frontier models already know Ansible modules. No custom patch format to teach or debug."

# Bootstrapped by Aaah
bootstrap:
  title: "100% written by Aaah itself"
  content: "Aaah was bootstrapped from a tiny wrapper script that called `ansible-playbook /dev/stdin` using standard `lineinfile` and `blockinfile` tasks."
  detail: "From that first wrapper, Aaah built its own in-process engine, `aider_edit`, `text_replace`, AST refactoring roles for Python, Go, and TypeScript, automatic `--check` verification, and `aaah undo`."

# Quick Start
quickstart:
  title: "Up and running in two commands"
  subtitle: "Install once, hook your repository, and let your agent run planned Ansible batches."
  steps:
    - title: "Install Aaah"
      description: "Install the package from PyPI with Python."
      command: "pip install aaah"
    - title: "Hook your repo"
      description: "Auto-detect languages with `aaah --init`, or pick them explicitly (`aaah --init python`, `golang`, `typescript`)."
      command: "aaah --init"
    - title: "Let agents write Ansible"
      description: "Your agent sends one idempotent JSONL batch per task, with automatic `--check` verification and `aaah undo`."
      command: "aaah <<'JSONL'"
      copyable: false

# Real-World Evaluation
evaluation:
  title: "Real-world evaluation"
  subtitle: "Audited on real multi-file feature goals in Py2Apk — zero built-in edit calls, atomic rollbacks, and far fewer round trips."
  discussion_label: "Read Effectiveness Discussion (#2)"
  discussion_url: "https://github.com/muayyad-alsadi/aaah/discussions/2"
  all_discussions_label: "All GitHub Discussions"
  all_discussions_url: "https://github.com/muayyad-alsadi/aaah/discussions/"
  cases:
    - title: "Adding `urlopen` to Py2Apk"
      pr_label: "Py2Apk PR #7"
      pr_url: "https://github.com/muayyad-alsadi/py2apk/pull/7"
      summary: "Clear net positive: bundled multi-file phases into single atomic calls, saved ~15–20 tool round-trips, and rejected a lazy mid-line edit that would have silently corrupted `docs/covered.md`."
      rows:
        - metric: "Edit calls"
          aaah: "10 calls (15 files)"
          baseline: "~25–30 separate calls"
        - metric: "First-try success"
          aaah: "8 / 10 ok"
          baseline: "Per-file; partial state on error"
        - metric: "Failed batches"
          aaah: "2 atomic rollbacks (0 partial writes)"
          baseline: "Silent mid-line splice risk"
        - metric: "Pre-write checks"
          aaah: "Auto .py / .json syntax check"
          baseline: "None until lint or tests run"
    - title: "Adding `async/await` to Py2Apk"
      pr_label: "Py2Apk PR #8"
      pr_url: "https://github.com/muayyad-alsadi/py2apk/pull/8"
      summary: "~6k lines edited across 89 files and 515 total tool calls. Only 78 calls were `aaah` edits, with 3 observed atomic rollbacks preventing partial tree corruption."
      rows:
        - metric: "Edit-related calls"
          aaah: "78 shell calls"
          baseline: "361–415 estimated calls"
        - metric: "Share of all tool calls"
          aaah: "15.1% (78 / 515)"
          baseline: "45.2%–48.7% (of 798–852)"
        - metric: "Estimated round trips"
          aaah: "303"
          baseline: "~330–425 likely"
        - metric: "Edit batch failures"
          aaah: "4 / 78 (5.1%, atomic rollback)"
          baseline: "No multi-file transaction"

# How It Works
highlights:
  - title: "Built on Ansible, tuned for code"
    content: "Aaah runs real `ansible-core` with built-in roles for source code edits and AST refactors."
    bulletpoints:
      - "`aider_edit` for clean multi-line `SEARCH/REPLACE` edits with zero JSON escaping."
      - "`text_replace` for exact substring updates with pre-write syntax checks."
      - "`ast_refactor` and `ast_restructure` for deterministic Python, Go, and JS/TS refactors."
  - title: "Fast recovery, minimal tokens"
    content: "Happy runs print one short summary line. Failures give the exact next step and save state outside your repo."
    bulletpoints:
      - "One-line output on success: `changed N, ok N, skipped 0, failed 0`."
      - "Resume failed batches from the failed task with `aaah --retry --from-failed`."
      - "Revert the latest batch in one command with `aaah undo`."

# FAQ (used for both visible FAQ and Schema.org FAQPage JSON-LD)
faq:
  title: "Frequently asked questions"
  subtitle: "Direct answers for engineers and coding agents evaluating Aaah."
  items:
    - question: "What is Aaah (AAAH as a Harness)?"
      answer: "Aaah is a recursive acronym for **AAAH as a Harness**. It is an agent harness powered by Ansible automation that replaces ad-hoc inline editing scripts with planned, pre-validated, idempotent JSONL task batches."
      answer_plain: "Aaah is a recursive acronym for AAAH as a Harness. It is an agent harness powered by Ansible automation that replaces ad-hoc inline editing scripts with planned, pre-validated, idempotent JSONL task batches."
    - question: "Do I need to replace Claude Code, Codex, Cursor, or my current agent harness?"
      answer: "No. You keep your current harness and workflows untouched. Install with `pip install aaah` and run `aaah --init` to add a short section to `AGENTS.md`."
      answer_plain: "No. You keep your current harness and workflows untouched. Install with pip install aaah and run aaah --init to add a short section to AGENTS.md."
    - question: "Is this approach backed by research?"
      answer: "Yes. Multiple independent teams have shown that giving coding agents a lean bash-first interface outperforms bloated custom toolboxes: [Freehand: The Bitter Lesson Comes to Agent Harnesses](https://arxiv.org/html/2612.02442v1) (Microsoft Research), [Is Bash All You Need?](https://arxiv.org/html/2609.11999v1) (Microsoft & CMU), and [I deleted 90% of my harness (And It Got Better)](https://www.youtube.com/watch?v=AnUH-wLTizU) (Philipp Schmid, Google DeepMind)."
      answer_plain: "Yes. Multiple independent teams have shown that giving coding agents a lean bash-first interface outperforms bloated custom toolboxes: Freehand: The Bitter Lesson Comes to Agent Harnesses (Microsoft Research, https://arxiv.org/html/2612.02442v1), Is Bash All You Need? (Microsoft and CMU, https://arxiv.org/html/2609.11999v1), and I deleted 90% of my harness (And It Got Better) by Philipp Schmid at Google DeepMind (https://www.youtube.com/watch?v=AnUH-wLTizU)."
    - question: "Do I need to learn how to write Ansible playbooks?"
      answer: "No. `aaah` is built for coding agents, not for you to hand-write playbooks. Frontier models already know Ansible tasks, so your agent writes the JSONL batches automatically while you review normal git diffs."
      answer_plain: "No. aaah is built for coding agents, not for you to hand-write playbooks. Frontier models already know Ansible tasks, so your agent writes the JSONL batches automatically while you review normal git diffs."
    - question: "Do I need root access or sudo to run pip install aaah?"
      answer: "No. User-level installation works cleanly without `sudo`. Outside a virtual environment, `pip` auto-detects `--user`; inside one, it installs into your active environment."
      answer_plain: "No. User-level installation works cleanly without sudo. Outside a virtual environment, pip auto-detects --user; inside one, it installs into your active environment."
    - question: "What does pip install aaah change on my system?"
      answer: "It installs the `aaah` CLI into your user `PATH` (typically `~/.local/bin/aaah`) alongside its Python package. It adds no agent skill bloat, installs no hooks, and never runs the CLI automatically."
      answer_plain: "It installs the aaah CLI into your user PATH (typically ~/.local/bin/aaah) alongside its Python package. It adds no agent skill bloat, installs no hooks, and never runs the CLI automatically."
    - question: "What happens when I run aaah --init in my repository?"
      answer: "It adds one isolated `aaah` section to your `AGENTS.md` (and creates `docs/agents/ansible.md` for reference). Nothing is committed automatically — review the changes with `git diff` and commit them when ready."
      answer_plain: "It adds one isolated aaah section to your AGENTS.md (and creates docs/agents/ansible.md for reference). Nothing is committed automatically: review the changes with git diff and commit them when ready."
    - question: "What happens if I run aaah --init twice in the same repository?"
      answer: "`aaah --init` is idempotent. Running it again updates the existing `aaah` section in `AGENTS.md` in place to the latest template. The section will never appear twice, and the rest of your `AGENTS.md` stays untouched."
      answer_plain: "aaah --init is idempotent. Running it again updates the existing aaah section in AGENTS.md in place to the latest template. The section will never appear twice, and the rest of your AGENTS.md stays untouched."
    - question: "What is inside the aaah section added to AGENTS.md?"
      answer: "It introduces your coding agent to the short `aaah` workflow: our built-in code roles (`aider_edit`, `text_replace`, `ast_refactor`, and `ast_restructure`), recovery commands (`aaah --retry --from-failed` and `aaah undo`), and a compact one-batch JSONL example showing how to combine edits in a single call."
      answer_plain: "It introduces your coding agent to the short aaah workflow: the built-in code roles (aider_edit, text_replace, ast_refactor, and ast_restructure), recovery commands (aaah --retry --from-failed and aaah undo), and a compact one-batch JSONL example showing how to combine edits in a single call."
    - question: "Why not use lineinfile, blockinfile, ansible.builtin.replace, or ansible.posix.patch?"
      answer: "We ran multiple evaluations against stock Ansible text modules. Each one carries painful failure modes for source code edits — regex escaping traps, duplicate matches, unified-diff line-count errors, and partial writes. See the full breakdown in [docs/traps.md](https://github.com/muayyad-alsadi/aaah/blob/main/docs/traps.md)."
      answer_plain: "We ran multiple evaluations against stock Ansible text modules. Each one carries painful failure modes for source code edits, including regex escaping traps, duplicate matches, unified-diff line-count errors, and partial writes. See the full breakdown at https://github.com/muayyad-alsadi/aaah/blob/main/docs/traps.md."
    - question: "Why include ast_refactor instead of letting the agent edit references directly?"
      answer: "Deterministic refactors should never rely on an LLM's best guess. `ast_refactor` uses real language tooling (`rope` for Python, `gopls` for Go, `typescript` for JS/TS) so renames, moves, and signature changes update every reference in scope reliably."
      answer_plain: "Deterministic refactors should never rely on an LLM's best guess. ast_refactor uses real language tooling (rope for Python, gopls for Go, and typescript for JS/TS) so renames, moves, and signature changes update every reference in scope reliably."
    - question: "How do I update Aaah to the latest version?"
      answer: "Run `pip install --upgrade --no-cache-dir aaah`, then re-run `aaah --init` in your repository to update the `AGENTS.md` section to the latest template."
      answer_plain: "Run pip install --upgrade --no-cache-dir aaah, then re-run aaah --init in your repository to update the AGENTS.md section to the latest template."
    - question: "How do I install and initialize Aaah for Python, Go, or TypeScript?"
      answer: "Run `pip install aaah`, then run `aaah --init` in your repository root. It auto-detects languages by source file count, or you can pass explicit targets such as `aaah --init python`, `aaah --init golang`, `aaah --init typescript`, `aaah --init python,ts`, or `aaah --init no-ast`."
      answer_plain: "Run pip install aaah, then run aaah --init in your repository root. It auto-detects languages by source file count, or you can pass explicit targets such as aaah --init python, aaah --init golang, aaah --init typescript, aaah --init python,ts, or aaah --init no-ast."
    - question: "Was Aaah really written by Aaah itself?"
      answer: "Yes — **100% written by Aaah**. It was bootstrapped with a small wrapper script that called `ansible-playbook /dev/stdin` using `lineinfile` and `blockinfile`, and then used itself to build its entire codebase."
      answer_plain: "Yes, 100% written by Aaah. It was bootstrapped with a small wrapper script that called ansible-playbook /dev/stdin using lineinfile and blockinfile, and then used itself to build its entire codebase."
    - question: "Why not just call ansible-playbook /dev/stdin directly?"
      answer: "Stock `ansible-playbook /dev/stdin` breaks relative paths (`playbook_dir` becomes `/dev`), burns tokens on verbose play banners, loses stdin on retries, requires YAML escaping headers, and has no pre-write code syntax checks or `aaah undo` ring. Aaah fixes all of these in-process."
      answer_plain: "Stock ansible-playbook /dev/stdin breaks relative paths because playbook_dir becomes /dev, burns tokens on verbose play banners, loses stdin on retries, requires YAML escaping headers, and has no pre-write code syntax checks or aaah undo ring. Aaah fixes all of these in-process."
    - question: "How effective is Aaah on real projects?"
      answer: "In real-world audits on Py2Apk (shared in [Discussion #2](https://github.com/muayyad-alsadi/aaah/discussions/2)), adding `urlopen` took 10 `aaah` calls across 15 files instead of ~25–30 built-in edits, and adding `async/await` (~6k lines across 89 files) took 78 `aaah` calls (15.1% of tool calls) versus an estimated 361–415 built-in edit calls."
      answer_plain: "In real-world audits on Py2Apk (shared in GitHub Discussion #2), adding urlopen took 10 aaah calls across 15 files instead of roughly 25 to 30 built-in edits, and adding async/await (around 6k lines across 89 files) took 78 aaah calls (15.1% of tool calls) versus an estimated 361 to 415 built-in edit calls."
    - question: "Where can I ask questions or share evaluation results?"
      answer: "Join the community in [GitHub Discussions](https://github.com/muayyad-alsadi/aaah/discussions/) or read the real-world effectiveness thread in [Discussion #2](https://github.com/muayyad-alsadi/aaah/discussions/2)."
      answer_plain: "Join the community in GitHub Discussions at https://github.com/muayyad-alsadi/aaah/discussions/ or read the real-world effectiveness thread at https://github.com/muayyad-alsadi/aaah/discussions/2."
---
