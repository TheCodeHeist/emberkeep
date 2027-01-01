# Emberkeep

One command to install [Discord Phoenix](https://github.com/Vendicated/DiscordPhoenixPatcher) on Linux, add it to your app menu, and keep it updated. It can look after the app on your Android phone too.

![The Emberkeep menu](docs/screenshot.png)

> [!IMPORTANT]
> **This is a personal project. It isn't affiliated with, or endorsed by, Vendicated or Discord.**
>
> Vendicated's [DiscordPhoenixPatcher](https://github.com/Vendicated/DiscordPhoenixPatcher) does all of the patching. Emberkeep downloads it, runs it, and looks after the result.
>
> **If something goes wrong with Emberkeep, [open an issue here](https://github.com/TheCodeHeist/emberkeep/issues), not on Vendicated's repo.**

> [!WARNING]
> Modified clients break Discord's terms, so using one puts your account at some risk.

## Install

You need Linux, Python 3.10+, git and Node.js 24+.

```sh
curl -fsSL https://raw.githubusercontent.com/TheCodeHeist/emberkeep/main/install.sh | sh
```

Or read it first, then run it:

```sh
git clone https://github.com/TheCodeHeist/emberkeep.git
cd emberkeep
./install.sh
```

It installs into your home folder and never asks for root. It then builds Phoenix, adds it to your app menu, and asks whether to open it when you log in.

To keep the large files somewhere else, such as another drive:

```sh
./install.sh --dir /mnt/storage/emberkeep
```

Emberkeep tells you when there's a newer version of itself. Run `emberkeep self-update` to get it, or choose it in the menu. Your Phoenix build and settings stay as they are.

## Use

Run `emberkeep` to open the menu, or use a command:

| Command | What it does |
| --- | --- |
| `emberkeep update` | Update the patcher and Phoenix |
| `emberkeep phone` | Install or update Phoenix on a connected Android phone |
| `emberkeep status` | Show the installed and latest versions |
| `emberkeep launch` | Open Discord Phoenix |
| `emberkeep rollback` | Go back to the previous build |
| `emberkeep autostart on` | Open Phoenix when you log in (`off` to stop) |
| `emberkeep icon FILE` | Use your own icon for Phoenix |
| `emberkeep paths` | Show where everything is stored |
| `emberkeep move FOLDER` | Move the stored files |
| `emberkeep self-update` | Update Emberkeep itself |
| `emberkeep uninstall` | Remove everything |

The menu can also build Phoenix for Windows, macOS and Android.

When the patcher has new commits, Emberkeep lists them and asks before using them. You can change this in Settings.

## On your phone

Emberkeep builds the Android app on your PC and installs it with `adb`, which your distro packages as `android-tools` or `adb`.

1. On your phone, turn on USB debugging in Developer options.
2. Plug it in and allow your PC when the phone asks.
3. Run `emberkeep phone`.

It picks the right build for your phone and installs updates in place, so you stay signed in. After the first time, `emberkeep update` also updates the phone whenever it's connected. You can turn that off in Settings.

To use Wi-Fi instead of a cable, on Android 11 or newer, open Wireless debugging in Developer options and choose to pair with a code. Then run these with the addresses your phone shows:

```sh
adb pair ADDRESS:PAIRING_PORT
adb connect ADDRESS:PORT
```

- **Signing key:** Android only updates an app signed with the same key. Emberkeep uses the same shared key as the patcher's website unless you choose the local one under Android APK in the menu.
- **Patcher fixes:** if the patcher is fixed but Discord's version hasn't changed, run `emberkeep phone --force` to get the fix.
- **Going back:** Android doesn't allow older versions over newer ones, so there's no rollback on the phone.

## Where things are stored

| What | Where |
| --- | --- |
| Patcher, builds, saved ZIPs and APKs | `~/.local/share/emberkeep/storage` |
| Emberkeep itself | `~/.local/share/emberkeep/program` |
| Command | `~/.local/bin/emberkeep` |
| Settings | `~/.config/emberkeep` |
| Menu entries | `~/.local/share/applications/emberkeep*.desktop` |
| Autostart | `~/.config/autostart/emberkeep-phoenix.desktop` |

An installed build takes about 1 GB, and one previous build is kept for rolling back. Updating needs about 3 GB free while it runs. Don't put your own files in the `app` or `previous` folders, because updates replace them.

## Uninstall

```sh
emberkeep uninstall
```

It lists everything it's about to remove and asks first. Saved ZIPs and APKs are kept unless you agree to delete them or add `--purge`. Your Discord login and settings aren't touched, and neither are your Android signing key or the app on your phone.

If the command is broken, run `./uninstall.sh` from this repo.

## Something not working?

- **Installing, updating, the menu, autostart or uninstalling:** [open an issue here](https://github.com/TheCodeHeist/emberkeep/issues).
- **Phoenix opens but misbehaves:** try `emberkeep rollback` first, then open an issue here. If it turns out to be a bug in the patcher, I'll help you report it to the right place.
- **Please don't report patched builds to Discord.**

## Development

There are no dependencies. The tests use a fake patcher and a fake `adb`, so they don't download Discord or need a phone:

```sh
python3 -m unittest discover -s tests
```

To run it without installing: `python3 src`

## Credits

All patching is the work of [Vendicated](https://github.com/Vendicated) and the DiscordPhoenixPatcher contributors. Emberkeep doesn't include their code or any of Discord's files. Discord is a trademark of Discord Inc.

[MIT licence](LICENSE)
