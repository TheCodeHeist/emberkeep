# Emberkeep

One command to install [Discord Phoenix](https://github.com/Vendicated/DiscordPhoenixPatcher) on Linux, add it to your app menu, and keep it updated.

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

It lists everything it's about to remove and asks first. Saved ZIPs and APKs are kept unless you agree to delete them or add `--purge`. Your Discord login and settings aren't touched, and neither is your Android signing key.

If the command is broken, run `./uninstall.sh` from this repo.

## Something not working?

- **Installing, updating, the menu, autostart or uninstalling:** [open an issue here](https://github.com/TheCodeHeist/emberkeep/issues).
- **Phoenix opens but misbehaves:** try `emberkeep rollback` first, then open an issue here. If it turns out to be a bug in the patcher, I'll help you report it to the right place.
- **Please don't report patched builds to Discord.**

## Development

There are no dependencies. The tests use a fake patcher, so they don't download Discord:

```sh
python3 -m unittest discover -s tests
```

To run it without installing: `python3 src`

## Credits

All patching is the work of [Vendicated](https://github.com/Vendicated) and the DiscordPhoenixPatcher contributors. Emberkeep doesn't include their code or any of Discord's files. Discord is a trademark of Discord Inc.

[MIT licence](LICENSE)

