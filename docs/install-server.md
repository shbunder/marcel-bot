# Installing the server

The server runs on one computer, Linux or Mac, as a service of your own user. It needs `git` and
[uv](https://docs.astral.sh/uv/); nothing else, and no Docker.

```
make install-server                         the real Marcel
make install-server EDITION=test            the test Marcel, beside it
make install-server EDITION=test OWNER="Ann"   when nobody can type the name of the first member
```

Every value comes from the edition's file in `src/editions/`: the name of the service, the port, and where the data,
the copies and the secrets are.

## What it does

1. It copies the last commit of the branch you are on to `~/.local/share/<service>/versions/` and installs its
   libraries there. What runs never reads the checkout: switching branches later changes nothing.
2. The first time it makes the data folder, the folder for the copies and an empty secrets file that only you can read.
3. The first time it asks your name and adds you as the owner.
4. It starts the service: a systemd user service on Linux, a launchd agent on a Mac. It starts again with the computer.
   Every night at 03:30 it makes a copy of the data.
5. Last, it shows the link that pairs your first device, in a terminal also as a code to scan.

Installing again puts the new version in place and keeps the data. The command waits until the new version itself
answers: the server names its version at `/health`. When it cannot be started, or does not answer within 90 seconds,
the version before runs again and the command ends with an error that says where the log is.

One case is different: the new version keeps the data in another way (the number in `src/server/data-form`) and does
not start. It may have changed the data, so the version before is not started and the service stays stopped. The
error says which copy to put back in the data folder and which commit to install again.

The real edition is careful: from another branch than `main` it asks first, it makes a copy of the data before a new
version starts, and it asks again when the way the data is kept has changed (the number in `src/server/data-form`).

## After installing

- **The key of the AI** goes in the secrets file the command named, one `NAME=value` on a line, such as
  `ANTHROPIC_API_KEY=...`. Then run `make install-server` again. Without a key Marcel runs, and answers each message
  with one sentence that says the key is missing.
- **Which AI**: Marcel answers with three models: a quick, a normal and a deep one. Without a setting these are the
  usual three Claude models, with the key above. `MARCEL_MODEL=provider:model` in the secrets file makes that model the
  normal and the deep one, and `MARCEL_JOB_MODEL` the quick one, when it is of the same provider. The start says in the
  log which model each level has. A conversation, a job and a helper's task use the normal one, a look on the web the
  quick one; when a model cannot answer, the next one down does. No key is ever written to the log.
- **More AI accounts**: the owner and parents change the accounts in the app, in the settings of the family: each
  account's provider and three models, and for each member the account, the levels, the daily limit and the web.
  After the first save there, `MARCEL_MODEL` and `MARCEL_JOB_MODEL` are not used any more. The key of an account
  is never typed in the app: put `MARCEL_KEY_<NAME>=...` in the secrets file, the account's name in capitals, such as
  `MARCEL_KEY_WORK`, and run `make install-server` again. The settings say for each account whether its key is
  there. The accounts are kept in `ai.json` in the data folder; when that file is broken nobody is answered, and
  the log says which line is wrong.
- **A long conversation** is summarised for the model, and every message stays to read. Anthropic writes the summary
  for the Claude models it does that for (Opus and Sonnet from 4.6, Haiku 5.5); for every other model Marcel writes
  it, with the model that answers. A member who moves to another provider and back keeps the conversation: the
  summary moves along as words.
- **Other devices** reach the server at the address they are given. On another computer than the server that address
  must be https: put what gives you https in front of the port. To listen on more than this computer, set
  `MARCEL_HOST=0.0.0.0` in the secrets file; to make pairing links with your own address, `MARCEL_PUBLIC_URL=https://...`.
- **A member's next device** needs no link from you: the new device shows a code, and the member scans or types
  it in the app on a device of theirs that is signed in already. The code works for ten minutes.
- **Members**: `<service> members list`, `<service> members add "Ben"`, `<service> members another-phone ben`. The
  command is in `~/.local/bin`.
- **A copy now**: `<service> backup`.
- **The log**: `journalctl --user -u <service>` on Linux, `~/.local/share/<service>/server.log` on a Mac.
- **On Linux** a user's services stop when they log out, unless lingering is on. The command says so when it is
  off, with the one line that turns it on.

## What was tried

On Linux the command was run for real, with the test edition. The Mac half (launchd) is tested only against a
stand-in for the computer: it has not run on a Mac yet.

## Taking it away

`make uninstall-server` (or with `EDITION=test`) stops the service and removes the program. The data, the copies and the
secrets file stay.
