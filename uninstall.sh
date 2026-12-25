#!/bin/sh
# Removes everything Emberkeep installed. Works even if Emberkeep itself is broken.
set -eu

usage() {
    cat <<'EOF'
Usage: uninstall.sh [options]

  --purge        also delete saved ZIPs and APKs
  -y, --yes      don't ask for confirmation
  -h, --help     show this help

Your Discord login and settings, and any Android signing key, are never touched.
EOF
}

say() { printf '  %s\n' "$*"; }
fail() { printf '  ✗ %s\n' "$*" >&2; exit 1; }

ask() {
    [ -z "$yes" ] || return 0
    [ -t 0 ] || fail "Run this in a terminal, or add --yes."
    printf '\n  %s [y/N] ' "$1"
    read -r answer || answer=''
    case $answer in y | Y | yes | Yes | YES) return 0 ;; *) return 1 ;; esac
}

# Show an item with its size, if it exists.
item() {
    [ -e "$1" ] || [ -L "$1" ] || return 0
    found=1
    say "$(du -sh -- "$1" 2>/dev/null | cut -f1)	$1"
}

main() {
    yes='' purge='' found=''
    while [ $# -gt 0 ]; do
        case $1 in
            --purge) purge=1 ;;
            -y | --yes) yes=1 ;;
            -h | --help) usage; exit 0 ;;
            *) usage >&2; fail "Unknown option: $1" ;;
        esac
        shift
    done

    case ${XDG_DATA_HOME:-} in /*) data=$XDG_DATA_HOME ;; *) data=$HOME/.local/share ;; esac
    case ${XDG_CONFIG_HOME:-} in /*) config_home=$XDG_CONFIG_HOME ;; *) config_home=$HOME/.config ;; esac
    config=$config_home/emberkeep
    autostart=$config_home/autostart/emberkeep-phoenix.desktop
    base=$data/emberkeep
    storage=$base/storage
    if [ -s "$config/location" ]; then
        IFS= read -r storage <"$config/location" || true
    fi
    case $storage in /*) ;; *) fail "The saved storage location isn't a full path: $storage" ;; esac
    # Only delete from a folder that Emberkeep marked as its own.
    if [ ! -f "$storage/.emberkeep" ]; then
        [ ! -e "$storage" ] || say "! Leaving $storage alone, because it isn't marked as Emberkeep's."
        storage=''
    fi
    command=$HOME/.local/bin/emberkeep
    grep -q 'emberkeep launcher' "$command" 2>/dev/null || command=''

    if [ -n "$storage" ]; then
        app=$(CDPATH='' cd -- "$storage" && pwd -P)/app
        for process in /proc/[0-9]*; do
            case $(readlink "$process/exe" 2>/dev/null || true) in
                "$app"/*) fail "Discord Phoenix is running. Quit it first, including from the tray." ;;
            esac
        done
    fi

    say "This will be removed:"
    say
    if [ -n "$storage" ]; then
        item "$storage/app"
        item "$storage/previous"
        item "$storage/patcher"
    fi
    item "$base/program"
    [ -z "$command" ] || item "$command"
    item "$data/applications/emberkeep.desktop"
    item "$data/applications/emberkeep-phoenix.desktop"
    item "$autostart"
    item "$data/icons/hicolor/scalable/apps/emberkeep.svg"
    item "$config"
    [ -n "$found" ] || { say "Nothing. Emberkeep isn't installed."; exit 0; }
    ask "Remove all of this?" || { say "Nothing was removed."; exit 1; }

    exports=''
    if [ -n "$storage" ] && [ -n "$(ls -A "$storage/exports" 2>/dev/null)" ]; then
        exports=$storage/exports
        if [ -z "$purge" ] && [ -z "$yes" ]; then
            say
            item "$exports"
            if ask "Delete your saved ZIPs and APKs too?"; then purge=1; fi
        fi
    fi

    if [ -n "$storage" ]; then
        rm -rf -- "$storage/app" "$storage/previous" "$storage/patcher"
        for leftover in "$storage"/.work-*; do
            [ ! -d "$leftover" ] || rm -rf -- "$leftover"
        done
        if [ -z "$exports" ] || [ -n "$purge" ]; then
            rm -rf -- "$storage/exports"
            exports=''
            rm -f -- "$storage/.emberkeep"
            rmdir -- "$storage" 2>/dev/null || say "! Kept $storage, because it has other files in it."
        fi
    fi
    rm -f -- "$data/applications/emberkeep.desktop" "$data/applications/emberkeep-phoenix.desktop" "$autostart" \
        "$data/icons/hicolor/scalable/apps/emberkeep.svg"
    rm -rf -- "$config" "$base/program"
    for leftover in "$base"/.install-*; do
        [ ! -d "$leftover" ] || rm -rf -- "$leftover"
    done
    rmdir -- "$base" 2>/dev/null || true
    [ -z "$command" ] || rm -f -- "$command"

    if command -v update-desktop-database >/dev/null; then
        update-desktop-database -q "$data/applications" 2>/dev/null || true
    fi
    if command -v kbuildsycoca6 >/dev/null; then
        kbuildsycoca6 >/dev/null 2>&1 || true
    fi

    say
    say "✓ Emberkeep and Discord Phoenix are gone."
    [ -z "$exports" ] || say "Your saved ZIPs and APKs are still in $exports"
}

main "$@"
