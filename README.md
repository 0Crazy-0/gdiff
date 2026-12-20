# gdiff

> **A tiny, 100% local, and free CLI that bridges your git history and any LLM: generate conventional commit messages from your staged changes, or revisit past commits to review or rewrite them.**

---

[![Windows: PowerShell / Git Bash](https://img.shields.io/badge/Windows-PowerShell%20%2F%20Git%20Bash-0078D6.svg?logo=data:image/svg+xml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHZpZXdCb3g9IjAgMCA4OCA4OCIgZmlsbD0iI2ZmZmZmZiI+PHBhdGggZD0iTTAgMTIuNDAybDM1LjY4Ny00Ljg3LjAxNiAzNC40MjMtMzUuNjcuMjAyem0zNS42NyAzMy41MjlsLjAyOCAzNC40NTNMLjAyOCA3NS40OC4wMjYgNDUuN3pNMzkuOTggNi44NzdMODcuMzE0IDB2NDEuNTI3bC00Ny4zMzQuMzc2em00Ny4zMzQgMzkuNDE2bC0uMDE0IDQxLjMxLTQ3LjMzNC02LjY3OC0uMDY2LTM0Ljd6Ii8+PC9zdmc+Cg==)](#windows-installation)
[![Debian: APT](https://img.shields.io/badge/Debian-APT-A81D33.svg?logo=debian&logoColor=white)](#debian)
[![Fedora: COPR](https://img.shields.io/badge/Fedora-COPR-51A2DA.svg?logo=fedora&logoColor=white)](#fedora)
[![Arch Linux: AUR](https://img.shields.io/badge/Arch_Linux-AUR-1793D1.svg?logo=archlinux&logoColor=white)](#arch)
[![Linux: Any Distro](https://img.shields.io/badge/Linux-Any_Distro-FCC624.svg?logo=linux&logoColor=black)](#linux--macos)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Python: 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB.svg?logo=python&logoColor=white)](https://www.python.org/)
[![Local: No API Key Required](https://img.shields.io/badge/API--Key-Not%20Required-brightgreen.svg)](#)

Have you ever spent 10 minutes staring at a terminal, trying to figure out what to write in your commit message? Or needed to quickly re-read an old commit, or hand it to an LLM? `gdiff` is built to solve exactly that, without the bloated dependencies, paid API keys, or heavy local setups that other commit-helpers force upon you.

---

## What Can It Do?

`gdiff` has four modes. Pick the one that matches what you are looking at:

| Command | Reads | Output | Rule appended |
| :--- | :--- | :--- | :---: |
| `gdiff` | your staged changes | clipboard | yes |
| `gdiff -c [REF]` | the diff of a past commit | clipboard | yes |
| `gdiff -c [REF] -w` | the message and the diff of a past commit | clipboard | no |
| `gdiff message [REF]` | the message of a past commit | terminal | no |

Two modifiers tweak the diff output: `-p` prints instead of copying, and `-d` copies only the diff, without the rule. With `-c`, `-w` swaps the rule for the commit message of that commit, and `-i` adds its hash, author and date. You can also manage your global rule with `gdiff rule <path|init|reset>` and per-project rules with `gdiff project <create|list|path|reset|remove>`.

---

## The Philosophy Behind gdiff

Most AI commit assistants are overly complicated. They demand:
*   **Heavy environments**: Large `npm` installations, heavy dependency trees, and background runtime processes.
*   **Paid API Keys**: Subscriptions to proprietary models (which can get expensive).
*   **Opaque and Static Prompts**: Prompts hardcoded behind the scenes that output generic, dry commit descriptions that do not truly capture the essence or tone of your work.

`gdiff` takes a completely different, **human-centric, ultra-lightweight approach**:

1.  **No API Keys & Completely Free**: It doesn't connect directly to any API. It sends your diffs + prompt guidelines to your system clipboard, so you can paste them anywhere: **any web LLM interface** (Gemini, ChatGPT, Claude), your **IDE-integrated AI chat**, or **any agent CLI** (opencode, Claude Code, Codex, agy). You can also teach your agent to run `gdiff --print` on its own, so it reads your rule and writes the commit for you, for example right after finishing a feature or a refactor.
2.  **100% Customizable Prompts**: Your rules live in plain text files (`rule.txt`), both globally and per project. You can easily tweak the guidelines to fit the way you work: your team's conventions, each repository, or your personal style.
3.  **Your Whole History, Not Just What Is Staged**: Write a message for new changes, or grab the diff and message of any past commit to read it, review it, or hand it to an LLM.
4.  **Zero-Dependency & Cross-Platform**: Written in pure Python (3.10+) using only the standard library—no third-party packages required. Runs natively on **Linux**, **macOS**, and **Windows** with only `git` and a system clipboard tool.

---

## Quick Start

### 1. Installation

**Requirements:**
*   **Python 3.10+**
*   **Git**
*   On Linux: a clipboard utility (`wl-clipboard` for Wayland, or `xclip` / `xsel` for X11). macOS (`pbcopy`) and Windows (`clip.exe`) have built-in clipboard tools.

#### System Package Managers & Universal Installers

| OS / Distro | Package Manager | Install Command | Update Command |
| :--- | :--- | :--- | :--- |
| <a id="windows-installation"></a>**Windows** (PowerShell / Git Bash / MSYS2) | Universal script | Run in **PowerShell** (also for **Git Bash / MSYS2** users): `irm https://raw.githubusercontent.com/0Crazy-0/gdiff/main/windows-setup.ps1 \| iex` <br> or from **WSL**: `curl -fsSL https://raw.githubusercontent.com/0Crazy-0/gdiff/main/install.sh \| sh` | re-run the same command |
| <a id="debian"></a>**Debian / Ubuntu** | APT | `curl -fsSL https://raw.githubusercontent.com/0Crazy-0/gdiff/main/debian-setup.sh \| sudo bash` | `sudo apt update && sudo apt install gdiff` |
| <a id="fedora"></a>**Fedora** | COPR (DNF) | `sudo dnf copr enable crazy/gdiff && sudo dnf install gdiff` | `sudo dnf upgrade gdiff` |
| <a id="arch"></a>**Arch Linux** | AUR | `yay -S gdiff` <br> `paru -S gdiff` | `yay -S gdiff` <br> `paru -S gdiff` <br> (or simply `yay` / `paru`) |
| <a id="linux--macos"></a>**Linux / macOS** (any distro) | Universal script | `curl -fsSL https://raw.githubusercontent.com/0Crazy-0/gdiff/main/install.sh \| sh` <br> (**Windows** users: use the PowerShell command in the [Windows Installation](#windows-installation) row instead) | re-run the same command |

#### Python Package Managers

Install `gdiff` globally using your preferred Python tool manager:

```bash
# Using uv
uv tool install gdiff-cli

# Using pipx
pipx install gdiff-cli

# Using pip
pip install gdiff-cli
```

Or install directly from GitHub:

```bash
uv tool install git+https://github.com/0Crazy-0/gdiff.git
# or
pip install git+https://github.com/0Crazy-0/gdiff.git
```

<details>
<summary>Installing from a local clone (development)</summary>

```bash
git clone https://github.com/0Crazy-0/gdiff.git
cd gdiff

# Using uv (uv does not activate .venv, so prefix commands with "uv run")
uv sync
uv run gdiff --version

# Using pip
pip install -e .
gdiff --version
```

</details>

### 2. Prepare Your Changes
Stage the code changes you want to commit:
```bash
git add src/my-feature.js
```

### 3. Run gdiff
Execute the CLI tool in the root of your Git repository:
```bash
gdiff
```
*Output:*
```text
✓ Diff with default rule copied to clipboard
```
*(If the current repository has a project rule, it prints `✓ Diff with rule '<project>' copied to clipboard`. If you pass `-r` or use a custom user rule, it prints `✓ Diff with rule copied to clipboard`.)*

### 4. Ask the AI and Commit!
Paste the clipboard contents into any AI chat, copy the suggested message, and commit:
```bash
git commit -m "feat(core): add authentication gateway"
```
---

## How-To Guides (Recipes)

### How to Customize the Default Prompt Rule
Out of the box, `gdiff` uses its built-in conventional commits rule. To create your own editable copy in `~/.config/gdiff/rule.txt` (on Windows: `%APPDATA%\gdiff\rule.txt`):

```bash
gdiff rule init
```

Then open and edit the generated file:
```bash
nano ~/.config/gdiff/rule.txt
```

The next time you run `gdiff`, your customized prompt will automatically be appended.

*   Check which global rule file is active: `gdiff rule path`
*   Reset your rule back to the built-in default: `gdiff rule reset`

### How to Use a Different Rule per Project
If you work across repositories with different commit conventions, you can create a dedicated rule file for the current repo. `gdiff` automatically detects the project name from the main repository directory (worktree-aware, including bare repositories) and matches directory names with exact case on every OS.

```bash
gdiff project create
```

This creates `~/.config/gdiff/projects/<project>/rule.txt` (on Windows: `%APPDATA%\gdiff\projects\<project>\rule.txt`) from the built-in default rule without overwriting an existing one. Edit it with your project's guidelines, and the next time you run `gdiff` in that repository (or any of its worktrees), it will be used automatically instead of your global rule:

```text
✓ Diff with rule '<project>' copied to clipboard
```

Useful project rule commands:
*   List all projects with a custom rule (marks the current repository with `* ` if it has one): `gdiff project list`
*   Show the current project's rule file path: `gdiff project path`
*   Reset the current project's rule to the built-in default (asks for confirmation): `gdiff project reset`
*   Delete a project's rule directory (asks for confirmation, exact case match): `gdiff project remove <name>`

> **Note:** Project rules are stored inside your `gdiff` config directory, not inside the repository itself, so they never pollute `git status`.

### How to Use a One-off Rule
To use a custom `.txt` prompt file for a single execution:
```bash
gdiff --rule ./custom-rules.txt
# or
gdiff -r ./custom-rules.txt
```

### How to Print Output Without Copying
If you want to view the exact prompt content that would be copied to the clipboard, or if you want to pipe the prompt output directly to a local terminal command, use the `--print` flag:
```bash
gdiff --print
```

### How to Copy the Diff of an Existing Commit
If you want to copy or review the diff of a commit that has already been made instead of staged changes, use the `-c` or `--commit` flag with an optional position, commit hash, or ref:

```bash
# Copy the diff of the latest commit (HEAD)
gdiff -c

# Copy the diff of the second most recent commit (next in git log)
gdiff -c 2

# Copy the diff of a specific commit by hash
gdiff -c a1b2c3d

# Copy the diff of a specific ref or tag
gdiff -c v2.0.0

# Print the diff of a commit to stdout without the rule
gdiff -c 2 -d -p
```

> **Note on merge commits:** Numeric positions count in `git log` order, so every reachable commit counts, including merge commits and the commits of merged branches. Regardless of position, for merge commits `gdiff` generates the diff against the first parent (the target branch that received the merge), so the diff shows all the changes introduced by the merge as a whole. The same position semantics apply to `gdiff message`.

### How to Copy a Commit Together with Its Message
If you want an LLM to look at a commit you already made (the changes and the message you wrote for them), add `-w` or `--with-message` to `-c`. The message goes first and the diff right after it, in the same order as `git show`. The rule is not included, so what you ask the AI is up to you:

```bash
# Copy the message and the diff of the latest commit (HEAD)
gdiff -c -w

# Copy the message and the diff of the second most recent commit
gdiff -c 2 -w

# Add a header with hash, author and date above the message
gdiff -c a1b2c3d -w -i

# Print it to stdout instead of copying it
gdiff -c -w -p
```

> **Note:** `-w` requires `-c`, and in this mode `-i` requires `-w`. `-w` cannot be combined with `-r` or `-d`. Write the flags separately (`-c -w` or `-w -c`, not `-cw`), because `-c` would read the `w` as its value.

### How to View an Existing Commit Message
If you only need to recall the exact message of a past commit (to reuse it, review it, or fix a typo) instead of its diff, use the `message` subcommand. It accepts the same kind of reference as `--commit` (a position, commit hash, or ref) and prints the message to the terminal exactly as it was written:

```bash
# Print the message of the latest commit (HEAD)
gdiff message

# Print the message of the second most recent commit
gdiff message 2

# Print the message of a specific commit by hash or ref
gdiff message a1b2c3d
gdiff message v2.0.0

# Add a header with hash, author and date above the message
gdiff message 2 -i
```

*Output of `gdiff message -i`:*
```text
Commit: a1b2c3d4e5f6...
Short:  a1b2c3d
Author: Your Name <you@example.com>
Date:   Sat Nov 7 20:35:55 2026 -0500

feat(core): add authentication gateway
```

> **Note:** `gdiff message` prints to the terminal and never touches the clipboard or your rule file, so it skips rule resolution entirely. It cannot be combined with `-c`, `-r`, `-p`, `-d`, or `-w`.

---

## Reference

### Usage
```text
gdiff [flags]
gdiff <command> [args]
```

### Default Flags (`gdiff [flags]`)

| Flag | Long Option | Description |
| :--- | :--- | :--- |
| `-c [REF]` | `--commit [REF]` | Diff of a commit: position, hash or ref (default: `1` = latest commit `HEAD`). Positions count from the latest commit in `git log` order, including merge commits and the commits of merged branches. |
| `-r <file>` | `--rule <file>` | Path to a custom rule file (`.txt`) to append instead of the default. Cannot be combined with `-d` or `-w`. |
| `-p` | `--print` | Print the output directly to `stdout` instead of copying to the clipboard. |
| `-d` | `--diff-only` | Copy only the diff, without appending the rule. Cannot be combined with `-r` or `-w`. |
| `-w` | `--with-message` | With `-c`, copy the commit message followed by the diff, without appending the rule. Requires `-c`. Cannot be combined with `-r` or `-d`. |
| `-i` | `--info` | With `-w`, prepend a header with the commit hash, short hash, author and date to the message. Requires `-w` in this mode (the `message` subcommand also accepts `-i`). |
| `-v` | `--version` | Display the installed version. |
| `-h` | `--help` | Show help information. |

### Commands

#### `gdiff message [REF] [-i]`
Print a commit message to the terminal, exactly as written.

| Argument / Flag | Description |
| :--- | :--- |
| `REF` | Commit position, hash or ref (default: `1` = latest commit `HEAD`). |
| `-i`, `--info` | Prepend a header with the commit hash, short hash, author and date. |
| `-h`, `--help` | Show help information for `message`. |

#### `gdiff project <create|list|path|reset>` / `gdiff project remove <name>`
Manage per-project rule files stored in `<config>/projects/<project>/rule.txt`. The project name is resolved from the main repository directory (worktree-aware) with exact case matching on every OS.

| Action | Description |
| :--- | :--- |
| `create` | Create a rule for the current project from the built-in default (does not overwrite an existing file). |
| `list` | List all projects that have a custom `rule.txt` (sorted; marks the current project with `* ` if present). |
| `path` | Show the current project's rule file path. |
| `reset` | Overwrite the current project's rule with the built-in default (prompts for confirmation). |
| `remove <name>` | Delete a project's rule directory (prompts for confirmation; exact case match). |

#### `gdiff rule <path|init|reset>`
Show which global rule file is used and manage your personal rule file.

| Action | Description |
| :--- | :--- |
| `path` | Show the active user rule file or built-in default (use `gdiff project path` for the current project's rule). |
| `init` | Create an editable copy of the built-in default rule in your config directory (does not overwrite an existing file). |
| `reset` | Overwrite your user rule file with the built-in default rule (prompts for confirmation if one exists). |

### Rule Precedence Order
`gdiff` evaluates which rule file to use in the following strict hierarchy (from highest priority to lowest):

1. **Command-Line Override**: `--rule <file>` / `-r <file>` (must have a `.txt` extension).
2. **Project Rule**: `~/.config/gdiff/projects/<project>/rule.txt` on Linux/macOS (respects `$XDG_CONFIG_HOME`), or `%APPDATA%\gdiff\projects\<project>\rule.txt` on Windows. Matched by the exact project ID returned by `git.project_name()` (`<name>-<hash>`, worktree-aware, where `<hash>` is an 8-character hash of the resolved git common directory), not the repository directory name alone. Use `gdiff project create` and `gdiff project path` to create and locate the rule file.
3. **User Config**: `~/.config/gdiff/rule.txt` on Linux/macOS (respects `$XDG_CONFIG_HOME`), or `%APPDATA%\gdiff\rule.txt` on Windows. You can override the config directory on any OS with `$GDIFF_CONFIG_HOME`.
4. **Built-in Default Rule**: The default rule packaged inside `gdiff`.

### Supported Clipboard Managers
`gdiff` automatically detects your environment and picks the right clipboard tool:
*   **Wayland**: `wl-copy` (from `wl-clipboard`, when `WAYLAND_DISPLAY` is set)
*   **X11 (Xorg)**: `xclip` or `xsel` (when `DISPLAY` is set)
*   **macOS**: `pbcopy` (built-in)
*   **Windows / WSL / Git Bash**: `clip.exe` (built-in)

---

## Explanation

### Why Separating Prompt Logic from API Orchestration is Better
Many tools in the modern ecosystem execute API requests directly. While convenient, this introduces several flaws:
*   **Privacy & API Keys**: It forces the user to buy API credits, expose sensitive credentials in configuration environments, or trust the CLI tool not to leak keys.
*   **Obsolescence**: As models are deprecated, the client must be continuously updated.
*   **Ineffective Prompts**: Hardcoded prompts cannot easily adapt to diverse workspaces.

By decoupling context gathering (`git diff`, `git show`, `git log`) and instruction formatting (`rule.txt`) from AI querying, `gdiff` remains resilient. The clipboard acts as a universal bridge, allowing you to use cutting-edge web models, local desktop clients, agent CLIs, or your workplace's AI endpoints seamlessly and at zero cost.

---

## License

This project is licensed under the [MIT License](LICENSE).
