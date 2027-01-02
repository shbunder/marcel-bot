# Marcel

One server, an iPhone app and a Mac app. Read `docs/principles.md`, `docs/plan.md` and `docs/contract.md` before you build.

## The four principles

They are the core of the product and come before a feature. `docs/principles.md` says what each asks of a change.

1. **Calm.** The interface is quiet and clear. Nothing asks for attention it has not earned.
2. **Unopinionated.** Marcel does not tell people how to work. We build good parts with good defaults, and every
   default can be changed.
3. **Layered.** Simple in sight, everything within reach: talk first, then a few pages, then the field on top (⌘K) and
   the settings as a file. "Too busy" puts a choice one layer down; it never refuses it.
4. **Trusted.** Firm, whatever the settings say: a person's yes before something is sent, paid or shared, privacy
   between members, honesty about what was done, and a family that owns its data. It comes before the other three.

## Where things go

- `src/server/`: the server (Python, package `marcel_server`).
- `src/apps/`: the Swift packages both apps share, and the two apps, `ios/` and `mac/`.
- `src/contract/`: example messages. The tests of the server and of the apps both read them.
- `src/editions/`: one settings file for the real Marcel (`family`) and one for the test Marcel (`test`).
- `docs/`: for who installs, runs or changes Marcel. Plain words, only what holds today.

Nothing else at the top level.

## Rules

- **The sidekick lives on the server.** A conversation never needs a device to be on.
- **A device decides what it lends.** It checks every request itself. The server never names a path outside a lent folder.
- **No setting of an edition in code.** Name, port, folders, app name and icon come from `src/editions/`.
- **Open standards first**: AG-UI for a conversation, MCP for what a device can do, OAuth's device flow for signing in.
- **The contract changes first.** Change `docs/contract.md` and `src/contract/` in a pull request of their own, then the code.
- **This repository is public.** No secret, no real address, no name of a family member, also not in a test or a commit.
- **No real model in a test.** Tests use a scripted stand-in.

## Working

- Work in a branch, `server/...` or `apps/...`, and open a pull request. The coordinator merges it.
- A pull request that changes what people see answers the six questions of `docs/principles.md` in a few lines.
- Test first. `make check` passes before you ask for a merge. Never lower a limit of a check.
- **Install the test edition only** (`EDITION=test`). The real one is installed by the owner.
- An older Marcel may run on the same computer: ports 7420 and 7421, folders `~/.marcel` and `~/.marcel-test`,
  containers `marcel-agent` and `marcel-test`. Never touch, stop or read them.
