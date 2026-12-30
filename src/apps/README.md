# The apps

The iPhone app, the Mac app, and the Swift packages they share. You need a Mac with Xcode.

| Folder | What it is |
|---|---|
| `PixelKit/` | The design kit: colours, fonts and components. Marcel's look on every device |
| `AvatarKit/` | The avatars, drawn and moved by code |
| `MarcelCore/` | What an app knows about the server: signing in, the member's devices, the conversation, where the sign-in is kept |
| `MarcelChat/` | The conversation, as both apps show it, and the screens behind the avatar |
| `MarcelWidget/` | What the iPhone's home-screen widget draws |
| `ios/` | The iPhone app, with its widget and its place in the share sheet. See [ios/README.md](ios/README.md) |
| `mac/` | The Mac app and its window. See [mac/README.md](mac/README.md) |
| `scripts/edition.py` | Gives each build the names of its edition, from `src/editions/` |

`make install-mac-app EDITION=test` puts the test Marcel's Mac app in Applications
([mac/README.md](mac/README.md), "Installing"). `make install-iphone-app EDITION=test` puts the iPhone app on an
iPhone this Mac can reach ([ios/README.md](ios/README.md), "On an iPhone").

## Checking

From the top folder:

```sh
export MARCEL_SIMULATOR="Marcel Bot Tests"
make check-apps
```

It builds both apps for both editions, checks that every text has Dutch, and runs the tests of the scripts, of the
six packages of the iPhone app in the simulator you named, and of the Mac's window on this Mac. The simulator must
exist already, with iOS 27.2; how to make one is in [ios/README.md](ios/README.md), under "Tests".

## The two editions

The real Marcel and the test Marcel are the same apps. The name, the app's id, the start of its links, the icon, the
server to look for and the Apple team that signs come from `src/editions/family.env` or `src/editions/test.env`, chosen with `EDITION`. Nothing about an edition is
written in the code or in the Xcode project. More in [ios/README.md](ios/README.md), under "The two editions".
