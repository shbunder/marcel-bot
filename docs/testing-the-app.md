# Using the app from the command line

A Claude session (or you) can start the iPhone app in the simulator, read what is on screen, tap, type, scroll and
take pictures, all from the terminal. This is how a session tries the app the way a person would. It works on a Mac
with Xcode, against a stand-in server on the same Mac. It refuses the everyday simulator, which may be paired with
a real Marcel, so a session pairs a simulator of its own with the stand-in. The app it starts is always the test
Marcel (`EDITION=test`), never the real one.

## Once: install AXe

```sh
brew install cameroncooke/axe/axe
```

AXe is a free command-line tool that reads the simulator's screen the way VoiceOver (Apple's screen reader) does,
and taps and types like a finger. `src/apps/ios/scripts/hands.py` wraps it, so you rarely call it yourself.

## Each time

Run these from the repo root.

**1. Use a simulator of your own**, so you do not disturb another session's:

```sh
export MARCEL_SIMULATOR="Marcel Bot Tests"
```

It must already exist: make it once, under that exact name, in Xcode (Window > Devices and Simulators) or with
`xcrun simctl create "Marcel Bot Tests" com.apple.CoreSimulator.SimDeviceType.iPhone-17 com.apple.CoreSimulator.SimRuntime.iOS-27-2`. A name that
does not exist is refused, and nothing is made for it. `hands.py` stops with a message when none is set, or when it is "Marcel Bot Dev": that is the
simulator `make run` uses, and it may be paired with a real Marcel. Only one simulator at a time: the laptop is
short on memory.

**2. Start the stand-in server** in a second terminal, or in the background:

```sh
cd src/server && uv run python -m tests.support.stand_in_backend
```

It is the real server with the tests' stand-in model: it costs nothing and always answers
`Heard <n>. Last: <what you typed>`. It makes a family of one, Tess, in a new empty folder, has no connections,
listens on `127.0.0.1:7466` (`--port` to change it), and prints the link that pairs the app:

```
Pair the app with: http://127.0.0.1:7466/pair#<code>
```

The folder goes when the server stops. To keep its data, name an empty folder yourself with `--folder`.

Copy the whole link, `http://` included. If you opened it in Safari in the simulator, copy it with Share, then Copy
(Share is under the "More" button, the three dots). Safari's address bar leaves out `http://`, also in what you copy
from it, and the app then refuses the link with "That is not a Marcel pairing link." A family's real link starts with
`https://`, which Safari keeps. `hands.py` cannot read the Share sheet: take a screenshot to find Copy on it.

Never pair the app with a real Marcel or use the owner's link or token for testing.

To see what the app does with something that arrives while it is in the background, go to the home screen
(`axe button home --udid <the simulator's id>`) and add a job's note to the conversation of the running stand-in. Its
folder is in the second line it prints:

```sh
cd src/server && uv run python -m tests.support.stand_in_backend --folder <its folder> --add-note "The bins go out tonight."
```

To try a member's several phones (MAR-306), pair a second simulator as Tess with the owner's command on the
stand-in's folder, and start each app with its own stand-in push address, since a simulator gets none from Apple:

```sh
cd src/server && MARCEL_DATA_DIR=<its folder> MARCEL_PUBLIC_URL=http://127.0.0.1:7466 \
  uv run python -m marcel_server.members another-phone tess
xcrun simctl launch <the simulator's id> <the test app's id> -MarcelNoLock -MarcelPushAddress b2b2…b2
```

The test app's id is `MARCEL_APP_ID` in `src/editions/test.env`. The stand-in has no key from Apple: each notification it would send is a line in `<its folder>/pushed`, with the
address of the phone it is for and whether it comes with sound. Hand it to that simulator with `xcrun simctl push` to see it arrive.

To see the app while Marcel is still answering, hold the answers back: 0 lets nothing of an answer come, 1 only its first
words ("Heard 1."). Remove the file to let them go on.

```sh
echo 0 > <its folder>/held
```

To see Marcel ask the phone something, put "my calendar" in a message: the stand-in then asks the phone for the calendar,
and answers as always once it has heard. With "where I am" it asks for the place.
What the phone last answered is in `<its folder>/phone-said`.

**3. Drive the app** with `hands.py`:

| Command | What it does |
|---|---|
| `python3 src/apps/ios/scripts/hands.py launch --fresh -- -MarcelNoLock` | Builds the app, starts the simulator, installs and opens it. `--fresh` removes it first, so it starts at the welcome screen. After `--` come the app's own switches (`src/apps/ios/README.md`, "Development switches"); `-MarcelNoLock` skips Face ID |
| `… hands.py screen` | What VoiceOver reads on screen, one element a line, with the point to tap it: `Button "Connect" (201, 386)`. A table row is one line. A line with `[0 by 0 points: a tap cannot reach it]` is a control with no size. The keyboard shows as one line. `--json` gives everything AXe sees, including what VoiceOver does not read (a table's hidden cells) |
| `… hands.py tap "Connect"` | Taps the element with that label. A field without a label is found by its text, such as its grey example. Part of a label is enough when only one element has it. A straight `'` also finds a curly `’`. Waits up to 10 seconds for it to appear (`--timeout`); if it never does, it says so and prints the screen |
| `… hands.py type "Hello"` | Types into the field that has focus. Tap the field first |
| `… hands.py wait "Heard 1."` | Waits until the words are on screen, up to 10 seconds (`--timeout`) |
| `… hands.py scroll up` / `scroll down` | Moves the screen by about a quarter |
| `… hands.py screenshot <file.png>` | Saves a picture of the screen |
| `… hands.py stop` | Shuts the simulator down. Do this when you are done |

Every command exits with 0 when it worked and 1 when it did not, so a list of them stops at the first problem.

## The iPhone and the Mac together

To try signing a Mac in with a code that the phone lets in, start the stand-in server and the phone as above, and the
Mac app with its own switches: [src/apps/mac/README.md](../src/apps/mac/README.md), "Both apps and a server
together". The phone's part is: tap the avatar, `Devices`, `Let a new device in`, type the code, `Continue`,
`Yes, let it in`. Wait a second after the avatar before you tap `Devices`: a tap while "Your Marcel" still slides in
is lost.

## An example: from a fresh install to a first answer

```sh
hands() { python3 src/apps/ios/scripts/hands.py "$@"; }
hands launch --fresh -- -MarcelNoLock
hands tap "Type the link"
hands tap "Link to your family's Marcel"   # the link field
hands type "http://127.0.0.1:7466/pair#<code>"
hands tap "Connect"
hands tap "A golden giraffe with chestnut patches and a bow"   # "Create your Marcel", step 1 of 3: the look
hands tap "Continue"
hands tap "Continue"                  # step 2, the name
hands tap "Start talking"             # step 3, the tone
hands tap "Don't Allow"               # iOS asks about notifications
hands tap "Message to Marcel"
hands type "Hello from the tester"
hands tap "Send"
hands wait "Heard 1. Last: Hello from the tester"
hands screenshot first-answer.png
hands stop
```

A pairing link works once. For another run from a fresh install, start the stand-in server again for a new link.

## The thirty-one fixed journeys

Thirty-one journeys through what a member does most, and what would hurt most when broken. Run them after a change
to the app. They are not part of `make check`. One command runs them all, from the repo root:

```sh
make -C src/apps/ios journeys
```

Before you run it:

- **Install four things:** Xcode, AXe ("Once: install AXe" above), `uv`, the tool that runs the server's Python
  (`brew install uv`), and `ffmpeg`, which the bounce journey uses to make its pictures of a spring back
  (`brew install ffmpeg`). In a fresh copy of the code, `uv` first downloads the server's libraries by itself, so the
  first journey needs the internet and takes longer.
- **Skip the steps under "Each time".** The journeys choose their own simulator and start their own servers. If you
  did step 1 in this terminal, run `unset MARCEL_SIMULATOR` first, or they run in "Marcel Bot Tests".
- **"Marcel Bot Dev" may stay on.** The journeys do not touch it, and they pass next to it. Any other simulator that is on
  may belong to another session: do not shut it down, but wait until that session is done, because the laptop is short
  on memory.
- **Never two runs in one simulator.** Every copy of the code uses "Marcel Bot Journeys", so two sessions that run the
  journeys at once get in each other's way. Tried: started together, the second stopped with "Unable to boot device in
  current state: Booted". Started a little later, the first failed because the app would not open, then shut the
  simulator down, and the second failed too, after three minutes. Wait for the other run to end. If you cannot wait, give yours a simulator of
  its own, which must already exist (see "Use a simulator of your own" above):

  ```sh
  MARCEL_SIMULATOR="Marcel Bot Journeys 2" make -C src/apps/ios journeys
  ```

It builds the app, then plays each journey and says for each whether it passed:

```
PASS   1 first-answer         From a fresh install to a first answer (17 s)
FAIL   7 out-of-reach         A message the home server never got can be sent again (52 s)
      "Heard 1. Last: Are you there" is not on screen after 10 s.
      On screen:
      …
      Picture: src/apps/ios/.build/journeys/07-out-of-reach.png
…
27 of 29 journeys passed.
```

A journey that fails says which step, prints what was on screen, and leaves a picture. It exits with 1 when any
journey failed. All thirty-one take about twenty minutes, and half an hour on a Mac that is busy with other work.
A journey that fails on a busy Mac may only have been too slow: run it again by itself before you look further.

One of them, `in-dutch`, starts the app as on a phone set to Dutch (`-AppleLanguages (nl)`) and walks from pairing
to a first answer, "Your Marcel", Look and name, This phone, Connections and a message that could not be sent. On each
screen it fails on any English text from the app's catalogs, and keeps a picture of it in
`src/apps/ios/.build/journeys/in-dutch/` for whoever reads the Dutch. iOS's own questions and the keyboard stay in the
simulator's language, and the stand-in model answers in English: neither is the app's text.

- **Its own server for each journey.** Each one starts a new stand-in server on a free port, in a new empty folder,
  and stops it afterwards. Its log is next to the pictures, in `src/apps/ios/.build/journeys/`. Nothing touches a
  real Marcel, and no real model is used.
- **Its own simulator.** "Marcel Bot Journeys", which must already exist (make it in Xcode once), unless `MARCEL_SIMULATOR` names another. It refuses
  "Marcel Bot Dev". It shuts the simulator down at the end (`--keep` leaves it running).
- **Out of reach on purpose.** Between the app and the server sits a small relay. Closed, nothing answers on its port,
  as when the home server is unreachable. The server keeps its data, so the message can be sent once it opens again.
  The relay can also keep the answers back: the server gets the message and the app does not know.
- **iOS asking about notifications** gets "Don't Allow" whenever it comes. No journey is about notifications.

| Command | What it does |
|---|---|
| `make -C src/apps/ios journeys JOURNEYS="comes-back 9"` | Only these, by name or number |
| `python3 src/apps/ios/scripts/journeys.py --list` | Where each starts, what it does and what must be on screen |
| `python3 src/apps/ios/scripts/journeys.py --table` | The same as the table below. Paste it here after you changed a journey |
| `python3 src/apps/ios/scripts/journeys.py --no-build` | Uses the app as it was last built |

| # | Journey | Starts | Does | Must be on screen |
|---|---|---|---|---|
| 1 | first-answer | The app never installed | Copy a message with the link, tap Paste once, "Create your Marcel" as offered, say "Hello from the tester" | First Marcel's two lines, "Hi, I'm Marcel, your own assistant. …" and that its picture can be tapped, without a pointer to Connections, since this family has nothing to connect; then "Heard 1. Last: Hello from the tester" |
| 2 | refused-links | The app never installed | Type a link with a made-up code, then a plain-http link to another machine | "This link no longer works. Ask for a new one." with the link still in the field, then "This link starts with http://, which is not safe. …" |
| 3 | your-own-marcel | Just paired | Tap the yellow duck in the grid, name it Juno, choose Playful, then tap the avatar | "Message Juno…" in the field and "Hi, I'm Juno, …" as the first message; "Your Marcel" shows Juno, "Look and name, Duck" and "Behaviour, Playful" |
| 4 | comes-back | Paired, in the conversation | Say "Remember this", close and open the app, say "And this"; type "Not sent yet", go to the home screen, a job's note arrives, tap the icon | Both earlier lines, then "Heard 2. Last: And this"; after the icon the note "The bins go out tonight.", and "Not sent yet" still in the field |
| 5 | side-chats | Paired, in the conversation | Tap Side chats, start a new side chat, say "Side note"; go back to the list, then to the conversation, then open the side chat again. Then a message is sent and, while it is answered, the conversation is pulled up past its end (the list must not open); once answered, pulled up again (the list opens), and back. The message box is tapped, then the conversation is dragged down: the keyboard goes and the bar comes back. Last, the same at the largest text size | "Heard 1. Last: Side note" in the side chat; the list holds it, as a sheet with the avatar above it; the conversation does not show it; the list opens by the pull once the answer is in, and the conversation is where it was after it; the bar goes with the keyboard and comes back by a drag down, the reply does not move; all of it works at the largest text size |
| 6 | side-chat-delete-and-send | Paired, in the conversation | Tap Side chats, start a side chat, say "Plan note"; out of reach, tap "Send this to the conversation" under the answer, back in reach, "Try again"; open the conversation and tap the note. Then open the side chat, delete it with the bin and tap "Undo", open it again; back to the list, a job's note comes in from the backend while the list shows, then open the conversation; delete the side chat again and wait for the undo window to end; restart the app; open the conversation and tap the note | "From your side chat · Plan note" once above the message box, "Sent to the conversation"; the note opens the side chat; after Undo the side chat is back with "Heard 1. Last: Plan note"; after the window and a restart it is not in the list; the note is still there and tapping it opens nothing |
| 7 | out-of-reach | Paired, in the conversation | The home server goes out of reach; say "Are you there"; it comes back; tap "Try again" | "That didn't work. Your message is kept on this phone…" and "Can't reach Marcel at home…", which goes away by itself while the message stays, then "Heard 1. Last: Are you there" |
| 8 | kept-after-restart | Paired, in the conversation | The home server goes out of reach; say "Do not lose me"; close and open the app | The message, "That didn't work…" and "Try again" |
| 9 | rename | Paired, in the conversation | Avatar, Look and name, Name: Pip, Save, Back; close and open the app; say something | "Your Marcel" under the name Pip, "Message Pip…" before and after closing the app, then an answer |
| 10 | connections | Paired, in the conversation | Avatar, Connections, Back, Back | "No connections yet. The person who runs Marcel at home adds them." (the stand-in has none); the first Back shows "Your Marcel" again, the second the conversation |
| 11 | disconnect | Paired, in the conversation | Say something, then avatar, This phone, check the server, Sign this iPhone out, Sign out; close and open the app | The backend's address beside Server, then the welcome screen, also after opening again; the backend lets the phone in no longer, and the app's Caches folder holds nothing of what was said or of the token |
| 12 | find-old | Paired, in the conversation | Say "The very first note" and 9 more, scroll up, go to the home screen and back; close and open the app, scroll up | "The very first note" is still in sight on coming back; after opening again it is out of sight, then it and its answer come into sight |
| 13 | closed-while-sending | Paired, in the conversation | The home server goes out of reach; say "Nora has swimming at five"; close and open the app before it gives up; the home server comes back; tap "Try again". Then say "And bring a towel" while no answer gets back to the app; close and open the app | The message, "That didn't work…" and "Try again", then "Heard 1. …". The second message shows once, with "Heard 2. …" and without "That didn't work" |
| 14 | opened-out-of-reach | Paired, in the conversation | Say "Nora has swimming at five"; the home server goes out of reach; close and open the app; the home server comes back. Once more, and say "Are you back" before it comes back; tap "Try again" | "Heard 1. …" with "Can't reach Marcel at home…", which goes away without touching anything. The second time "Heard 1. …" too, then "Heard 2. Last: Are you back" |
| 15 | left-during-an-answer | Paired, in the conversation | Say "Think about Saturday" while answers are held back; go to the home screen and tap the icon; close and open the app; half the answer comes; to the home screen and back; the rest comes | "answering" and the message, once, every time; then the message above its answer |
| 16 | stop-a-reply | Paired, in the conversation | Say "Tell me a long story" while the answer is held after its first words; tap "Stop"; say "A short one then"; close and open the app | Stop in place of Send while it answers; "Heard 1." with "You stopped this reply." under it, Send again, then "Heard 2. Last: A short one then"; after opening again the stopped reply is still there, and never its rest; each time the greeting and the message once |
| 17 | phone-answer-lost | Paired, in the conversation | Say "What is in my calendar"; the home server goes out of reach while iOS asks about the calendar and the reminders; refuse both; the home server comes back; tap "Try again". Then say "And in my calendar tomorrow"; close and open the app while iOS asks again; refuse it; tap "Try again"; close and open the app | Each message once, with "That didn't work…" and "Try again"; then, once, above "Heard 1. Last: What is in my calendar" and "Heard 2. Last: And in my calendar tomorrow" |
| 18 | where-you-are | Paired, in the conversation | Ask "Is it dry where I am" with the location refused; ask with it allowed, without a position; ask while iOS's location service does not respond; ask with a position while iOS's service for town names does not respond | The phone tells Marcel within 15 seconds: not allowed; no position, twice; the position with an unknown place. After each, Marcel's answer |
| 19 | find-then-hand-off | Paired, in the conversation | Anna, Hanna and Bob in the contacts. Say "Find Anna" with the contacts refused; then, allowed, "Text Anna I am late"; come back to the app from Messages | The phone tells Marcel "The member has not allowed Marcel to see their contacts.", then Anna Aerts and her number, and nobody whose name is not Anna, then that it opened a message to her, not sent; Messages shows "I am late"; after each, Marcel's answer |
| 20 | bounce-past-the-end | Paired, in the conversation | Say 14 notes; then, at slow, medium and fast speeds, drag the list 80 points past its end and let go, the last three after a scroll up first; the spring back is recorded each time | Each run rests where it rested before the drag, and its last frame is the list at rest again. Every frame of the spring back is kept under .build/journeys/bounce, with a sheet of them |
| 21 | read-out-of-reach | Paired, in the conversation | Say "The very first note" and 9 more; the home server goes out of reach; close and open the app, scroll up; the note "The bins go out tonight." reaches the conversation; the home server comes back, goes out of reach; close and open the app | The newest messages with "Can't reach Marcel at home…"; "The very first note" and its answer after scrolling up, still in sight once the home server is back; after opening again the note, once |
| 22 | asked-first | Paired with a backend whose connection asks first | Say "Mail Ann about Dinner on Friday"; close and open the app; tap Send twice; close and open the app. Mail Bob while no answer gets back to the app, close and open the app. Mail Cas and tap No. Mail Dee with a subject written to trick the question, tap No | "Needs your yes" with the whole mail, also after opening again; "Sent." and "You said yes." with one mail sent; Bob's mail sent once; "All right, I did not send it." with "You said no."; the tricky subject as one quoted value; two mails sent in all |
| 23 | in-dutch | The app never installed, in Dutch | Type the link by pasting it, "Create your Marcel", say "Hallo van de tester", open "Your Marcel", Look and name, This phone, Connections, then say "Ben je daar" while the home server is out of reach | Each screen in Dutch, with no English text of the app's catalogs on it; a picture of each under .build/journeys/in-dutch |
| 24 | let-a-device-in | Paired, in the conversation; a Mac the runner plays shows a code | Avatar, Devices, "Let a new device in", type the Mac's code, Continue, "Yes, let it in", Done, "Sign out" beside the Mac, Sign out | "Is this you?" with the Mac's own name and its code, letter by letter; the Mac is signed in only after the yes; it shows in Devices; after signing it out the backend no longer knows its sign-in and it is gone from the list |
| 25 | sign-in-with-a-code | The app never installed, with no link; a Mac the runner plays is the member's first device | "Sign in with another device", type the stand-in's address, "Show the code"; the Mac says yes to the code on screen; "Create your Marcel" as it is offered, say "Hello from the new phone", avatar, Devices | "Waiting for your yes…" with a code of eight letters; no conversation before the yes; then "Heard 1. Last: Hello from the new phone"; Devices shows this device and the Mac; the code works no second time |
| 26 | project-answer | Paired, in the conversation; a project Garden with a folder on a Mac the stand-in plays, which is on | Projects, Garden, say "How much are the stones in quote.txt?", Back to projects, Back to the conversation | "Reads “Garden plans” on MacBook."; "quote.txt says: Stones: 1,240 euros"; nothing waits; the main conversation does not hold the answer |
| 27 | project-waits | Paired, in the conversation; a project Garden with a folder on a Mac the stand-in plays, which is off | Projects, Garden, say "How much are the stones in quote.txt?"; close and open the app, Projects, Garden; the Mac comes back | "“Garden plans” is on MacBook, which is off now."; "Garden plans is on a Mac that is off. I read quote.txt once it is on."; "Waits: Read quote.txt", also after opening again, with "something waits for a Mac" in the list; then "quote.txt says: Stones: 1,240 euros" once, and nothing waits |
| 28 | project-cancel | Paired, in the conversation; a project Garden with a folder on a Mac the stand-in plays, which is off | Projects, Garden, say "How much are the stones in quote.txt?", Cancel; the Mac comes back | "Waits: Read quote.txt" goes at Cancel, with no second question; the backend keeps nothing waiting; with the Mac back, "Reads “Garden plans” on MacBook." and no answer about the file |
| 29 | stop-in-a-side-chat | Paired, in the conversation | Side chats, New side chat, say "Tell me a long story", tap Stop while it answers, say "A short one then", Back to side chats, Back to the conversation | The side chat says it was stopped and takes the next message: "Heard 2. Last: A short one then"; the main conversation has no stopped reply |
| 30 | settings-tone | Paired, in the conversation | Avatar, Settings, type "talks" in "Find a setting", open "Tone", which it found, tap "Playful", empty the field, Back; Settings, open "Tone", "Back to normal", Back | The setting is not on the page before; found, it is one line, "Tone"; open, the server's own line stands above its choices; after the tap "Back to normal: “Plain”" under them, the line on the page by itself, and "Your Marcel" says "Behaviour, Playful"; back on Settings it is a closed line again; after "Back to normal" it is off the page and "Your Marcel" says "Behaviour, Plain" again |
| 31 | family-settings | Paired, in the conversation, as the member who runs this Marcel | Avatar, Settings, "The family's settings"; open "May use the web" of Tess, "No", "Back to normal"; "And … more"; "Add an account…", name work, openai, "Add the account"; anthropic, "Add the account"; "Take “work” away…", "Take it away" | First one line for the web, without its risk line, and no account in sight; open, yes and no with the risk line under them; "Back to normal: “Yes”" after "No"; after "And … more" the lines of the account "home"; a new account on a page of its own, with the server's own sentence for the models it needs; then the account "work" with its own "Take “work” away…"; one question that says "No member uses this account now."; then "work" is gone and "home" is still there |

"Paired, in the conversation" means: a fresh install, paired with a new stand-in server through `-MarcelPairingLink`, through
"Create your Marcel" as offered.
The journeys are in `src/apps/ios/scripts/journeys.py`; `test_journeys.py` tests the runner without a simulator.

## Why AXe

- **AXe** works step by step from the command line, reads the screen as VoiceOver does, and needs nothing added to
  the app. Kept.
- **`xcrun simctl`**, Apple's own simulator command, installs and opens the app and takes pictures, and
  `hands.py` uses it for that. It cannot tap, type or read the screen.
- **XCUITest**, Apple's UI test framework, needs a UI test target in the Xcode project and a compiled test for every
  step, so a session cannot look and decide what to do next. Not used. (Xcode 27.2 does list
  the simulators, so it could run if a later step wants fixed journeys in Swift.)

## Good to know

- A system question, such as notifications or location, belongs to iOS, not to the app. `screen` shows it, and
  `tap` answers it like any button.
- The stand-in model uses no tool, except when the words above make it ask the phone for the calendar or the place. The
  model library's own stand-in (`MARCEL_MODEL=test`) calls every tool; tried here, it set off three iOS questions
  and the turn failed. Do not use it for this.
- `src/apps/ios/scripts/test_hands.py` and `test_journeys.py` test `hands.py` and the journeys' runner without a
  simulator. `make -C src/apps/ios check` runs them (`make -C src/apps/ios test-scripts` on its own). `check` also runs the
  tests inside the simulator, so it first needs a simulator chosen, for example `make -C src/apps/ios check SIM=<udid>`
  (`src/apps/ios/README.md`, "The simulator").

## A stand-in for a device

To see what the server asks of a device over the link, before an app does it, run the stand-in device. It is a
real MCP server over the WebSocket of `docs/contract.md`, and offers the tools of its kind:

```sh
cd src/server && uv run python -m tests.support.stand_in_device --server http://127.0.0.1:7466 \
    --token=<app token> --kind mac --folder ~/some/folder
```

The token is the one a device got when it signed in (`token` from `POST /pair`, `access_token` from `POST /token`),
and `--kind` must be the kind that device signed in as. Write the token in one word with its option, `--token=…`:
a token can begin with a dash, and as a word of its own it is then taken for an option. A `mac` lends each `--folder`, read only; an `iphone` gives a
made-up place. It says when the link opens and closes, opens it again as an app does, and stops when the device is
signed out. `GET /devices` then shows the device `on` with what it offers.

A folder it lends has the id `fld_` and the folder's name in small letters, with `_` for a space: `~/Garden plans`
is `fld_garden_plans`. With that a project can be tried without an app:

```sh
curl -s -X POST http://127.0.0.1:7466/projects -H "Authorization: Bearer <app token>" -H 'Content-Type: application/json' \
    -d '{"name": "Garden", "goal": "", "sidekick": {"name": "Moss", "avatar": "frog", "tone": "warm", "model": "auto"},
         "folders": [{"device": "<the Mac'"'"'s id from GET /devices>", "folder": "fld_garden_plans", "name": "Garden plans"}]}'
```

`GET /projects` shows the folder `on` while the stand-in runs. Stop the stand-in, and what the sidekick could not
read shows under `waiting`; start it again, and the answer is added to `GET /projects/<id>/conversation`.

Against the stand-in server a Mac can be let in without a Mac app, once the phone is paired. This prints the
Mac's id, its app token, and the line above with that token filled in:

```sh
cd src/server && uv run python -m tests.support.stand_in_backend --folder <its folder> --add-mac "MacBook"
```

While the stand-in device runs, the Mac is on. Stop it with Ctrl-C and the Mac is off; start it again and it is back.

The stand-in server's sidekick is scripted. A message that names a file, a word with a dot in it, makes it read that
file in the project's first folder:

| The message, and the Mac | The sidekick |
|---|---|
| "How much are the stones in quote.txt?", the Mac on | Answers "quote.txt says: " and the file's first line |
| The same, the Mac off | Keeps "Read quote.txt" under `waiting` and answers "Garden plans is on a Mac that is off. I read quote.txt once it is on." |
| The Mac back on | The server reads the file, adds "quote.txt says: …" to the conversation, and nothing waits |
| A file that is not there, or one the Mac refuses, such as `keys.pem` | Says the tool's own sentence |
| Anything else | "Heard 1. Last: …", as in the main conversation |

The file `held` in the server's folder holds these answers back too.

## An avatar drawing without an AI

The server the app tests run against has no real AI. Whoever asks it for an avatar drawing gets the frog of
`src/contract/avatar_drawing.json`, whatever the words, at once and for free:

```sh
curl -s -X POST http://127.0.0.1:7466/avatar-drawings -H "Authorization: Bearer <app token>" -H 'Content-Type: application/json' \
    -d '{"request": "try1", "words": "a grey mouse with a red bow"}'
```

The same `request` again gives the same drawing with `200`. `POST /avatar-drawings/<id>/again` with
`{"try": 1, "faults": ["…"], "picture": null}` gives the frog again as try 2. An installed server without a key for
its AI answers `503` with the sentence that says which key is missing.

## The real apps as a device

The apps do the same as the stand-in device, over the same link. To see it without pressing anything:

**The Mac.** Start the stand-in server, then the Mac app's debug build with its own switches
([src/apps/mac/README.md](../src/apps/mac/README.md), "Looking at the real app from a terminal"):

```sh
"src/apps/mac/.build/xcode-test/Debug/Marcel Bot Test.app/Contents/MacOS/Marcel Bot Test" \
  -MarcelServerAddress http://127.0.0.1:7466 -MarcelShowCode YES -MarcelLend /usr/share/dict -MarcelPage lentFolders
```

It prints `code: <the code>`. Say yes to that code as a device that is signed in (the phone, or
`POST /sign-in-requests/<the code>` with `{"approve": true}` and that device's token). The Mac then prints
`lent: <the folder's id> dict` and `link: on`, and `GET /devices` shows it `on` with its four tools.

`-MarcelLend` only works for a folder the app may read already, such as `/usr/share/dict`, which holds lists of
words. macOS hands over any other folder only through its own folder window, so **"Lend a folder…" itself has to
be pressed by hand**.

**The iPhone.** Signed in and in front, it is `on` in `GET /devices`. It offers `where_am_i` only after "Say where
this phone is" was turned on, on "This phone". In the simulator the same can be done from a terminal, with the app
closed:

```sh
xcrun simctl spawn <the simulator's id> defaults write <the app's id> MarcelSaysWhereItIs -bool YES
xcrun simctl privacy <the simulator's id> grant location <the app's id>
xcrun simctl location <the simulator's id> set 50.85034,4.35171
```

Open the app again: `GET /devices` shows `where_am_i`. Put another app in front and the phone is `off` within a
second.

## On a real iPhone

The simulator has no camera, so scanning a code is tried on a real iPhone, with the test Marcel (`EDITION=test`)
and its installed server (`docs/install-server.md`). Never with the real Marcel. The stand-in server of this page
cannot be used from a phone: it listens on the Mac itself only.

1. **An address the phone reaches.** It must begin with `https://`: the app refuses plain `http://` to another
   computer. It is `MARCEL_PUBLIC_URL` in the secrets file of the test server; a pairing link is made with it.
2. **The test app on the phone**: `make install-iphone-app EDITION=test` (`src/apps/ios/README.md`, "On an iPhone").
3. **A code to scan.** Whoever runs the server types one of these in a terminal on that computer:

   ```sh
   marcel-bot-test members add "Tess"            # a new member
   marcel-bot-test members another-phone tess    # one more phone for a member who is there
   ```

   It prints the pairing link and, under it, the same link as a code to scan. The code shows only in a terminal
   that is wide enough, not in a file or another program.
4. **On the phone**: "Scan the code" on the welcome screen, with the camera on the terminal.

A pairing link works once and is a key to that member's Marcel. Make a new one for every try, and keep it out of a
chat, a log and a picture. Scanning with a real camera was not tried from this repository yet.
