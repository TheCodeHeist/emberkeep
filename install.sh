#!/bin/sh
# Installs Emberkeep for the current user. Never needs root.
set -eu

REPO=${EMBERKEEP_REPO:-TheCodeHeist/emberkeep}
REF=${EMBERKEEP_REF:-main}

usage() {
    cat <<'EOF'
Usage: install.sh [options]

  --dir FOLDER   keep the patcher and builds in FOLDER
                 (default: ~/.local/share/emberkeep/storage)
  --autostart    open Discord Phoenix at login, without asking
  --no-autostart don't open it at login, without asking
  --no-build     install Emberkeep only, without building Discord Phoenix
  -y, --yes      agree to every question
  -h, --help     show this help

Run it again at any time to repair or update Emberkeep itself.
EOF
}

say() { printf '  %s\n' "$*"; }
fail() { printf '  ✗ %s\n' "$*" >&2; exit 1; }

# Everything is in a function, so a half-finished download can't run.
main() {
    storage='' build=1 yes='' autostart=''
    while [ $# -gt 0 ]; do
        case $1 in
            --dir) [ $# -gt 1 ] && [ -n "$2" ] || fail "--dir needs a folder."; storage=$2; shift ;;
            --dir=?*) storage=${1#--dir=} ;;
            --autostart | --no-autostart) autostart=$1 ;;
            --no-build) build='' ;;
            -y | --yes) yes=1 ;;
            -h | --help) usage; exit 0 ;;
            *) usage >&2; fail "Unknown option: $1" ;;
        esac
        shift
    done

    [ "$(id -u)" -ne 0 ] || [ -n "${EMBERKEEP_ALLOW_ROOT:-}" ] || fail "Don't run this as root. It installs into your home folder."
    [ "$(uname -s)" = Linux ] || fail "Emberkeep only supports Linux for now."
    command -v python3 >/dev/null || fail "Python 3.10 or newer is needed."
    python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))' || fail "Python 3.10 or newer is needed. Yours is $(python3 -V)."

    case ${XDG_DATA_HOME:-} in /*) data=$XDG_DATA_HOME ;; *) data=$HOME/.local/share ;; esac
    program=$data/emberkeep/program
    command=$HOME/.local/bin/emberkeep
    if [ -e "$command" ] && ! grep -q 'emberkeep launcher' "$command" 2>/dev/null; then
        fail "$command already exists and isn't from Emberkeep."
    fi

    mkdir -p "$data/emberkeep" "$HOME/.local/bin"
    work=$(mktemp -d "$data/emberkeep/.install-XXXXXX")
    trap 'rm -rf "$work"' EXIT
    trap 'exit 1' HUP INT TERM

    commit=${EMBERKEEP_COMMIT:-}
    here=$(CDPATH='' cd -- "$(dirname -- "$0")" 2>/dev/null && pwd || true)
    if [ "$(basename -- "$0")" = install.sh ] && [ -f "$here/src/emberkeep/cli.py" ]; then
        source=$here
        # Note which commit this is, unless the files were edited.
        if [ -z "$commit" ] && [ -e "$here/.git" ] && [ -z "$(git -C "$here" status --porcelain 2>&1)" ]; then
            commit=$(git -C "$here" rev-parse HEAD 2>/dev/null || true)
        fi
    else
        command -v curl >/dev/null || fail "curl is needed to download Emberkeep."
        say "Downloading Emberkeep…"
        curl -fsSL "https://github.com/$REPO/archive/$REF.tar.gz" -o "$work/source.tar.gz" ||
            fail "Couldn't download Emberkeep. Check your connection."
        mkdir "$work/source"
        tar -xzf "$work/source.tar.gz" -C "$work/source" --strip-components=1
        source=$work/source
        # GitHub writes the commit into the archives it makes.
        commit=$(gzip -dc "$work/source.tar.gz" 2>/dev/null | git get-tar-commit-id 2>/dev/null || true)
    fi

    mkdir "$work/new"
    cp -R "$source/src/." "$source/uninstall.sh" "$work/new/"
    rm -f "$work/new/commit"
    [ -z "$commit" ] || printf '%s\n' "$commit" >"$work/new/commit"
    find "$work/new" -name __pycache__ -type d -prune -exec rm -rf {} +
    # Check for Node.js and git before changing anything.
    python3 -B "$work/new" doctor

    [ ! -e "$program" ] || mv "$program" "$work/old"
    if ! mv "$work/new" "$program"; then
        [ ! -e "$work/old" ] || mv "$work/old" "$program"
        fail "Couldn't install into $program."
    fi

    quoted=$(printf '%s' "$program" | sed "s/'/'\\\\''/g")
    printf '#!/bin/sh\n# emberkeep launcher\nexec python3 -B '\''%s'\'' "$@"\n' "$quoted" >"$command"
    chmod +x "$command"
    say "✓ Installed the emberkeep command"

    case ":$PATH:" in
        *":$HOME/.local/bin:"*) ;;
        *) say "! ~/.local/bin isn't in your PATH. Until you add it, run: ~/.local/bin/emberkeep" ;;
    esac

    if [ -z "$build" ]; then
        say "Run 'emberkeep install' when you're ready to build Discord Phoenix."
        return
    fi
    set -- install
    [ -z "$storage" ] || set -- "$@" --dir "$storage"
    [ -z "$autostart" ] || set -- "$@" "$autostart"
    [ -z "$yes" ] || set -- "$@" --yes
    # With "curl | sh", stdin is this script, so ask questions on the terminal.
    if [ ! -t 0 ] && [ -z "$yes" ] && (: </dev/tty) 2>/dev/null; then
        "$command" "$@" </dev/tty
    else
        "$command" "$@"
    fi
}

main "$@"
