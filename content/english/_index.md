---
# Banner
banner:
  title: "Keep your harness. Upgrade how agents edit."
  content: "**Aaah** (**AAAH as a Harness**) is an agent harness powered by Ansible automation. Keep your current harness and workflows untouched. Hook it with a couple of lines in `AGENTS.md`, and let agents write Ansible tasks they already know."
  button:
    enable: true
    label: "Quick Start"
    link: "/#quick-start"
  secondary_button:
    enable: true
    label: "View on GitHub"
    link: "https://github.com/muayyad-alsadi/aaah"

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

# Quick Start
quickstart:
  title: "Up and running in two commands"
  subtitle: "Install once, hook your repository, and let your agent run planned Ansible batches."
  steps:
    - title: "Install Aaah"
      description: "Install the package from PyPI with Python."
      command: "pip install aaah"
    - title: "Hook your repo"
      description: "Add the short Aaah instructions to `AGENTS.md` without changing your existing harness."
      command: "aaah --init"
    - title: "Let agents write Ansible"
      description: "Your agent sends one idempotent JSONL batch per task, with automatic `--check` verification and `aaah undo`."
      command: "aaah <<'JSONL'"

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
---
