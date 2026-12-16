# remind-everywhere

Reminders you can't miss: a pop-up in front of every window on your Mac, plus email or any command
(WhatsApp, Telegram, SMS, a webhook, whatever you can run from a shell), with nagging until you click Done.

No dependencies: one Python file (`/usr/bin/python3`, 3.9+), a macOS launchd job, no AI and no network except
the channels you turn on.

```
 +--------------------------------------------+
 |  (!)  Renew the domain                     |
 |                                            |
 |  Registrar auto-renew is off.              |
 |  Due 12 Jan 2027, 10:00 AM IST             |
 |                                            |
 |   [ Done ]  [ Snooze 1 day ]  [ Open link ]|
 +--------------------------------------------+
   in front of every app, with a sound, again every 2h until Done
```
(Screenshot placeholder: add `docs/popup.png` when you have one.)

## Install

    git clone https://github.com/Adiyogi-Technologies/remind-everywhere.git
    cd remind-everywhere
    ./install.sh

This copies `remind.py` to `~/Library/Application Support/remind-everywhere-bin/`, puts a `remind` command in
`~/.local/bin` (add it to your PATH if needed), writes a starter config if you have none, and loads a launchd job
(`dev.remind-everywhere`, every 5 minutes). Use your own label with `LABEL=com.example.remind ./install.sh`.
After editing `remind.py`, run `./install.sh` again.

## Quick start

    remind add "2027-01-12 10:00" "Renew the domain" --body "Auto-renew is off" --link https://example.com --nag 2h
    remind list
    remind snooze r1 1d
    remind done r1
    remind test            # fires a TEST on your default channels

When can be `2027-01-12 10:00`, `12 Jan 2027 10:00 am` or `in 3h`, in the time zone from your config.
Reminders and the nag state live in `reminders.json` in the data directory.

## Config

`~/.config/remind-everywhere/config.json` (or the path in `$REMIND_CONFIG`). It is yours and is not part of this
repo; `examples/config.example.json` is the template.

| key | meaning |
| --- | --- |
| `timezone` | IANA name such as `Europe/London`; default is the Mac's local zone |
| `data_dir`, `log_file` | where reminders and the log live (defaults under `~/Library`) |
| `path_extra` | extra PATH entries for your commands (launchd starts with a tiny PATH) |
| `default_channels` | channels used when `--channels` is not given |
| `popup_give_up_secs` | pop-up closes itself after this long (default 3600); the next nag shows it again |
| `channels` | named channels, see below |
| `server` | optional, see "Server leg" |

## Channels

Each reminder fires every channel it lists. Any channel may set `"max_per_day": N` (per reminder).

- `macos_popup`: notification with sound plus a critical alert in front of all windows with Done, Snooze 1 day,
  Snooze 1 hour or Open link. It never locks the screen.
- `command`: runs any shell command. `{title}`, `{body}`, `{link}`, `{id}`, `{text}` (title, body, link and a
  "mark done" hint) and `{subject}` are replaced by shell-quoted values, so quotes in a title cannot break out.
  Example: `"command": "my-cli send-to-me {text}"`. Anything you can run from a terminal works.
- `email_gmail`: sends via the Gmail API from your own Google OAuth app. You provide `token_file` (JSON with
  `refresh_token`) and `client_file` (the OAuth client JSON, "installed" or "web" format). The token needs the
  `gmail.send` scope (add `gmail.modify` for `remind trash-email`). Create the OAuth client in your own Google
  Cloud project; this repo ships none.

## Nag, snooze, done

With `--nag 2h` the reminder fires at the due time and again every 2 hours until it is marked done (button in the
pop-up or `remind done <id>`). Without `--nag` it fires once. Snooze moves the due time and resets the nagging.
The launchd job runs `remind tick` every 5 minutes, so firing can be up to 5 minutes late.

## Server leg (advanced, optional)

A laptop that is asleep cannot nag. With a `server` section you can also schedule one first message from a
machine that is always on: `remind add ... --server`. You supply a template file (rendered with
`${id} ${minute} ${hour} ${day} ${month} ${tz} ${text_json}`), an `apply_command` that receives the rendered
file on stdin, and a `delete_command` that removes it again when you mark the reminder done. `replaces_first_of`
names the channel the server sends for you, so the Mac skips that channel on the first fire only.
See `examples/config.server.example.json`, `examples/server-cron.template` (plain cron over ssh) and
`examples/server-kubernetes.template.yaml` (Kubernetes CronJob). The server leg does not nag.

## Uninstall

    ./uninstall.sh

Removes the launchd job, the `remind` command and the installed copy. Your config and reminders stay; delete
`~/.config/remind-everywhere` and the data directory to wipe them.

## Security notes

- Gmail tokens are credentials. Keep them outside any repo, `chmod 600`, and scope them to sending only.
  remind-everywhere reads the token, refreshes access in memory, and never prints or rewrites it.
- `command` channels run with your user rights; only put commands you trust in your own config.
- Reminder text is passed to shells shell-quoted, but a server template is rendered as plain text: do not put
  secrets in reminder titles or bodies, since they go to every channel (and the log keeps command output).
- Data and config are plain files in your home folder.

## Tests

    python3 tests/test_remind.py

## License

MIT, see LICENSE.
