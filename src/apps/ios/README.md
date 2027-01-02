# The iPhone app

The app builds, runs in the iOS simulator and talks to Marcel's server: it pairs with a pairing link,
loads the conversation so far, and shows Marcel's replies as they are written. It has the welcome screen, "Create your
Marcel", the conversation, and "Your Marcel" behind the avatar, with the connection screens.

It is written in Swift 6 and SwiftUI for iOS 18 or later. To build it you only need a Mac with Xcode.

## What is here

The iPhone app is in this folder, `src/apps/ios`. The packages it shares with the Mac app are one folder up.

```
../PixelKit/        the design kit: colours, fonts, components (see its README.md)
../AvatarKit/       the avatars, drawn and moved by code (see its README.md)
../MarcelCore/      what an app knows about the server (package MarcelCore)
../MarcelChat/      the conversation, the connection screens, "Create your Marcel" and "Your Marcel"
../MarcelWidget/    what the home-screen widget draws
../MarcelLink/      the link the server asks a device over, and what a Mac lends (see its README.md)
../scripts/edition.py  gives each build its names from src/editions/ (see "The two editions")
Marcel.xcodeproj    the app project: the app `Marcel`, and inside it the widget extension `MarcelWidgetExtension` and the
                    share extension `MarcelShareExtension`
Marcel/App/         the app itself: start-up, and which screen shows
Marcel/WidgetExtension/  the home-screen widget's extension: reads the card, hands it to MarcelWidget
Marcel/ShareExtension/   the app in the share sheet: leaves what was shared in the App Group for the app
Marcel/Welcome/     the welcome screen and the Face ID lock (package MarcelWelcome)
Config/             the Info.plist additions: the app's (the icon, its link), the widget's and the share extension's
Tools/SimTestRunner/  a small program that runs the tests inside the simulator
scripts/simulator.py  finds the simulator to use, or makes it
scripts/hands.py      taps, types and reads the screen in the simulator (docs/testing-the-app.md)
scripts/strings.py    checks that every text the app shows has Dutch ("Languages")
scripts/journeys.py   the thirty-one fixed journeys through the app, on top of hands.py (docs/testing-the-app.md)
scripts/iphone.py     puts the app on an iPhone: `make install-iphone-app` (see "On an iPhone")
```

Each folder with a `Package.swift` is a Swift package with its own tests. The app target has no tests of its
own, so put code that needs tests in a package.

## Commands

Run them from the repo root.

| Command | What it does |
|---|---|
| `make -C src/apps/ios app` | Builds the app for the simulator |
| `make -C src/apps/ios run` | Builds, starts the simulator, installs the app and opens it |
| `make -C src/apps/ios run-demo` | The same, but with stand-ins and no backend: starts in the conversation with one message sent (see "Development switches") |
| `make -C src/apps/ios screenshot` | Saves a picture of what the simulator shows and prints where |
| `make -C src/apps/ios reset` | Removes the app from the simulator, so the next run starts at the welcome screen |
| `make -C src/apps/ios run EDITION=test` | The same for the test Marcel, beside the real one (see "The two editions"); `app`, `reset` take `EDITION=test` too |
| `make -C src/apps/ios test` | Builds and runs the tests of every package, inside the simulator |
| `make -C src/apps/ios test-MarcelCore` | One package's tests. Also `test-PixelKit`, `test-AvatarKit`, `test-MarcelChat`, `test-MarcelWelcome`, `test-MarcelWidget` |
| `make -C src/apps/ios test-scripts` | The tests of the scripts here and of `../scripts/edition.py`, no simulator needed |
| `make -C src/apps/ios journeys` | The thirty-one fixed journeys through the app, against stand-in servers (docs/testing-the-app.md) |
| `make -C src/apps/ios strings` | Fails for any text the app shows without Dutch (see "Languages") |
| `make -C src/apps/ios test-dutch` | The tests that read the screens in Dutch, as on a phone set to Dutch |
| `make -C src/apps/ios check` | Builds both editions, then `strings`, `test-scripts`, `test` and `test-dutch`. `make check-apps` from the top folder runs it |
| `make -C src/apps/ios stop` | Shuts the simulator down |
| `make -C src/apps/ios clean` | Deletes everything that was built |

Everything that is built goes into `src/apps/ios/.build/`. Git ignores it (`src/apps/.gitignore`).

### The simulator

The first command that needs a simulator makes one called **Marcel Bot Dev**: an iPhone 17 on the newest iOS version
that is installed. `make run` uses it, and so do `make screenshot`, `make reset` and `make stop` when you have not
chosen one. It may be paired with a real Marcel, so the tests never use it:

- `scripts/hands.py` and the journeys refuse to run unless you chose one.
- `make test`, `make test-<package>`, `make boot` and `make check` stop with a message unless you chose one. They
  start no simulator and build nothing first.

To choose, do one of these:

- `make -C src/apps/ios test SIM=<its id>`, or `export SIM=<its id>` first. The id is the simulator's UDID.
- `export MARCEL_SIMULATOR="Marcel Bot Tests"`, or a name of your own, given in the shell or on the command line. The
  simulator must already exist under that exact name; a name that does not exist stops the command, and nothing is made.

Either form works for every command here, `test` included. A choice you make wins over "Marcel Bot Dev".

`make check-apps`, from the top folder, runs `make -C src/apps/ios check`. Choose a simulator first, for example with
`export MARCEL_SIMULATOR="Marcel Bot Tests"`, or the check stops with the message above.

`make run` also tries to open the Simulator app so you can see and tap the phone. On a Mac whose Xcode has no
Simulator app, the app still runs but there is no window. Use `make screenshot` to see it.

### Why the build does not use Xcode's test command

On the owner's Mac the installed simulator is older than Xcode's iOS version, and Xcode then offers no simulator to
build for. The Makefile works around that:

1. The app is built for "any simulator" (`xcodebuild -target Marcel -sdk iphonesimulator`), then installed
   with `xcrun simctl`.
2. The tests of each package are built with the Swift package tool for the simulator.
3. `Tools/SimTestRunner` runs the tests inside the simulator. Apple's own test runner has no access to the Keychain
   there and this one does, so the Keychain test uses the real Keychain.

Tried on 2026-12-22 (MAR-148), on the branch after merging origin/main at 8a9fd3e8 (MAR-211), on a Mac with Xcode
27.3 (27C47) and the iOS 27.2 simulator runtime (`iOS-27-2`) installed. Apple's own `xcodebuild test` was run inside
each package folder with `-scheme <package>` (`xcodebuild` takes no package path), on the simulator "Marcel MAR-148
Test" (iPhone 17, iOS 27.2):

- **AvatarKit**: 66 tests, all passed.
- **PixelKit**: 53 tests, all passed. On 2026-12-21, before MAR-211, six picture tests failed against the iOS 26.4.1
  references. MAR-211 re-recorded them on iOS 27.2.
- **MarcelCore**: 221 tests, 2 failed, both `KeychainTokenTests.testTheKeychainStoreRoundTripsReplacesAndDeletes`,
  with `KeychainError(status: -34018)` (`MarcelCore/Tests/MarcelCoreTests/KeychainTokenTests.swift:29` and
  `MarcelCore/Sources/MarcelCore/TokenStore.swift:66`). This test must use the real Keychain, and under `xcodebuild
  test` it cannot: -34018 is `errSecMissingEntitlement`. This is the reason `Tools/SimTestRunner` exists.
- **MarcelChat**: 326 tests, all passed.
- **MarcelWelcome**: 21 tests, all passed.

So the standard command does not replace the workaround yet, because of the Keychain test. Nothing was removed:
`Tools/SimTestRunner`, the Makefile and the rest of this README are as they were.

Opening `Marcel.xcodeproj` in Xcode and pressing Run has not been tried in this repository.

## The two editions

There are two Marcels: the real one, and the test Marcel that can sit beside it on the same iPhone and talks to the
test server. They are the same app from the same code. Which one a build makes is chosen with `EDITION`: `family`
(the real one, used when you give none) or `test`.

Everything that tells them apart is in the edition's settings file, `src/editions/family.env` or `test.env`:

| Setting | What it gives the app |
|---|---|
| `MARCEL_APP_NAME` | The name under the icon, of the widget and in the share sheet |
| `MARCEL_APP_ID` | How the iPhone tells this app from another. The widget and the share extension add `.widget` and `.share` |
| `MARCEL_LINK_SCHEME` | The start of the links that open this app, as in `<scheme>://conversation` |
| `MARCEL_APP_ICON` | Which icon: the PNGs called `Icon-<this>…` in `Marcel/App/AppIcon/`. The other edition's are left out of the app |
| `MARCEL_APPLE_TEAM` | The Apple developer team that signs the app for a real iPhone. Change it to your own |
| `MARCEL_SERVER_ADDRESS` | The server the app looks for first: what the address field starts with when a phone signs in with a code |

Two more names follow from the app's id, so the two editions share nothing: the App Group the app and its extensions
keep things in is `group.<id>`, and the place in the Keychain for the sign-in is `<id>.app-token`. So installing,
pairing or removing one Marcel leaves the other as it was.

No name of an edition is written in the Xcode project or in the code. For each build, `../scripts/edition.py` turns
the settings file into a small file in `.build/` that `xcodebuild` is given (`-xcconfig`). The build writes the names
into each Info.plist, and the code reads them from there (`AppEdition` in MarcelCore). `scripts/test_editions.py`
checks that the two share no name and that none is written anywhere else. Each edition is built in a folder of its
own, `.build/xcode-family` and `.build/xcode-test`.

Because the settings arrive with the build, pressing Run in Xcode does not work: build with `make`.

Both editions ask whether they may show notifications.

### On an iPhone

From the top folder, with the iPhone connected:

```sh
make install-iphone-app EDITION=test
```

It builds the edition's app from the branch you are on and installs it. Run it again to update: the app is replaced,
its sign-in and conversation stay.

- **Which iPhone.** With one iPhone in reach, that one. With more than one, as in a family, it installs on none,
  lists their names, and you say which: `make install-iphone-app EDITION=test IPHONE="<its name>"`. A named iPhone
  that cannot be reached stops the command; it never goes to another one instead.
- **The iPhone.** By cable, or over the home network once it has been connected by cable and trusted. Keep it
  unlocked until the command is done. When there is no iPhone, it cannot be reached, it is locked, or Developer Mode
  is off (Settings, Privacy & Security, Developer Mode), the command stops and says what to do.
- **Signing.** Xcode signs the app with the team in `MARCEL_APPLE_TEAM` (`src/editions/`). Xcode must be signed in to
  that Apple account (Xcode, Settings, Accounts). The first time, Xcode registers the app's id under that team.
- **Only this edition.** A build whose id is not the edition's own is refused before it reaches the phone, so the two
  Marcels never touch each other.
- **The real Marcel asks first** when you are on another branch than `main`. With nobody to answer, it installs
  nothing.
- **The first start.** iOS may ask you to trust the developer: Settings, General, VPN & Device Management.
- **A server on this Mac.** When the edition's `MARCEL_SERVER_ADDRESS` is this Mac itself (`127.0.0.1`), the phone
  cannot reach it, and the command says so at the end. Sign in on the phone with a pairing link or an address it
  can reach.

The command was tried with stand-ins for the iPhone, Apple and Xcode (`scripts/test_iphone.py`), and the app builds
for an iPhone. It has not been run against a real iPhone from this repository yet.

### In the simulator

`make -C src/apps/ios run EDITION=test` builds and runs the test Marcel, and `reset EDITION=test` takes it away. Both
editions can be on one simulator. `make -C src/apps/ios check` builds both, so a change that breaks the build of one is
seen there. `scripts/hands.py` and the journeys always use the test Marcel.

## The screens

**The bar and side chats (BAR-1, SIDE-1b).** Under the message box, two icons: Conversation, and Side chats. The one
you are in has a pill behind it. Side chats opens the list of your side chats as a sheet over the conversation, which
stays as it was underneath; the avatar stays in view above the sheet, and "Back to the conversation" (or a drag down)
closes it. "New side chat" starts one; a side chat opens in the same sheet, with its own back button to the list and a
bin. The bin deletes it at once with "Undo" for 5 seconds; only then is the backend asked. "Send this to the
conversation" under an answer puts it in the conversation once, as "From your side chat · <title>", which opens that side
chat when tapped, and nothing once it is deleted. Pulling up past the end of the conversation opens the list too, unless
a reply or older messages are still coming in. A downward drag, or a tap on a message's text, puts the keyboard away, and
the bar comes back; the bar is gone while the keyboard is up. A link or a button still does what it does. Each side chat
keeps its own unsent messages on the phone; disconnecting forgets them all.

**Welcome.** The first start shows "Scan the code", "Paste" and "Type the link". The first opens the camera. "Paste" is
the system's paste button (MAR-209): one tap pairs at once with what is copied, without iOS asking "Allow Paste?" first,
and a link inside a copied message is found among its words. iOS greys it out while nothing is copied. "Type the link"
shows a field with a "Connect" button. "Back" returns to the choices. If pairing fails, the reason appears in the
field's step, with the link in the field; copied text that is no pairing link is never shown (it may be a password).
The welcome pictures draw a filled system button in its place, since the system's own cannot be drawn off screen. A link looks like
`https://<backend address>/pair#<one-time code>`. Plain `http` is accepted only for a backend on the same
machine (`127.0.0.1` or `localhost`). For any other link the app explains why it can't use it. The simulator has no
camera, so paste or type the link there (`xcrun simctl pbcopy <id>` fills the simulator's clipboard). VoiceOver calls the field "Link to your family's Marcel".

**Create your Marcel (AVATAR-3).** Shows once, straight after pairing, to a member who never picked an avatar. Three
steps. The look: the fifteen ready-made animals, still, in three rows of five under their names in the pixel font
(Savanna, Water, Night and stories). A tap chooses one; it gets a dark ring, the dark of every chosen word, and the screen takes its
colours at once. "Continue" is off until one is chosen. VoiceOver reads each row's name as a heading, each animal by
its words ("A golden giraffe with chestnut patches and a bow") and "Selected" on the chosen one. At the largest text
sizes a row that does not fit wraps; the animals keep their size. The name, at most 30 letters. The tone (plain, warm or playful), each
with the same answer said its way, the chosen one dark as a chosen word in the settings is; VoiceOver reads each as one button ("Plain. Short and to the point. For example: …"),
and says "Selected" only for the chosen one. Each step is saved on the backend as it is left (`PATCH /assistant`), so an app
closed halfway loses nothing. After the last step the app asks the backend for the assistant's introduction
(`POST /assistant/introduction`, MAR-6), so the conversation opens on its first words; when those do not come, the
conversation opens all the same. When a step cannot be saved, the reason shows and "Do this later" goes on to the
conversation. A second phone, or a backend that does not name the assistant, goes straight to the conversation.

**Your Marcel (PROFILE-1, ADR-030).** Tapping the avatar opens "Your Marcel" as a full page: Back top left, the
member's animal and its name, then one card of rows of one line, each with what it is now in grey: "Look and name"
(the animal), "Behaviour" (the tone), "Connections" ("1 needs you" in amber with a small orange square when a sign-in
stopped; no row for a member without connections) and "This phone". A row whose page does not exist yet is not
shown: Memory comes with MAR-240, Family with MAR-286. It is the only place where the name, the look and the tone
change; there is no Settings screen and no sheet any more.

- **Look and name**: the name field on top, then the same fifteen in three rows as at first start, with the member's
  own animal chosen, and "Save", which saves both in one `PATCH /assistant`. A member whose saved code this version
  does not know sees the stand-in, nothing chosen; they can still change the name alone. "Back" leaves it as it was.
- **Behaviour**: today the three tones, and "Save".
- **Connections**: the connection screens (below), as pages of the same stack: "Back" from Connections returns to
  "Your Marcel", and "Back" there to the conversation.
- **This phone**: "Notifications" with what iOS says ("On", "Off", "Not asked yet"), which opens iOS's own settings
  for Marcel's notifications, read again when the app comes back; a "Face ID" switch (the lock below, on by default,
  kept on the phone); "Home Screen widget" (below); "Server" with the backend's address; and "Sign this iPhone
  out", which asks first. Quiet hours come with the backend that keeps them.

**The home-screen widget (APP-WIDGET).** One small widget, "Ask your Marcel" in the gallery: the member's avatar on the
soft tint of its main colour (the bubble's), and "Ask Juno" under it. Tapping it opens `<the edition's link scheme>://conversation`: the app
closes whatever sheet or screen was open and shows the conversation. The app keeps a card for it in its App Group
(`group.<the app's id>`; `WidgetCard` in MarcelCore: the assistant's name and avatar code, nothing else) and
writes it when it pairs, when the name or the avatar changes (here or on another phone), and when it disconnects, then
tells WidgetKit to draw again. A phone that is not paired shows the stand-in and "Ask Marcel". "This phone" has a row
"Home Screen widget" that opens a short screen with the widget and the three steps to add it. Adding
it is up to the person: iOS lets no app do that.

**"Ask Marcel" for Siri, Shortcuts and the Action button (MAR-235).** An App Intent, `AskMarcelIntent` in
`Marcel/App`, with one text, the question. Siri offers it without any set-up ("Ask Marcel", "Message Marcel", "Tell
Marcel", through `MarcelShortcuts`) and asks "What do you want to ask?"; the Action button runs it once the person picks
it under Shortcut. It opens the app and leaves the words in `AskInbox` (MarcelChat). The conversation takes them as
soon as it shows, after pairing and Face ID too: it closes whatever sheet or screen was open and puts them in the
message box, keyboard up, after anything already typed there. Nothing is sent by itself: the member sees what Siri heard
and taps send.

**The app in the share sheet (MAR-233).** A share extension, `MarcelShareExtension` (`Marcel/ShareExtension`), for
words, a web link, and photos or PDFs, from Safari, Photos, Files or any app that shares them. The share
sheet shows it in its row of apps with the app's icon and name. It shows nothing of its
own: it leaves what was shared in the `ShareTray` (MarcelCore), a folder in the app's App Group,
one file a share and nothing else, and opens the app with `<link scheme>://share`. The app takes the tray when the conversation
shows and whenever it comes to the front while it does, so a share made before pairing waits on the phone until then.
Words and links go in the message box, one a line, after anything already typed; photos (as JPEG) and PDFs wait above
the field with their cross, as the plus's do, and one the backend would refuse says why there. Nothing is sent by
itself. When iOS does not let it open the app, it says so: what was shared is in the message box the next time Marcel
opens. In the simulator: open a page in Safari, Page Menu, Share, Marcel; or a photo in Photos, Share, Marcel.

**The member's avatar is everywhere:** the conversation, "Your Marcel", the lock, and the cover in the app switcher. Its two
colours are the app's colours. `.memberAvatar(_:)` in `RootView` sets both, once. Until one is picked, and for an avatar this
version cannot read, it is the stand-in: two square eyes on gold.

**The conversation.** A plain background, and the avatar centred at the top. Your messages on the right, in a
soft tint of your Marcel's main colour; the send
button and "Try again" take its second colour. Marcel's
replies as plain text on the left, appearing word by word. When Marcel used a tool, one small grey line at the
foot of the reply says so: "Working · 5 s · 1 step" while it lasts, "Worked 6 s · 1 step" after; tap it to see the
steps. A small grey status under the avatar appears only for "answering", "out of reach" and "ran into a problem". "Today", "Yesterday" or the date stands small and grey above the first message of each
day. Both are in the pixel font (Silkscreen), in capitals; VoiceOver reads them as normal words. The avatar and its word stand on plain ground, the screen's own background colour, with no blur and no glow
(ADR-025, APP-4c): older messages scroll up behind it and fade out just under the avatar, over the 28 points of room
above the first message (`PlainGround.swift`), so the word reads over a full line of text without a plate of its own. While a reply is arriving you can type the next message but not send it.

The member's assistant has the name they gave it (ADR-018): "Message Juno…" in the empty field, "Juno" for
VoiceOver on the avatar, "Juno is out of reach" when a message was not answered. Until the backend says otherwise
it is Marcel. "Marcel" stays the name of the app and of the family's home server: the welcome and lock screens,
"the person who runs Marcel at home", "Marcel's server".

A small mark of three pixel dots on the avatar's lower right says it opens "Your Marcel" (MAR-210); it turns orange
when a connection needs the member, and VoiceOver then says "1 connection needs you". VoiceOver's hint on the avatar:
"Opens Your Marcel: look and name, behaviour, connections and this phone". The connections are loaded when the
conversation opens, so the mark is right before the page is opened.

"Sign this iPhone out", on "This phone", asks first, then forgets the token and the address and goes back to the
welcome screen. Then it tells the backend (`BackendDisconnect`): a device signs itself out with
`DELETE /devices/{id}`, with the token it had, so the backend lets that token in no longer and sends nothing more to
the phone's push address. With the backend out of reach (it waits 10 s at most) the phone is disconnected all the same,
and the welcome screen says that Marcel's server could not be told. The app
also goes back there by itself when the backend no longer knows the phone's token.

**Where the phone is (LOC-1).** Marcel can ask the phone where it is, when a question needs it ("the weather
here"), while the member has "Say where this phone is" turned on (see below). The turn ends with that question; the
app asks iOS, and
sends the answer as the next turn, so the member sees one reply. The answer is the town, the position to about a
kilometre and the time zone. It does not include the street. The app does not store the position or follow it in the
background. Without permission, or without a position within 10 seconds, the answer says so. `PhoneLocator` asks iOS;
`BackendTransport` answers and carries the reply on. When the answer does not reach the backend, "Try again" asks the
phone afresh (see "When the phone's answer does not arrive" below).

**Where the phone is, for the link (`where_am_i`).** The server can also ask over the link (docs/contract.md,
"The link"): a connection the app keeps open while it is in front and signed in. This is how a project's sidekick
or the server itself asks, without a conversation.

- **Off until the member turns it on**: "Say where this phone is", on "This phone". iOS asks its own question at
  that moment, not later. While it is off the phone does not offer its place at all, and Devices does not say
  "Says where it is".
- **Only while the app is in front.** The link closes within a second when another app comes in front, and opens
  again when Marcel does.
- **To about a kilometre**, as iOS's question promises: two decimals of latitude and longitude, and `accuracy_m` is
  never under 1000.
- When iOS does not allow it, or no position comes, the answer is one sentence that says so.

The older way above, inside a conversation, follows the same switch (`BehindThePlaceSwitch`). While it is off the
phone is not asked at all, so iOS shows no question, and Marcel hears that its owner has it turned off and where to
turn it on, so it can say so.

`PlaceSwitch` keeps the switch, `PhoneLocator.place()` asks iOS, and `../MarcelLink` keeps the link.

**The calendar on the phone (PHONE-1).** The same way, Marcel can ask for the member's calendar and reminders:
from a day (today when left out), for 1 to 31 days, optionally only what contains some words. The phone reads every
account it holds, so iCloud, Google and work calendars come together. The answer has each event's title, start, end,
calendar and place, and the reminders not yet done that are due by the last day or have no date, with times in the
phone's time zone. Notes are searched but never sent. The first time, iOS asks permission for the calendar and for
reminders separately; with neither, the answer says so. `PhoneCalendar` asks iOS, `CalendarPage` makes the answer,
and `ThePhone` sends each question to the part of iOS that knows.

**Stopping a reply (MAR-259).** While a reply arrives, Stop stands in place of Send in the message box. It asks
the server to stop the turn (`POST /agent/stop`); the reply's stream then ends with AG-UI's `cancelled` outcome
(`Reply.Outcome.stopped`). What was written stays, with the small line "You stopped this reply." under it, also after
a load (`"stopped": true` in `GET /conversation`), and the message box can send again. A stop that does not arrive
leaves the reply to go on.

**Notifications (PUSH-1).** Once paired, the app asks iOS once whether it may show notifications, and at every
start gives the server the address Apple reaches the phone at (`BackendPush`, `PUT /push`). The server then
announces a reply the app did not show, with the assistant's name and "Answered your message." but without the reply
itself. The app says when it has shown a reply's end (`seen`, `POST /agent/seen` with the turn's run id, PUSH-3); a reply not confirmed
within 10 seconds of its end is announced. The word is sent without waiting for it, so the member can write again at
once. A reply the app let go of when it went to the background is not confirmed; nor is one a phone lost mid-way. A new
message counts as having seen the reply before it, so the turn that asked the phone a question is seen once the
phone's answer is posted. While the app is open nothing is shown, and opening it clears what was announced. A build from Xcode is
reached at Apple's test address, one from TestFlight or the App Store at the main one. `Notifications` does the iOS
side; the entitlement is in `Marcel/Marcel.entitlements`.

**Connections.** A row of "Your Marcel", with "1 needs you" when a sign-in stopped. A card in the conversation that
offers a connection opens the same screens at its sign-in, as a full screen of their own. The app
has no code for any one connection: every screen is drawn from the backend's `GET /connections` answer, so a
connection added on the home server shows up without an app update. The screens follow Kairos's design page `design/experience`,
"Building the connection screens (KIT-4b)", word for word:

- **The list**, in at most three groups (MAR-210): Needs you, On, and Available (off, or waiting for the owner).
  What is not for this member (only for the owner, not for children) is not shown. Each group shows only when it has
  a connection; rows keep the answer's order. Each row has the connection's icon (an Apple SF Symbol; a plain plug
  when there is none or the phone does not have it). The list loads each time it opens and on pull down. While loading: a small spinner. None: "No connections
  yet. The person who runs Marcel at home adds them." Out of reach: an amber box and "Try again".
- **One connection**, per state: off (what it does, how you sign in, "Switch on and sign in"), on (what was given,
  never the values; "Sign in again" and "Switch off"), stopped (when and why, "Sign in again"), waiting for the owner.
  An OAuth connection shows its button greyed: the home server cannot do OAuth yet.
- **The form**, from the connection's fields: each field's label, the example as greyed text, dots for a secret, the
  help line, and "Where do I get the …?" for a field with a link, opened in Safari inside the app. The owner sees the
  family's fields first. A refusal shows the service's sentence in the amber box, empties the secret fields and
  outlines them. After a sign-in that works: the avatar, "<name> is on", and "Back to the conversation".
- **Switch off** asks first, in a sheet: "Keep it on", "Switch off", or "Switch off and forget what Marcel learned".
  The owner of a family connection gets "Switch off for everyone" instead.
- A state or sign-in kind this version does not know shows greyed, last under Available, and its screen says "This version
  of the app cannot switch it on yet." It never stops the list from loading.

What a member types to sign in is sent once. The app does not log or store it, and it clears the fields after a
successful sign-in. After a refusal it clears only the secret fields. If the home server is out of reach, the form
keeps everything so you can try again. Where the design says "Marcel" for the assistant ("Marcel can use it
from now on"), the member's own name for it is used.

Not yet: asking a parent for a connection, "On since <date>", read-only versus read-and-write, and a badge on the avatar
for a stopped connection (the design's "Not now" list).

After pairing, the app asks for Face ID or the phone's passcode when it opens, and again after five minutes
away. A phone without a passcode is never locked.

### Projects

The bar under the conversation has a third place, Projects (docs/contract.md, "Projects"). A project is one thing
the member works on, with a sidekick of its own that reads the folders a Mac lends to it. Projects are made on a Mac.

- **The list**: each project with its sidekick's animal, its name, who its sidekick is, and "something waits for a
  Mac" when it does. Without a project, one sentence says what a project is and where it is made.
- **The talk** with a sidekick is a conversation like any other, in words only. The sidekick stands on top, and the
  talk takes its colours while it shows.
- **Under the sidekick**: one line for each folder, with which Mac it is on and whether that Mac is on, and one for
  each thing that waits for a Mac, with "Cancel". Two lines at most; "And 3 more" opens the rest.
- **A Mac that is off**: the sidekick answers all the same, the server keeps what needs the folder, and does it by
  itself once the Mac is back. The answer then comes into the talk.
- **Changes come over the one stream** the app keeps open (`GET /conversation/changes`), which is read by its
  events: `changed` for the main conversation, `project_changed` for a project. When it opens, the list is asked for
  again. A project's conversation is asked for only while its talk is on screen.

The screens are in `../MarcelChat` (`Projects/`); what they do is in `../MarcelCore` (`Projects.swift`) and
`ProjectsModel`.

### Settings

"Your Marcel" has a row "Settings" (docs/contract.md, "Settings"). It shows your own settings, the file `mine`,
and under them a row for each project, which opens that project's settings: its name, what it is for, and its
sidekick's name, tone and AI.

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

**Find a setting.** The field on top of "Settings" finds a setting by its short name, the words of its line, its
key in the file, its value or its choices, in the file's words and in the words on the buttons ("nl" and
"Nederlands"), in your own file and in every project's. What it finds stands in place of the list, a line each
under the name of its file, to open and change right there.

**Not saved.** A choice whose save did not arrive goes back to what the server has, and says beside it
what was not saved and why, with "Try again". A field keeps your words, with the reason beside it.

**Saved by somebody else meanwhile.** Only when somebody else changed this very setting. What you gave stays, what
is there now stands beside it, and two buttons each say what becomes of both values: save yours over theirs, or
leave theirs and drop yours. Nothing is sent until you choose. The same when a setting changes elsewhere while you
are typing in it. When somebody saved another setting of the file, yours is sent again by itself; and settings
you change one right after the other are saved one after the other.

**The look** (`look`: `device`, `light` or `dark`) is the one setting the app itself follows. It is remembered on
the device, so the app starts in it, and forgotten when the device signs out.

A name, a tone and an AI have one value, whichever door changed them: Marcel's tone saved here is the one "Your
Marcel" shows under Behaviour, and the other way round.

**The family's settings** are a row under your own, for the owner and parents only (the server names the file `family` for nobody else).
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

The file as text is on the Mac only.

### An avatar from a description

There is no screen for this yet. What is there is the part underneath, in three places:

- **AvatarKit** checks and draws. `OwnAvatar.faults` gives every rule a recipe breaks, each with where, as sentences
  for the AI. `OwnAvatar.picture` gives the drawing as a PNG, eight times enlarged, for the AI to look at.
- **MarcelCore** asks the server (`BackendAvatarDrawings`): a drawing from the member's words, the same drawing made
  again with its faults and its picture, and a drawing by its id. It waits 200 seconds, since one try may take 180.
- **MarcelChat** has the model (`AvatarDrawingModel`). It makes one drawing at a time. A drawing that breaks a rule
  goes back to the AI, up to the third try; the member never sees it. What passed is offered, at most three, and the
  earlier ones stay to choose from.

What the member is told: the server's own sentence when it refuses (the daily limit, an AI that cannot be reached).
When a drawing still breaks a rule after the third try, the app's own: "That did not work. Your words are still here.
Other words may help."

Nothing is paid twice. Each drawing has a `request` the app makes up and keeps on the device with the words and what
was offered. When no answer comes, the member's next press sends the same request. When the app was closed while a
drawing was made, it goes on with it by itself. A drawing that ended with a refusal waits for the member's press.

Forgetting (`forget`, after the member chose) also lets go of a drawing that is under way. When it comes in, it is
not offered, not sent back to be mended, and nothing of it is written on the device. A new one can be asked for at
once. `AvatarDrawingModel.Memory.forgetAll` forgets every place together and tells every model that is alive; it is
for a device that signs out, so that the next member finds nothing of the one before.

Not yet: the screens, and the call of `forgetAll` when the device signs out. Nothing keeps anything until a screen
uses the model.

### Signing in, and your devices

A phone signs in in one of two ways (docs/contract.md, "Signing in"):

- **With the pairing link** the person who runs Marcel at home made: scan it, paste it or type it on the welcome
  screen. This is how a member's first device signs in.
- **With another device**, for a member who uses Marcel already: "Sign in with another device" on the welcome screen.
  The phone asks for the server's address, filled in with the one the app was built for, and then shows a code, as a
  picture and as eight letters. On a device that is signed in, the member opens Devices, chooses "Let a new device
  in" and scans or types the code. The phone waits and is signed in as soon as they said yes. A no, or ten minutes
  without an answer, ends it with one sentence and "Ask for a new code".

"Your Marcel", behind the avatar, has a row **Devices**:

- The member's devices, this one marked. Under each name: "on now" when Marcel can ask it something at this
  moment, otherwise when it was last seen. Then what it lends: "Lends folders, read only" for a Mac, "Says where it
  is" for a phone. "Sign out" beside another device ends its sign-in at once. It is a
  small pill, as every small action in a row is on both apps: "Sign out", "Take back", "Cancel".
- **Let a new device in**: scan the new device's code with the camera, or type it. From a scanned code only the eight
  letters are taken; the address in it is never opened. The phone then shows "Is this you?" with the name the new
  device gave itself and its code, and says to say yes only to a device in front of you, because a device chooses its
  own name. A wrong code, or too many of them, shows the server's own sentence.

The screens are in `../MarcelChat` (`Devices/`), with the Mac's window using the same ones; what they do is in
`../MarcelCore` (`SignIn.swift`, `Devices.swift`, `NewDeviceModel.swift`, `DevicesModel.swift`). A phone tells the
server its name when it signs in: the name it has in its own settings.

## Languages

The app speaks English and Dutch, following the phone's language (Settings → General → Language & Region). A phone in
any other language gets English. Each package, the app target and its two extensions (the widget and the share sheet)
have a String Catalog, `Localizable.xcstrings`, next to their Swift files. What iOS shows from an Info.plist is in an
`InfoPlist.xcstrings`: the reasons it gives when it asks a permission (`Marcel/App`). The app's name is in none: it is
the same in every language, each edition's Info.plist gives its own (see "The two editions"), and the share sheet
shows that same name. The phrases Siri and Spotlight offer for "Ask Marcel" are in `Marcel/App/AppShortcuts.xcstrings`.
An avatar's words are English in its recipe; the fifteen ready-made ones have their sentence in AvatarKit's catalog. The
app tells the server its language with every request (`Accept-Language`), so the server's sentences come in it too.

How a text gets its Dutch:

- The English in the code is the key, unchanged. A Dutch entry is added for it in the catalog.
- In a package, every text names its bundle, or iOS looks in the app's catalog and shows the English:
  `String(localized: "Try again", bundle: .module)` for a `String`, `Text("Try again", bundle: .module)` for a `Text`.
  Where SwiftUI takes a text without a bundle (`Button("…")`, `.accessibilityLabel("…")`, `Label`, `TextField`), give
  it `String(localized: …, bundle: .module)`. The texts of the app target and its extensions need no bundle.
- A value inside a text is an interpolation: `String(localized: "Message \(name)…", bundle: .module)` has the key
  `Message %@…`. A number that changes the words (1 step, 2 steps) is a plural in the catalog.
- Dates and numbers are formatted with the phone's locale (`.formatted()`), never a fixed one, except what goes to
  the server.
- Text that is not shown to the member (a log line, a header, words for the model) has `// not shown: <why>` on its
  line, or on the line above a literal over several lines.

`make -C src/apps/ios strings`, part of `make check`, fails for any text without Dutch: an entry in a catalog without it, a
text the compiler marked for translation that is not in its catalog or names no bundle, and English in the code that
is not marked at all. It reads what the last `make app` wrote, so build first. After changing texts:

```
make -C src/apps/ios app
python3 src/apps/ios/scripts/strings.py --sync     # adds the new keys to the catalogs and lists what lacks Dutch
python3 src/apps/ios/scripts/strings.py --fill src/apps/ios/MarcelCore/Sources/MarcelCore/Localizable.xcstrings dutch.json
```

where `dutch.json` is `{"English key": "Dutch"}`; a plural is `{"one": "…", "other": "…"}`, and `null` marks a text that
is the same in every language. Opening a catalog in Xcode works as well.

The Dutch is plain and informal (`je`), as the English is, and reads well in Flanders as in the Netherlands. It runs
about a fifth longer than the English: `make -C src/apps/ios test-dutch`, part of `make check`, runs each package's
`InDutchTests` as on a phone set to Dutch, among them the large-text checks. Every other test runs in English whatever
the simulator's language (`Tools/SimTestRunner` sets it; `MARCEL_LANGUAGE=nl` changes it).

## How the app talks to the backend

All of it is in `MarcelCore`, with URLSession only. Every client uses an ephemeral session: nothing of a request or an
answer goes to a cache on disk, and the backend answers `GET /conversation` with `Cache-Control: no-store` (MAR-205).

- **Pairing.** `POST <backend>/pair` with the code after the `#`. The token that comes back goes to the Keychain;
  the backend's address, the time of pairing and the member's assistant (`assistant: {name, tone, avatar}`) go to the app's
  settings, with the member's id (`member.id`). A backend that does not send `assistant` means Marcel. A used or old
  link shows "This link no longer works. Ask for a new one." The camera tries a code once while it is held in front
  of it; after a try that did not work, the same code is tried again once it was out of sight for a moment.
- **One token, one home server.** Every request takes its token from its own pairing (`Pairing` makes everything that
  sends one). Once the phone is disconnected or paired again, what was made for the earlier pairing gets no token and
  sends nothing, so a token never reaches another home server than its own.
- **The conversation so far.** `GET /conversation?limit=50` when the app starts and whenever it comes back from the
  background, with the icon, a notification or Face ID. A look at the notification centre loads nothing. A load that
  brings nothing new leaves the member where they were reading; something new scrolls into view. What it loads
  replaces what is shown, because the backend's message ids differ from the ones used while a reply streamed in.
  Scrolled to the top, the app asks for the messages before the ones shown, `GET /conversation?limit=50&before=<older>`,
  a page at a time, until the very first message is shown (MAR-107). The member's place does not move when they come
  in above; a page that fails shows a line that asks again. A reload shows the newest messages again, and the older ones
  are asked for again when the member scrolls up. It
  also brings the assistant's current name, tone and avatar (`assistant`); a change shows
  at once and is kept with the pairing for the next start. A load that was overtaken by a change saved on this phone
  does not undo it.
- **When that load fails**, the app tries again by itself: after 1, 2, 4, 8 and 15 seconds, then every 15 seconds.
  Only while it is in front; coming back from the background loads at once and starts the waits over. It also loads
  after the next message Marcel answered, so the earlier conversation is never left out. It tries at the same pace after
  a message that found the home server out of reach, so "out of reach" goes away by itself; the message waits for "Try
  again". What is on screen stays,
  with "out of reach" under the avatar, or "ran into a problem" when a server did answer but with an error. The error
  page of the tunnel in front of the home server (502, 504, 520 to 530, and a 503 that is not JSON) counts as out of
  reach everywhere, with no error number; the server's own 503 is JSON and keeps its meaning (MAR-205). A Keychain
  that cannot give the token just now (the phone is locked) counts as out of reach too: the phone stays paired and asks
  again. A phone the backend no longer knows (401) is not tried again: the pairing and the copy of the conversation
  go, and the welcome screen says "This phone is no longer connected to Marcel. Ask for a new link to connect it
  again." An app opened while the home server is out of reach shows the
  phone's own copy of the conversation, which the next bullet describes.
- **The phone's copy of the conversation (MAR-141, ADR-026).** Each paired member's phone keeps the whole
  conversation, as the app shows it, in one file: `Conversation/conversation.json` in the app's Application Support.
  The file has Apple's complete file protection, so it cannot be read while the phone is locked; it is excluded from
  iCloud and device backups; and nothing in it is logged. Kept: the text as shown. Not kept: what a tool returned,
  files, pictures, sign-ins. The home server's copy is the truth. The code is `KeepingTransport.swift` (when to load
  and what to ask) and `ConversationCopy.swift` (what is held, and the file).
  - *Fill:* the first load asks for the newest page and shows it. Then, in the background, the app asks for older
    pages with `before=`, one after another, until the very first message is held. A fill that stops half-way goes on
    at the next load.
  - *Later loads* ask for the newest page. Only when its `latest` differs from the copy's does the app ask
    `GET /conversation?after=<latest number>&after_entry=<entry>` for what changed since. A message the server changed
    replaces the one in the copy. Ids are the server's.
  - *Out of reach:* the app opens on the copy at once, with the "out of reach" sign. When the server answers, what is
    new is added, and nothing shows twice. Scrolling up goes through the copy first and asks the server only for pages
    the copy does not hold. When so much is new that ten pages do not reach the copy, the part between stays open
    until it is filled; scrolling up stops there with "Older messages did not load" while out of reach.
  - *Restore:* when the server answers `fits: false` (its numbers went back, or the entry for the number differs), the
    copy is dropped and filled again from the newest page.
  - *Removal:* disconnecting deletes the file. A file of another pairing is deleted before anything of it is shown.
  - *Damaged:* a copy that cannot be read or decoded counts as none and is fetched again.
  - *A message waiting to be sent, or for the phone's own answer,* is not in the copy; it has its own place, below.
  - *While the phone is locked* the file cannot be written either. What was missed is written at the next load.
- **Another phone of the same member (MAR-160, ADR-026 point 8).** While the app is in front it keeps
  `GET /conversation/changes` open. Each `changed` number the backend sends loads the conversation as above, so a
  message and its answer said on another phone show here by themselves, once and in order; an answer still being
  written there is followed as it arrives (`GET /agent`). Where the member was reading further up, the conversation
  stays put; at the bottom the new messages come into view. A stream that ends is opened again after 1, 2, 4, 8 and 15
  seconds, then every 15 seconds, and on opening the backend's newest number loads what was said meanwhile. In the
  background, and after disconnecting, it is closed; coming back opens it again. A token taken back signs the phone
  out. The code is `liveChanges` in `BackendTransport.swift` and `watch` in `ChatModel.swift`.
- **A message.** `POST /agent`, read as AG-UI events (`AGUI.swift`). The reader is a plain function over the
  event lines and is tested on streams recorded from a real server (`MarcelCore/Tests/MarcelCoreTests/Fixtures`).
- **A dropped connection.** When the stream stops before the turn is over, the app asks `GET /agent`, which replays
  the turn from its first event, and the replay replaces the half reply. It tries five times over about half a
  minute. If the latest turn on the backend is an earlier one, the message never arrived.
- **A message Marcel did not answer** (the turn failed, the backend was out of reach, Marcel was still busy with an
  earlier message) leaves the conversation and is kept on the phone, in the app's settings. Under it, on Marcel's
  side: "That didn't work. Your message is kept on this phone, so you can try again.", a "What happened" that shows
  the backend's own sentence, "Try again" and "Dismiss". At the daily spending limit (code `daily_limit`) the
  backend's sentence shows instead, without "Try again", until the time the backend gives (`tryAgainAt`: midnight in the
  family's time zone; the phone's own midnight from a backend that does not say). From then on "Try again" is there,
  with the backend's sentence behind "What happened". It survives a restart. Disconnecting the phone forgets it. After
  a refusal (401) it stays, marked as the member's (home server and member id): the same member pairing again gets it
  back, and anyone else pairing on the phone removes it unseen (MAR-205).
- **Closing the app while a message is being sent.** The message is kept on the phone from before the first try. When
  the app opens again, it shows as above until the backend says otherwise. Each message goes out under an id of its
  own, also used as the turn's run id, and the backend keeps it in the conversation under that id. So the phone lets
  go of it once its turn has ended, or once the backend's newest 200 stored messages hold that id. While Marcel is still answering
  it, it shows in the conversation with the reply.
- **"Try again" never sends twice.** It first looks for the earlier tries in the newest 200 stored messages
  (`GET /conversation?limit=200`), and sends only when none is there and Marcel is not answering. Each try gets a new id:
  the backend takes an id it already holds for a message to answer again, and cuts everything said after it.
- **When the phone's answer does not arrive** (MAR-113): Marcel asked the phone something, and the home server went out
  of reach or the app closed before the answer was posted. The backend then holds the message with an open question
  after it. The app shows the message as not answered, with "Try again", and not in the conversation as well. "Try
  again" does not send the message. It asks the phone afresh and posts only that answer, so Marcel goes on where it
  was and repeats no step. Nothing the phone looked up is kept. If the member says something else first, Marcel
  no longer waits for the phone, and the message stays in the conversation as it is.
  "Dismiss" only lets go of the phone's copy: the backend has the message, so it shows in the conversation at the next
  load.
- **A reply still being written** when the app starts or comes back (the backend says `"running": true`) is
  followed with `GET /agent` as it arrives; the conversation is loaded again once it is complete. The backend adds the
  question to the conversation only then, so until then the app shows its own kept copy above the reply. For a question
  sent from another phone it shows the one the reply's first event carries (`input` of `RUN_STARTED`). The reply Marcel
  was busy with when a new message was refused is followed the same way. Going to the background lets go of it, as of any other reply,
  and coming back loads it.
- **After disconnecting**, an answer that was still under way changes nothing: not the next member's assistant, not
  their messages. Nothing more is asked or sent for the member before.
- **A long silence.** While a tool runs, the backend sends `: still working` every 15 seconds, which the app skips.
  After 45 seconds without any line, the app treats the connection as dropped.
- **Connections.** `GET /connections`, `POST /connections/<id>/sign-in` with `{"values": {...}}` (every field shown,
  nothing else) and `POST /connections/<id>/switch-off` with `{}` or `{"forget": true}`, all with the app token
  (`ConnectionsClient.swift`, `Connection.swift`). The server passes them on to the family's connection service. 422
  is a refused sign-in with the service's sentence; 400, 403 and 404 show the answer's `error` sentence; 503 or no
  network is "out of reach"; 401 sends the phone back to the welcome screen. The answer is read tolerantly: a missing
  optional part gets a default, an entry without an id is left out, and a secret flag that cannot be read counts as
  secret. These requests use a session that writes nothing to disk.
- **A connection's lists** (KIT-12c), such as the calendars a member subscribes to by link: the connection's screen
  shows a card per list with the entries' names, and opens the list's screen (`EntryListScreens.swift`,
  `EntryList.swift`): each entry's name and its value shortened ("calendar.example/work.ics"), or "Kept locked" for a
  secret list, and "Add a calendar", named after the list. Adding sends `POST
  /connections/<id>/lists/<list>/entries` with `{"name", "value"}`; an entry's screen renames (`.../<entry>/rename`
  with `{"name"}`) and removes (`.../<entry>/remove` with `{}`, after asking). 422 shows the connection's own reason
  in the amber box and keeps what was typed. A value is shown only there, to the member whose entry it is; it is not
  logged. The decoding and the requests are tested against answers recorded from the kit
  (`MarcelCoreTests/Fixtures/calendars*.json`).
- **A question** (Marcel wants to do something that needs your yes, MAR-10) is a card under what Marcel said
  (`ApprovalCard.swift`): the question in the connection's own words, each value Marcel chose in quotes and in its own
  colour, the whole content below it (the mail's text, the event's times), and the connection's yes word ("Send") or
  Yes, and No. The card comes with the turn's end (`metadata.card` of the interrupt) and with the conversation
  (`questions`), so an open one is still there after a restart and on another phone. A tap sends AG-UI's resume
  (`BackendTransport.answer`); while it is on its way the buttons wait, so a second tap sends nothing, and the backend
  carries out a yes once whatever arrives. To change something, the member types it: that counts as a no. An answered
  card says what was answered and has no buttons; one whose result nobody knows says so. Values are cleaned again in
  the app (`Approval.swift`).
- **A connection offered** (MAR-8) is a card under what Marcel said (`ConnectionOfferCard.swift`): "Connect Mail",
  that the member signs in in the app itself, and Connect. The offer (`ConnectionOffer.swift`) is the activity
  `connection_offer` the backend sends with the offer tool's result and keeps in the conversation; it holds only the
  connection's id and name. Connect opens the Connections screens at that connection's sign-in form (or its own page,
  for a connection without a form), so the card never asks for a password. Whether it is on comes from the member's
  connections (`GET /connections`, loaded when the card shows): after a sign-in that worked, the card says "Mail is
  on" and has no button.
- **A card Marcel shows** (MAR-227) stands under what Marcel said (`ShownCard.swift`), in the connection card's quiet
  look, never with the coloured edge and filled button of a card that asks for a yes. `A2UICard.swift` reads the
  activity `a2ui_card` (A2UI 1.0: text, image, row, column, list, button) from the stream and from the conversation.
  A card it cannot read in full is shown as its words. A button only puts its words in the message field
  (`ChatModel.fill`): it never sends. Its texts for VoiceOver are in `ShownCard.Words`.

## Development switches

For development and screenshots only. They are launch arguments, which a person opening the app cannot set, and
the code that reads them is left out of release builds (`Marcel/App/AppStart.swift`).

| Argument | What it does |
|---|---|
| `-MarcelDemo` | Stand-ins, no backend: already paired, not locked, a short conversation, one message sent by itself. Nothing is stored. `make run-demo` passes it |
| `-MarcelPairingLink <link>` | Pairs with this link at the welcome screen, as if it had been pasted. Real pairing |
| `-MarcelSay <text>` | Sends this message once the conversation has loaded |
| `-MarcelShowYourMarcel` | Opens "Your Marcel", the page behind the avatar, at once |
| `-MarcelCreate` | Starts with "Create your Marcel". Meant with `-MarcelDemo`: on a real backend it changes the member's own |
| `-MarcelNoLock` | No Face ID or passcode, for a simulator nobody can type into |
| `-MarcelPushAddress <hex>` | Gives the backend this push address once notifications are allowed, instead of Apple's, which a simulator does not get. With the stand-in backend, which writes down each notification in its folder, it shows which of a member's phones would be told (MAR-306) |

To try the app against the test server on the same Mac: make a pairing link there, then
`make -C src/apps/ios run EDITION=test ARGS="-MarcelNoLock -MarcelPairingLink http://127.0.0.1:7521/pair#<code>"`
(7521 is the test edition's port, `MARCEL_PORT` in `src/editions/test.env`). Plain `http` is accepted only for a
server on the same machine.

## Tests

`make -C src/apps/ios test` runs 1,443 tests in six packages:

| Package | Tests | What they cover |
|---|---|---|
| PixelKit | 53 | Every component's look, contrast, fonts, Markdown, accessibility, the member's colours |
| AvatarKit | 49 | The fifteen ready-made animals as pictures (light and dark, standing and hopping), the rules every avatar keeps, reading a recipe (broken ones give the stand-in), an avatar of a member's own (its name, every fault at once with where, the drawing as a PNG), an avatar in words, the live avatar on a screen, animation timing and states |
| MarcelCore | 547 | The pairing link, pairing against a pretend backend, where the token goes, reading recorded event streams, the conversation so far and its older pages (`before`), the phone's own copy of it (filling, what changed, a restore, another pairing, a damaged file, the file protection), reconnecting, unsent messages, the assistant's name and avatar and changing them, reading the connections answer (the kit's example service, unknown states and kinds, missing parts, a connection's lists as the kit answers them) and the connection requests, adding, renaming and removing a list's entries included, the live stream of changes (numbers read, a refused token, out of reach); the files of settings as the contract's examples have them (the member's own, a project's, the family's), a change and a whole file sent, mistakes with their line and setting, and the server's own sentence for what else went wrong; a drawing of an avatar asked for, made again and fetched, as the contract's example has it |
| MarcelChat | 746 | Opening on the phone's copy, what another phone said showing by itself (and the reader staying in place), the live stream closed in the background and opened again after a drop, out of reach in plain words, iOS's question about notifications only after the first answer and never in the way, sending, where the conversation stands as it grows (follows new words at the bottom, stays put further up), scrolling long and many answers, plain or with headings, lists and tables, without freezing (a screen that stands still for 20 s ends the run), scrolling up to the very first message page by page, the reader staying in place, a failed page tried again, coming back from the background, the reply growing, tool steps, one reply at a time, reconnecting, reloading, loading again by itself after a load that failed, a failed message kept and tried again, signed out, day lines, the failure line, the assistant's name; the connection list's groups and rows, each connection's screen, the form, signing in through the real screens, refusals, out of reach, switching off, no sign-in value left behind, and the look of the list and the form; a connection's lists (KIT-12c): the entries with their links, adding, a refused link, renaming, removing, and their look; the rows of "Your Marcel" and "This phone", the Face ID switch, look and name saved together, the fade under the avatar and the avatar's word on plain ground over a full line of text, and the look of "Your Marcel", Look and name, Behaviour and This phone, the day line and the status word, every row of "Your Marcel" and a connection's page at every text size; the member's own long message whole, inside the margins and its end in view at every text size on the smallest iPhone, also when the size changes while the conversation is open; "Create your Marcel" and "Your Marcel": shuffling, keeping, saving each step, out of reach, a slow connection, and their look; pairing, disconnecting, and a change reaching every screen (`PhoneModel`); what VoiceOver reads for the tones and the avatar, and a VoiceOver double tap on them; a reply as VoiceOver reads it (each table row once, a heading only the heading, each link an action of its own sentence); Copy and Share on a message and an answer: the text they take, their VoiceOver actions, none while an answer is arriving; the settings: what was changed first, one change at a time, a mistake beside its setting, what somebody else saved meanwhile kept beside what the member gave, the look, and the list as pictures in light, dark and the largest text; a drawing of an avatar: one at a time, sent back with its faults until it passes, the server's sentence as it comes, going on after the app was closed, and nothing coming back of what was forgotten while it was made |
| MarcelWelcome | 38 | The lock, the member's avatar on it, the welcome steps (choose, camera, paste at once, type, back, a refused link, copied text that is no link never shown), what VoiceOver reads for the link field, the "No camera here" note at every text size, every button and field of each step reached and tapped at every text size on the smallest iPhone (also with the keyboard up), and the look of each welcome step and the lock screen |
| MarcelWidget | 10 | The home-screen widget: the assistant's name and avatar, a phone without a card, a rename and a new look, the bubble colour behind it and words that read well on it, a tap that opens the conversation, a long name in its box, and its look light and dark |

Some tests compare a drawn picture with a saved PNG (in `__Snapshots__` folders). The PNGs match one simulator
version, iOS 27.2. On another version those tests stop and say so. The PNGs were recorded on the iOS 27.2 build
24B8117; the other iOS 27.2 build, 24B91016s, draws the same pictures (its tests pass unchanged). A simulator keeps
the iOS version it was made with, so make a new one for the tests:

    xcrun simctl create "Marcel Bot Tests" com.apple.CoreSimulator.SimDeviceType.iPhone-17 \
      com.apple.CoreSimulator.SimRuntime.iOS-27-2

After a deliberate change to how something
looks, record new pictures with `make -C src/apps/ios record-PixelKit` (or `record-AvatarKit`,
`record-MarcelWelcome`), look at them, and commit them. MarcelChat's pictures (the connection list and form, "Your Marcel" and its pages, the day line and status word) have no
`record-` command yet: use `SIMCTL_CHILD_MARCELCHAT_RECORD=1 make -C src/apps/ios test-MarcelChat`, then run the tests again.

There is no picture test of the whole conversation screen yet (the blur cannot be drawn outside a real screen).
Tapping through the app is not part of `make check`. Thirty-one fixed journeys do it on a simulator, each against a
stand-in server of its own, with `make -C src/apps/ios journeys`; and a session can tap through the app by hand from
the terminal with `scripts/hands.py`. Both always start the test Marcel. See
[Using the app from the command line](../../../docs/testing-the-app.md).

## Where it came from

This folder and the three shared packages were carried over from the earlier Marcel: the public repository
`shbunder/marcel`, branch `next`, folder `src/apps/ios`, at commit `67f0973e65eac19b9718b3a32b0d4133f78fb916`. What changed
on the way: the shared packages moved one folder up, every name of an edition now comes from `src/editions/`, and the
command that put the test app on an iPhone was left behind. What follows is how that app itself came to be.

The October 2026 app (its code is in git history, about 42,000 lines) was the source.

**Brought over**

- `PixelKit`, as it was, minus three components (see below). Fonts and their licence texts included.
- `AvatarKit`: the view, the animation timing, the fifteen ready-made animals.
- From the old welcome package: the welcome screen, the QR scanner, the Face ID lock.
- From the old chat package: only small view pieces (the bubble row, the reply row).
- The Keychain token store, the test runner, and the project file, trimmed to one target.

**Written new**

- `MarcelCore`: the message type, `ChatTransport` and its real and canned versions, the pairing link reader, pairing.
- The conversation's model and screen in `MarcelChat`, and `Marcel/App`.
- `Makefile` and `scripts/simulator.py`.

**Left behind**

- The link to the old backend (`MarcelKit`): its generated client, its local database, its live stream, push keys.
- The screens for quests, the map, items, the notebook and settings, the look picker, and "Meet your helper".
- From the old chat: cards, approvals, mentions, reply quotes, the side chat, projects and the helper picker.
- From `PixelKit`: `QuestCard`, `ArtifactCard` and `PixelTabBar`.
- From `AvatarKit`: fetching an avatar per helper from the old backend.
- The notification extension, the push entitlement and the push relay setting.

**Known differences from the design**

- All three screens follow ADR-015: the plain neutral background of the brand set, your bubble in a soft tint of
  your Marcel's main colour, and what you tap to act ("Scan the code", "Connect", "Unlock", send, "Try again") in its second colour
  with dark text. Every screen reads these from one setting (`memberLook`, set in `Marcel/App/RootView.swift`). Links in Marcel's replies are
  underlined in the text colour. The app icon is the same for every
  member: the two square eyes on gold.
- The avatar thinks, works on its laptop while a tool runs, and talks while the words arrive.
- The first conversation does not greet the new member or offer to connect a calendar (wireframe "Create: first").
- The home-screen icon is a set of loose PNGs, so there is no dark or tinted icon.
