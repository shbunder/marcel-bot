# The Mac app

One window, from left to right:

1. **The strip**: one avatar for each place. Today that is Marcel. A project will add its sidekick's animal here.
2. **The list** of the place you chose. Today it has one line, "This Mac".
3. **The middle**: what the chosen line opens. "This Mac" says which Marcel this app is, its version, the server it
   looks for, and that it is not signed in yet.
4. **The talk**: the conversation, with the animal on top. It is the iPhone's own conversation screen, from the same
   code (`../MarcelChat`).

The list folds away with ⌘B and the talk with ⌥⌘B, also from the View menu and with the two buttons in the bar on
top. The window remembers what was folded away.

**What does not work yet.** You cannot sign in on a Mac, so the talk only says so: nobody answers. Signing in is
step 3 of [the plan](../../../docs/plan.md). The strip has no button for a new project and none for settings,
because neither does anything yet. The middle of the bar on top is kept free for the field that finds things (⌘K).

It is written in Swift 6 and SwiftUI for macOS 15 or later. To build it you need a Mac with Xcode.

## What is here

```
MarcelMac.xcodeproj  the app project, one target
App/                 the app itself: it opens the window, nothing more. The two icons
Window/              everything in the window (package MarcelWindow), with its tests and pictures
Config/              the Info.plist additions and what the app may do on this Mac (Mac.entitlements)
scripts/install.py   puts the app in Applications, or takes it away
scripts/icon.swift   makes the Mac icons from the iPhone's
```

The app has no tests of its own, so code that needs tests goes in `Window/`.

## Installing

From the top folder:

```sh
make install-mac-app EDITION=test     # the test Marcel
make uninstall-mac-app EDITION=test
```

Without `EDITION=test` it is the real Marcel. What is installed is the branch you are on.

- **Where it goes.** `/Applications`, or `Applications` in your own folder when you may not write there.
- **Installing again** replaces the app where it is. If it was open it is closed first; open it again yourself.
- **Its data stays**, also when you take the app away. It is in `~/Library/Containers/<the app's id>`.
- **Only this Marcel is touched.** An app is replaced or removed only when it has this edition's own id. Another app
  with the same name stays, and the install stops and says so. The two editions never touch each other.
- **The real Marcel asks first** when you are on another branch than `main`. With nobody to answer, it installs
  nothing.
- **No Apple account is needed.** The app is signed for this Mac only: build it on each Mac that uses it.

## What the app may do on this Mac

macOS keeps the app inside a folder of its own (the App Sandbox): it cannot read your files. It may reach the server
over the network, and nothing else. Each further permission is added when the part that needs it is built;
`scripts/test_project.py` fails when one is added by the way.

## Commands

Run them from the top folder.

| Command | What it does |
|---|---|
| `make -C src/apps/mac app EDITION=test` | Builds the app |
| `make -C src/apps/mac run EDITION=test` | Builds and opens it from where it was built, without installing |
| `make -C src/apps/mac run EDITION=test ARGS=-MarcelDemo` | The same, with a made-up conversation in the talk and no server |
| `make -C src/apps/mac test` | The window's tests, on this Mac. No simulator |
| `make -C src/apps/mac record` | Records the window's pictures again after a change to how it looks, then checks them |
| `make -C src/apps/mac strings` | Fails for any text of the window without Dutch |
| `make -C src/apps/mac test-scripts` | The tests of the install script and of the project's settings |
| `make -C src/apps/mac check` | Builds both editions, then `strings`, `test-scripts` and `test`. `make check-apps` runs it after the iPhone's |
| `make -C src/apps/mac icons` | Makes the Mac icons again from the iPhone's |
| `make -C src/apps/mac clean` | Deletes everything that was built |

Everything that is built goes into `src/apps/mac/.build/`, which git ignores.

Pressing Run in Xcode does not work: the app's names arrive with the build (see "The two editions" in
[../ios/README.md](../ios/README.md)). Build with `make`.

## Tests

`make -C src/apps/mac test` runs 18 tests: what the window shows and remembers, what it reads about itself, and ten
pictures of the window in light and dark (every part, a part folded away, a conversation, the smallest size).

The pictures are in `Window/Tests/MarcelWindowTests/__Snapshots__` and match one macOS version, the one in
`runtime.txt` there. On another version the picture tests stop and say so: record them again and look at them.

## Looking at the real app from a terminal

A terminal may not be allowed to see the screen. A debug build can save a picture of its own window instead:

```sh
make -C src/apps/mac app EDITION=test
open -n -W "src/apps/mac/.build/xcode-test/Debug/Marcel Bot Test.app" --args -MarcelPicture look
```

The picture is `look.png` in `~/Library/Containers/<the app's id>/Data/tmp/`, and the app closes. Put
`-AppleInterfaceStyle Dark` first for dark, and `-MarcelDemo` last for the made-up conversation. Both switches are
left out of the app that is installed.
