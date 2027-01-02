# The Mac app

One window, from left to right:

1. **The strip**: one avatar for each place. Marcel first, with the look you gave it, then each of your projects
   with its sidekick's animal, then a plus that starts a new project. With more projects than fit, the places
   scroll and the plus stays in sight.
2. **The list** of the place you chose. For Marcel: "This Mac", and "Lent folders" and "Devices" once this Mac is
   signed in. For a project: "About".
3. **The middle**: what the chosen line opens.
4. **The talk**: the conversation, with the animal on top. It is the iPhone's own conversation screen, from the same
   code (`../MarcelChat`). With a project chosen it is the talk with that project's sidekick.

The list folds away with ⌘B and the talk with ⌥⌘B, also from the View menu and with the two buttons in the bar on
top. The window remembers what was folded away.

## Signing in

A Mac that is not signed in shows the sign-in in the middle, under "This Mac". There are two ways
(docs/contract.md, "Signing in"):

- **With another device**, for a member who uses Marcel already. The field holds the server's address, filled in with
  the one the app was built for. "Show the code" shows a code as a picture and as eight letters. On a device that is
  signed in, open Devices, choose "Let a new device in" and scan or type the code. The Mac waits, and is signed in as
  soon as you said yes there.
- **With a pairing link** from the person who runs Marcel at home, pasted under "Or with a link". This is how a
  member's first device signs in.

An address on another computer must begin with `https://`; the app says so when it does not.

Signed in, "This Mac" shows the server and has "Sign this Mac out". **Devices** lists your devices, this one marked,
signs another one out, and lets a new one in: type the new device's code, read which device asks and its code under
"Is this you?", and say yes or no. A Mac has no camera for this; the code is typed.

Signing another device out by pressing "Sign out" in the Mac's own window has not been tried in the real app: a
terminal cannot press that button. The same screen was tried on the iPhone, and what it then asks the server is
tested.

When the server no longer knows this Mac, because it was signed out on another device, the Mac removes its sign-in
and asks to sign in again.

### Where the sign-in is kept

In one file in the app's own folder: `~/Library/Containers/<the app's id>/Data/Library/Application Support/sign-in`.

- **Why a file.** The app is signed for this Mac only, with no Apple account. Such an app cannot use the Keychain an
  iPhone uses, and the Mac's older Keychain would ask for the Mac's password after every new install. Both were tried.
- **What protects it.** Only your user may read the file. macOS keeps other apps out of this app's folder, and asks
  you before one reads it. The disk's own encryption covers it when that is on. The file is left out of Time Machine
  backups, so the sign-in does not end up on another disk; a Mac put back from a backup asks to sign in again.
- **What does not.** A program that you run outside any such limit, and that you let into the app's folder, can read
  it. The Keychain would stop that as well.
- **What limits the harm.** The sign-in is this one Mac's. Any other device of yours ends it under Devices, with
  "Sign out".
- It is written whole or not at all, and it is never written to a log, an error or a picture.

On the iPhone the sign-in is in the Keychain, as before.

**The conversation is kept there too.** So that it can be read without the server, the app keeps a copy of the
conversation in the same folder (`…/Application Support/Conversation/conversation.json`). Only your user may read it
and its folder, and it is left out of backups. It goes when this Mac is signed out.

**What does not work yet.** "Your Marcel" (look and name, behaviour, connections) is not behind the avatar on a Mac,
and the side chats have no place in the window. The strip has no button for settings, because it would do nothing
yet. A project cannot be changed or deleted in the app yet. The middle of the bar on top is kept free for the field that finds things (⌘K).
A short conversation stands at the top of the talk, not at the bottom as on the iPhone.

It is written in Swift 6 and SwiftUI for macOS 15 or later. To build it you need a Mac with Xcode.

## Projects

A project is one thing you work on, with a sidekick of its own that reads the folders lent to it
(docs/contract.md, "Projects").

- **"About"** says what the project is for, lists its folders with which Mac each is on and whether that Mac is on
  now, and lists what waits for a Mac that is off. "Cancel" takes one of those away, with no second question.
- **The talk** at the right is with the sidekick. A question about a folder whose Mac is off is answered at once,
  kept by the server, and answered by itself when that Mac is back.
- A project that changes, also on another device, changes here by itself. One that is deleted leaves the strip.
- The project's conversation is asked of the server only while its talk shows: the server takes a device that was
  given it as one that showed it, and sends that device no notification.

This Mac is "this Mac" on these pages; another Mac has its name.

### Making a project

The plus in the strip opens one form, with no list beside it:

- **Name**, and **what it is for**, which may stay empty.
- **Its sidekick**, ready before you choose anything: an animal that neither your Marcel nor another of your
  sidekicks has, with a name of its own. "Another animal" opens the fifteen. The name follows the animal until you
  type one. The sidekick talks the way your Marcel does.
- **Folders from this Mac**: the ones you lent, to tick. "Choose another folder…" opens macOS's folder window; the
  folder you choose there is lent by that, and ticked. A folder you lent on "Lent folders" is in the list without a
  tick. A folder that cannot be lent says why, under the list. The sidekick reads only the folders you tick, and
  cannot change anything in them. A project can also have none.
- **Make the project** is the one button with a colour. It needs a name. Return goes to the name while there is
  none.

What you typed stays until the project is made: also when the server refuses the name or cannot be reached, and
when you go to another place and come back. Pressing twice makes one project. So does pressing again after an
answer that got lost on its way: each form has a word of its own (`request`) that goes with every try, and the
server then gives the project of the first try. What you changed in the form between the two tries is sent after
it. Made, the project is in the strip and chosen, and the talk with its sidekick is open.

## Deleting a project

A project's page ends with "Delete this project…". One question comes first. It says what goes: the project, the
talk with its sidekick and what waits in it, for good. And what stays: the folders on the Mac, as they are and
still lent. After "Delete the project" the project is out of the strip and the window shows Marcel. A delete that
did not work leaves the project and says why, above the button.

## Settings

Under Marcel's place, "Settings" shows your own settings (docs/contract.md, "Settings": the file `mine`). A
project's settings stand on its own page, under what waits: its name, what it is for, and its sidekick's name,
tone and AI. Changing a project is done there, and what it is for stands there only.

Each setting is one line of a list: its short name on the left ("Tone", "Light or dark"), which the server gives,
and its value on the right, grey when it is the normal one and dark when it was changed. A long value is cut on
its line; at the largest text it stands under the name instead. A tap opens the setting where it stands, and the
one that was open closes; leaving the page closes it too. Open, it shows the server's own line, as in the file it
comes from, and under it:

- **A choice** (the look, the language, the tone, which AI): the choices side by side, the chosen one dark. The
  choices the app knows have its own words ("Same as this device", "Nederlands", "Playful", "Quick"); a value it
  does not know, such as an exact model, stands first as the server gives it. More than four, such as the
  eight AI companies, go on in a next row where they do not fit on one line, in even rows (three, three and two on
  an iPhone), here and on the page of a new account. Each is as large as any other choice. Where not even two fit
  beside each other, at the largest text, each has a line of its own.
- **Words, a number or times**: a field. "Save" appears once it differs from what is saved; Return saves too. A
  number is digits with at most one comma or point and two digits behind it; anything else is sent as typed, and
  the server says what is wrong. An empty number is "No limit", and says so before it is saved.
- **Yes or no**: two choices, "Yes" and "No", the chosen one dark. **Some of a list**: the choices, each on or
  off.
- **One that only shows how things are** has its line and no control. One whose value this version of the app
  cannot read says so, and stays in the list.

Under those stands what a wrong value can do (cost money, show something to somebody else, send something), and,
for a setting that was changed, "Back to normal" in grey words.

**A page is quiet.** It shows a line for what was changed, first, and for what a wrong value can do harm with,
which is always on a page. The rest is there when you look for it: "And 4 more" under the list, or the field that
finds a setting. What needs you is open without a tap, and a tap does not close it: a mistake, in the server's
words; a value that was not saved; one somebody else saved meanwhile; words in a field that are not saved yet; and
a setting that only shows how things are and is not as it should be, such as an account whose key is not on the
server.

**The field on top** (⌘K) finds a setting by its short name, the words of its line, its key in the file, its
value or its choices, in the file's words and in the words on the buttons ("nl" and "Nederlands"), in your own
file and in every project's. What it finds is in the middle, a line each under the name of its file, to open and
change right there. Escape empties the field; so does going to another place.

**As a file.** "As a list" and "As a file" show the same settings: the file is JSON with the server's line above
each setting, as the server writes it from the values. Type in it and "Save the file" sends the whole text. What
you type stays as you type it: a quote stays a straight quote, and nothing is corrected. What
is wrong comes back all together, each with the number of its line and that line itself, in the server's words;
nothing is changed then, and what you typed stays. What you are typing stays as well when you go to the list,
another page or the field on top, and when the file changes elsewhere meanwhile. Whenever the file is no longer
the one you started from, what was saved stands under what you typed, and two buttons say what becomes of both;
nothing is sent until you choose.

**Not saved.** A choice whose save did not arrive goes back to what the server has, and says beside it
what was not saved and why, with "Try again". A field keeps your words, with the reason beside it.

**Saved by somebody else meanwhile.** Only when somebody else changed this very setting. What you gave stays, what
is there now stands beside it, and two buttons each say what becomes of both values: save yours over theirs, or
leave theirs and drop yours. Nothing is sent until you choose. The same when a setting changes elsewhere while you
are typing in it. When somebody saved another setting of the file, yours is sent again by itself; and settings
you change one right after the other are saved one after the other.

**The look** (`look`: `device`, `light` or `dark`) is the one setting the app itself follows. It is remembered on
the device, so the app starts in it, and forgotten when the device signs out.

A name, a tone and an AI have one value, whichever door changed them: saved here, Marcel's show in the
conversation and a sidekick's on its project at once, and what is saved on another device shows here by itself.

**The family's settings** follow your own on the same page, for the owner and parents only (the server names
the file `family` for nobody else).
The page shows first what most parents change, under each member's name: how many dollars they may spend in a
day ("No limit" when empty) and whether Marcel may search the web for them; and whatever was changed. A line's
name says what, not whose ("Dollars a day"): VoiceOver says the member or the account with it. "And 9 more" shows the rest on the same page, in the server's own order:

- **An account**, under its name: which AI company it is with, the model behind each of its three levels, whether
  it costs nothing, and whether the server has its key, which is only shown.
- **A member's** account and the levels they may use.
- **"Take “work” away…"** asks once, and says who uses the account now. An account in use, and the last one, the
  server refuses in its own words.
- **"Add an account…"** opens a page of its own: a name (1 to 20 small letters or digits, starting with a letter),
  the company, and a model for each level for who wants to give one. What the server refuses stands there, above
  the button, in its words.

Above each group stands the name the server gives for it: a member's, or an account's. An account whose key the
server does not have is in sight at once, with the server's own sentence about what to do.
"As a list" and "As a file" are there for the family's file too.

## Lent folders

A Mac that is signed in can lend folders to its member's Marcel. "Lent folders" in the list shows them.

- **Lend a folder…** opens macOS's own folder window. The folder you choose there is lent.
- **Read only.** Marcel can list, read and search what is in a lent folder. It cannot change, add or delete
  anything: the app has no permission to write there.
- **Take back** stops it at once, also for a request that is under way.
- **What is skipped.** The usual places for keys, such as `.env` files and SSH keys, by their name and place
  ([../MarcelLink/README.md](../MarcelLink/README.md) has the list). Everything else in the folder can be read,
  also a password you wrote in a document.
- **A whole home folder or a whole disk** is lent only after one more question.
- **A folder in iCloud Drive or Dropbox** can be lent. A file that is only in the cloud, and not on this Mac, is
  not fetched: Marcel is told it is not on this Mac.
- **Only while the app is open.** Marcel reaches the Mac over a link the app keeps open. The page says whether
  Marcel can reach this Mac now. When the app is closed, a project keeps what it wanted to read as work that
  waits.
- **Signing out takes every folder back.** After signing in again, lend them again.
- A folder that was moved or renamed stays lent. One that was deleted, or whose disk is not connected, says so in
  the list.

"Devices" says of each device what it lends and whether it is on now.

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

macOS keeps the app inside a folder of its own (the App Sandbox). It may do two things outside it:

- reach the server over the network;
- read a folder you chose in the folder window under "Lent folders", and find it again after the app opens again.
  Never write to it. macOS writes this as two lines in `Config/Mac.entitlements`.

It cannot read any other file of yours. Plain `http` works for a server on this same Mac without any exception; the app
itself refuses plain `http` to another computer. Each further permission is added when the part that needs it is built;
`scripts/test_project.py` fails when one is added by the way.

## Commands

Run them from the top folder.

| Command | What it does |
|---|---|
| `make -C src/apps/mac app EDITION=test` | Builds the app |
| `make -C src/apps/mac run EDITION=test` | Builds and opens it from where it was built, without installing |
| `make -C src/apps/mac run EDITION=test ARGS="-MarcelDemo YES"` | The same, with a made-up conversation and made-up devices, and no server |
| `make -C src/apps/mac test` | The window's tests and the link's (`../MarcelLink`), on this Mac. No simulator |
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

`make -C src/apps/mac test` runs the window's 69 tests: what the window shows and remembers, what it lends, what
it reads about itself, and forty-four pictures of the window in light and dark (not signed in, waiting with its
code, a conversation, the lent folders, the devices, letting a device in, a project, making a project, a folder
the form refused, a delete that failed, the settings as a list and as a file, a mistake at its line, a file saved
meanwhile, what the field on top found, a parent's settings with the family's, what can stand under a setting,
many projects, a part
folded away, the smallest size).
Then it runs the 86 tests of `../MarcelLink`: what a lent folder gives and refuses, and the link itself.

The pictures are in `Window/Tests/MarcelWindowTests/__Snapshots__` and match one macOS version, the one in
`runtime.txt` there. On another version the picture tests stop and say so: record them again and look at them.

## Looking at the real app from a terminal

A terminal may not be allowed to see the screen, or to press a button in an app. A debug build has switches for that.
Start it with `open -n -W "<the app>" --args <switches>`, or run the program inside it to read what it prints.

| Switch | What it does |
|---|---|
| `-MarcelPicture <name>` | Saves a picture of the window as `<name>.png` in `~/Library/Containers/<the app's id>/Data/tmp/` and closes the app |
| `-MarcelPictureAfter <seconds>` | How long to wait before that picture. Two seconds when left out |
| `-MarcelServerAddress <address>` | The address field starts with this server, not the edition's |
| `-MarcelShowCode YES` | A Mac that is not signed in asks for its code at once, and prints `code: <the code>` |
| `-MarcelLend <folder>` | Once signed in, lends this folder as if it was chosen in the folder window, and prints `lent: <its id> <its name>`, then `link: on` when Marcel can reach the Mac. Only a folder the app may read already: one in `~/Library/Containers/<the app's id>/Data/tmp/` |
| `-MarcelPage <page>` | Once signed in, opens a page: `thisMac`, `lentFolders`, `devices` or `settings` |
| `-MarcelDemo YES` | A made-up conversation and made-up devices, with no server. Nothing is stored |
| `-AppleInterfaceStyle Dark` | macOS's own switch: the window in dark |

**Give every switch a value**, also `YES` where it needs none. macOS reads a switch without a value as taking the next
word, and a word left over as a file to open: the app then starts with no window.

All of these are left out of the app that is installed.

### Both apps and a server together

This was tried on one Mac, with nothing installed:

```sh
cd src/server && uv run python -m tests.support.stand_in_backend --port 7466     # prints a pairing link
export MARCEL_SIMULATOR="Marcel Bot Tests"
python3 src/apps/ios/scripts/hands.py launch --fresh -- -MarcelNoLock -MarcelPairingLink "<the link>"
"src/apps/mac/.build/xcode-test/Debug/Marcel Bot Test.app/Contents/MacOS/Marcel Bot Test" \
  -MarcelServerAddress http://127.0.0.1:7466 -MarcelPicture signed-in -MarcelPictureAfter 150 -MarcelShowCode YES
```

Go through "Create your Marcel" on the phone ([docs/testing-the-app.md](../../../docs/testing-the-app.md)), then tap
the avatar, Devices, "Let a new device in", type the code the Mac printed, Continue, "Yes, let it in". The Mac's
picture then shows the phone's conversation and avatar.
