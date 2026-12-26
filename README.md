# lonesnake

![main workflow status](https://github.com/pwalch/lonesnake/actions/workflows/main.yml/badge.svg)

`lonesnake` is a zero-config Bash tool that generates self-contained Python environments with a single command. Each environment fits in a single directory, including a CPython interpreter built from source and a venv. When a capricious environment breaks, you can just delete the directory and generate a new one easily.

It enables you to generate isolated environments not only for projects, but also for global environments or Docker images. It integrates seamlessly with IDEs (VS Code, PyCharm) and dependency management tools (Poetry, pip-tools). It does not impose shell init scripts, so you can activate environments with the method of your choice.

[![asciicast](https://asciinema.org/a/479944.svg)](https://asciinema.org/a/479944)

What are the limitations of `lonesnake`?

- accepts only a single interpreter version per project and per global environment
- supports CPython 3.11+ but not older CPython versions nor alternative interpreters like Pypy
- runs on macOS and Linux, but not Windows
- consumes more disk space than tools that store interpreters in a centralized location

I designed `lonesnake` to be much easier to understand for the average developer than the centralized tools out there. I deliberately renounced many features to keep the code structure simple. But if `lonesnake` is too basic for you, feel free to adopt the well-established [pyenv](https://github.com/pyenv/pyenv) or [asdf](https://github.com/asdf-vm/asdf).

## installation

### macOS installation with Brew

```bash
brew install pwalch/lonesnake/lonesnake
```

Use the full name, as Homebrew only installs from non-official taps when you explicitly trust them. This command trusts the `lonesnake` formula and nothing else.

### Linux installation with package manager and curl

<details>
<summary>Step 1: install the CPython build dependencies and <code>curl</code>, depending on your OS</summary>

```bash
# The instructions below are taken from the pyenv Wiki and the python.org dev guide.
# Please check them out if you need more details or if you are using a different OS.
# https://github.com/pyenv/pyenv/wiki#suggested-build-environment
# https://devguide.python.org/setup/#install-dependencies

# Ubuntu/Debian/Mint
sudo apt-get update && sudo apt-get install -y \
  make build-essential libssl-dev zlib1g-dev libbz2-dev libreadline-dev \
  libsqlite3-dev wget curl llvm libncursesw5-dev xz-utils tk-dev \
  libxml2-dev libxmlsec1-dev libffi-dev liblzma-dev

# Fedora
sudo dnf install \
  curl make gcc zlib-devel bzip2 bzip2-devel readline-devel \
  sqlite sqlite-devel openssl-devel tk-devel libffi-devel xz-devel

# Arch Linux
sudo pacman -S --needed curl base-devel openssl zlib xz
```

</details>

<details>
<summary>Step 2: download <code>lonesnake</code> to <code>~/.local/bin</code></summary>

```bash
mkdir -p ~/.local/bin && \
  lonesnake_tmp="$(mktemp -d)" && \
  curl -fsSL -o "${lonesnake_tmp}/lonesnake" https://raw.githubusercontent.com/pwalch/lonesnake/2.1.0/lonesnake && \
  curl -fsSL -o "${lonesnake_tmp}/SHA256SUMS" https://raw.githubusercontent.com/pwalch/lonesnake/2.1.0/SHA256SUMS && \
  (cd "${lonesnake_tmp}" && sha256sum -c --strict --ignore-missing SHA256SUMS) && \
  chmod u+x "${lonesnake_tmp}/lonesnake" && \
  mv "${lonesnake_tmp}/lonesnake" ~/.local/bin/lonesnake
```

The script is downloaded to a temporary directory and checked against the `SHA256SUMS` file published with each release. It should print `lonesnake: OK`. Otherwise, nothing is installed and any version you already have is left untouched. If your version of macOS does not have `sha256sum`, use `shasum -a 256` instead.

- make sure you have `export PATH="$HOME/.local/bin:$PATH"` in your `.bashrc` (Bash) or `.zshrc` (ZSH), and open a new shell
- check that the script is accessible with `lonesnake --help`

</details>

## usage

**example commands**

- `lonesnake`
  - generates an environment with the latest patch of CPython 3.15, which is the default version, in the `.lonesnake` directory at the root of the current working directory
- `lonesnake --py 3.13`
  - same, but with the latest patch of CPython 3.13
- `lonesnake --py 3.13.0`
  - same, but with exactly CPython 3.13.0

If the `.lonesnake` directory already exists, `lonesnake` asks for confirmation before deleting it.

## automated activation

### project activation with direnv

To activate a lonesnake environment when entering a project directory, you can bring your own shell auto-load tool. If you are undecided, I recommend [direnv](https://direnv.net/docs/installation.html).

<details>
<summary>install <code>direnv</code> and register its hook</summary>

```bash
# macOS
brew install direnv

# Ubuntu/Debian/Mint
sudo apt-get install direnv

# Fedora
sudo dnf install direnv

# Archlinux
sudo pacman -S direnv
```

- Bash: in your `~/.bashrc`, append `eval "$(direnv hook bash)"`
- ZSH: in your `~/.zshrc`, append `eval "$(direnv hook zsh)"`

</details>

<details>
<summary>generate the project lonesnake environment and enable auto-activation</summary>

- start a new shell then `cd YOUR_PROJECT`
- `lonesnake`
- touch `.envrc` then fill it with this code

```bash
# lonesnake auto-activation for the project directory
lonesnake_dir="${PWD}/.lonesnake"
PATH_add "${lonesnake_dir}/venv/bin"
export VIRTUAL_ENV="${lonesnake_dir}/venv"
```

- `direnv allow`
- check that `which python` prints your project's `.lonesnake/venv` directory

> ℹ️ In case of trouble, you can get rid of the lonesnake environment by running `rm -rf .lonesnake .envrc` at the root of your project. Make sure to open a new shell for the change to take effect.

</details>

**Tips**

If you have `lonesnake-kit`, you can use <code>lonesnake-kit project --direnv</code> to automatically populate `.envrc`.

<details>
<summary>If you find yourself pasting into <code>.envrc</code> files often, automate it with this function for your <code>~/.bashrc</code> or <code>~/.zshrc</code>.</summary>

```bash
# Print direnv activation instructions for lonesnake
# Usage: lonesnake-print-activation >> .envrc
function lonesnake-print-activation() {
cat << EOM
# lonesnake auto-activation for the project directory
lonesnake_dir="\${PWD}/.lonesnake"
PATH_add "\${lonesnake_dir}/venv/bin"
export VIRTUAL_ENV="\${lonesnake_dir}/venv"
EOM
}
```

</details>

<details>
<summary>To show a prefix in your shell prompt indicating an active lonesnake venv (e.g. <code>🐍venv-3.13.0</code>), take inspiration from this example code for your <code>~/.bashrc</code> or <code>~/.zshrc</code>.</summary>

```bash
show_lonesnake_venv_prefix () {
  local cpython_path="$PWD/.lonesnake/venv/bin/python"
  # If the venv is activated, print the prompt prefix
  if [[ -x "$cpython_path" ]] && \
      [[ "$(which python)" == "$cpython_path" ]]; then
    local cpython_version="$(python --version | grep -Eo '[0-9]+\.[0-9]+\.[0-9]+')"
    echo "🐍venv-${cpython_version} "
  fi
}
PS1='$(show_lonesnake_venv_prefix)'"$PS1"
```

</details>

### project dependency management

Provided you have configured `direnv` as in the previous section, dependency management tools integrate seamlessly into `lonesnake` venvs.

<details>
<summary>pip-tools</summary>

[pip-tools](https://github.com/jazzband/pip-tools)' sync command installs packages in the current venv. Therefore, all packages are installed in the `.lonesnake` venv directory by default:

- `cd YOUR_PROJECT`
- `pip install pip-tools`
- `pip-sync PINNED_COMPILED_REQUIREMENTS`

</details>

<details>
<summary>Poetry</summary>

You can integrate [Poetry](https://github.com/python-poetry/poetry) into the `.lonesnake` directory by specifying the `POETRY_VIRTUALENVS_PATH` environment variable:

- `cd YOUR_PROJECT` (where your `pyproject.toml` is)
- append the following to your `.envrc`:

```bash
export POETRY_VIRTUALENVS_PATH="${PWD}/.lonesnake/poetry_virtualenvs"
```

- `direnv allow`
- `pip install poetry`
- `poetry install`
- check with `poetry debug` that the "Virtualenv Path" is in a child directory of `.lonesnake/poetry_virtualenvs`

**Tips**

If you have `lonesnake-kit`, note that <code>lonesnake-kit project --direnv</code> populates the Poetry environment variables in `.envrc`.

> ℹ️ In case of trouble, you can get rid of the Poetry virtualenvs using `rm -rf .lonesnake/poetry_virtualenvs`. Make sure to open a new shell for the change to take effect.

</details>

### project IDE support

<details>
<summary>Visual Studio Code (VS Code)</summary>

Auto-Activation:
- open a project directory that contains a lonesnake environment at its root
- click `File > Preferences > Settings` and then go to `Workspace` and search for `python.defaultInterpreterPath`
- set this path to `${workspaceFolder}/.lonesnake/venv/bin/python`
- press `CMD/CTRL + SHIFT + P` or click `View > Command Palette`, then choose `Python: Select Interpreter`
- choose `` Use Python from `python.defaultInterpreterPath` setting ``
  - note that after the word `setting`, you should see `./.lonesnake/venv/bin/python`
- when you open the integrated terminal, VS Code should now be sourcing `.lonesnake/venv/bin/activate`

File Exclusion:
- click `File > Preferences > Settings` and then go to `User` and search for `files.exclude`
- click `Add Pattern` and register `**/.lonesnake`

If you have `lonesnake-kit`, note that <code>lonesnake-kit project --vscode</code> populates the `settings.json` of the workspace in the working directory.

</details>

<details>
<summary>PyCharm</summary>

- open a project directory that contains a lonesnake environment at its root
- click `File > Settings > Project: YOUR_PROJECT > Python Interpreter`
- click `Add Interpreter > Add Local Interpreter...`
- in `Virtualenv Environment`
  - set `Environment` to `Existing`
  - as `Interpreter`, pick `.lonesnake/venv/bin/python` from your project
  - click `OK`
- click `OK`, then wait for the environment to be indexed
- when you create a new `Run/Debug` configuration, the `Python interpreter` field should point to the lonesnake environment

</details>

### user-wide global auto-activation

<details>
<summary>To activate a lonesnake environment user-wide when opening a new shell, you can generate one at the root of your <code>HOME</code> and register it in your <code>.bashrc</code> or <code>.zshrc</code>.</summary>

- `cd ~`
- `lonesnake`
- in your `.bashrc` (Bash) or `.zshrc` (ZSH), append the following:

```bash
# global lonesnake auto-activation
export PATH="${HOME}/.lonesnake/venv/bin:${PATH}"
```

- exit your shell and start a new one
- check that `which python` points to your lonesnake environment

**Tips**

> ℹ️ In case of trouble, you can get rid of the lonesnake environment by removing the export statements from your `.bashrc` or `.zshrc` and running `rm -rf ~/.lonesnake`. Make sure to open a new shell for the change to take effect.

</details>

<details>
<summary>Pip safeguard shim against accidental pollution of global environment</summary>

Sometimes, you will forget to create a project-specific lonesnake environment or to configure its auto-activation. In this case, all `pip install` commands you want to run will be forwarded to the global environment and pollute its package list.

To safeguard against this pollution, you can intercept `pip` commands by adding the following shim to your `~/.bashrc` or `~/.zshrc`:

```bash
# Safeguard shim against accidental 'pip install' to
# the global lonesnake environment.
# Call '~/.lonesnake/venv/bin/pip' to bypass.
function pip () {
  if [[ -z "$VIRTUAL_ENV" ]]; then
    echo "[ERROR] Cannot run 'pip' command outside" \
      "of a VIRTUAL_ENV."
    return 1
  fi

  local active_pip=""
  # 'which' only searches the PATH, so it reports the
  # 'pip' binary rather than this function. The 'command'
  # prefix is necessary in ZSH, whose 'which' builtin
  # does report the function.
  if ! active_pip="$(command which pip 2>/dev/null)"; then
    echo "[ERROR] There is no 'pip' command in PATH:" \
      "${PATH}"
    return 1
  fi

  local global_pip=""
  global_pip="${HOME}/.lonesnake/venv/bin/pip"
  if [[ -f "$global_pip" ]] && \
      [[ "$active_pip" == "$global_pip" ]]; then
    echo "[ERROR] Cannot run 'pip' command with global" \
        "environment: ${global_pip}"
    return 1
  fi

  command pip "$@"
}
```

</details>

<details>
<summary>pipx support</summary>

After setting up a global lonesnake environment, you should install `pipx` to manage Python command-line tools. In the same spirit as `lonesnake`, `pipx` installs all tools in isolated venvs so they don't break each other or interfere with the global one. To integrate `pipx`:

- append these lines to your `.bashrc` or `.zshrc`:

```bash
# By default, pipx stores its files in "~/.local/pipx" and "~/.local/bin", but we
# configure it to use sub-directories of the lonesnake global environment:
# "~/.lonesnake/pipx_bin" and "~/.lonesnake/pipx_home". Thanks to this,
# we keep everything related to the global environment in the same place.
export PIPX_HOME="${HOME}/.lonesnake/pipx_home"
export PIPX_BIN_DIR="${HOME}/.lonesnake/pipx_bin"
export PATH="${PIPX_BIN_DIR}:${PATH}"
```

- exit your shell and start a new one
- `~/.lonesnake/venv/bin/pip install pipx`
- from now on, use `pipx install` to install Python CLI tools such as `httpie`

**Tips**

> ℹ️ In case of trouble, you can get rid of your pipx installation by running `rm -rf ~/.lonesnake/pipx_*` and `~/.lonesnake/venv/bin/pip uninstall pipx`. Make sure to open a new shell for the change to take effect.

</details>

## optional kit

If you use `direnv`, Poetry, VS Code or some other popular tools, you might find `lonesnake-kit` useful. This program creates a new `lonesnake` environment and then automatically populates `.envrc`, `.vscode/settings.json`, etc... to configure your projects faster.

Before using `lonesnake-kit`, make sure to read the instructions for vanilla `lonesnake`. Once you are familiar with it, check out available integrations with `lonesnake-kit --help`.

### kit installation with curl

```bash
mkdir -p ~/.local/bin && \
  lonesnake_tmp="$(mktemp -d)" && \
  curl -fsSL --create-dirs -o "${lonesnake_tmp}/helpers/lonesnake-kit" https://raw.githubusercontent.com/pwalch/lonesnake/2.1.0/helpers/lonesnake-kit && \
  curl -fsSL -o "${lonesnake_tmp}/SHA256SUMS" https://raw.githubusercontent.com/pwalch/lonesnake/2.1.0/SHA256SUMS && \
  (cd "${lonesnake_tmp}" && sha256sum -c --strict --ignore-missing SHA256SUMS) && \
  chmod u+x "${lonesnake_tmp}/helpers/lonesnake-kit" && \
  mv "${lonesnake_tmp}/helpers/lonesnake-kit" ~/.local/bin/lonesnake-kit
```

Like for `lonesnake`, the script is only installed if its checksum is correct. It should print `helpers/lonesnake-kit: OK`.

- make sure you have `export PATH="$HOME/.local/bin:$PATH"` in your `.bashrc` (Bash) or `.zshrc` (ZSH), and open a new shell
- check that the script is accessible with `lonesnake-kit --help`

## lonesnake environment structure

This `.lonesnake` directory includes a Python interpreter built from [source](https://www.python.org/downloads/source/), as well as a [venv](https://docs.python.org/3/library/venv.html):

- `interpreter` directory includes `bin`, `include`, `lib`, etc... It is a regular CPython installation, so `sysconfig`, `python3-config` and `pkg-config` all report paths inside your project. This is what makes it possible to build C extensions without pointing your compiler at the headers yourself.
- `venv` directory includes `bin`, `include`, `pyvenv.cfg` etc... It is created by the interpreter above.

Behind the scenes, `lonesnake` takes advantage of cache directories for the CPython interpreters it builds, located at `~/.cache/lonesnake/X.Y.Z-PLATFORM/` where `X.Y.Z` is the Python version and `PLATFORM` is your system (e.g. `3.13.0-Darwin-arm64` or `3.13.0-Linux-x86_64-ubuntu-24.04`). Cache directories enable us to skip the compilation step when CPython was already compiled for the requested version. Before re-using a build, `lonesnake` checks that its modules can still be loaded, and builds it again if they cannot, for example because a system library was removed.

The interpreter is installed once in the cache, in `~/.cache/lonesnake/X.Y.Z-PLATFORM/install/`, and each project gets a copy of that installation. The source code and the build files are removed after the build. CPython bakes the installation path into the files it installs, so the copy step rewrites those paths to point at your project. Note that the environment is tied to its location: if you move or rename the project directory, generate the environment again rather than moving it.

## lonesnake environment construction

To construct the `.lonesnake` directory, `lonesnake` follows the standard CPython build process, but with extra sanity checks:

- before CPython build
  - check if there is Internet access to python.org, otherwise you cannot download anything
  - verify the SHA256 checksum of the source tarball against the table that is baked into the script, and refuse to extract or compile anything when it does not match. This table is generated at release time, and every CPython release is verified against the [Sigstore](https://www.python.org/downloads/metadata/sigstore/) signature of its release manager before its checksum is recorded
  - refuse versions that are missing from that table, as their source code cannot be verified. When a CPython version is more recent than your copy of `lonesnake`, update `lonesnake` to install it
- during CPython build
   - build with profile-guided optimization and link-time optimization, so the resulting interpreter is as fast as possible. This makes the build slower, but it only happens once per CPython version thanks to the cache
   - error out if Python could not be compiled with OpenSSL, as it would make Pip unusable
   - on macOS, use Brew's OpenSSL library, and the LZMA headers of Brew's `xz` as macOS provides the LZMA library without them
- when installing the interpreter in the project
   - rewrite the installation paths that CPython baked into the files it installed, so that they point at your project rather than at the cache
- after generating venv
  - upgrade Pip to latest version
  - install setuptools + wheel as they are pre-requisites for many other packages
