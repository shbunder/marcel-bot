# The apps

The iPhone app, and the Swift packages it shares with the Mac app. You need a Mac with Xcode.

| Folder | What it is |
|---|---|
| `PixelKit/` | The design kit: colours, fonts and components. Marcel's look on every device |
| `AvatarKit/` | The avatars, drawn and moved by code |
| `MarcelCore/` | What an app knows about the server: pairing, the conversation, where the sign-in is kept |
| `ios/` | The iPhone app, with its widget and its place in the share sheet. See [ios/README.md](ios/README.md) |
| `scripts/edition.py` | Gives each build the names of its edition, from `src/editions/` |

There is no Mac app yet. It is step 2 of [the plan](../../docs/plan.md), and until then `make install-mac-app` stops
and says so.

## Checking

From the top folder:

```sh
export MARCEL_SIMULATOR="Marcel Bot Tests"
make check-apps
```

It builds the iPhone app for both editions, checks that every text has Dutch, and runs the tests of the scripts and
of the six packages in the simulator you named. The simulator must exist already, with iOS 27.2; how to make one is
in [ios/README.md](ios/README.md), under "Tests".

## The two editions

The real Marcel and the test Marcel are the same app. The name, the app's id, the start of its links and the icon
come from `src/editions/family.env` or `src/editions/test.env`, chosen with `EDITION`. Nothing about an edition is
written in the code or in the Xcode project. More in [ios/README.md](ios/README.md), under "The two editions".
