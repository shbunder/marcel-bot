# The first version

**It is finished when this works, with the test edition:** the server runs on one computer. An iPhone and a Mac sign in
as the same person. On the Mac you make a project with a sidekick and lend it a folder. On the iPhone you ask the
sidekick about a file in that folder and get the answer. With the Mac off you can still talk with the sidekick, and
your question about the file is answered by itself once the Mac is back.

## Steps

| | Server | Apps | Done |
|---|---|---|---|
| 1 | Carried over from the earlier Marcel into `src/server/`: conversation, members, costs, copies | Carried over into `src/apps/`: the shared packages and the iPhone app. They build and pass their tests | Both |
| 2 | `make install-server`, on Linux and on a Mac, for either edition | The Mac app's window and `make install-mac-app`, for either edition | Both. The server is not installed on a Mac for real yet |
| 3 | Devices: signing in with a code, the list, signing one out | Signing in on the iPhone and the Mac, and approving a new device. `make install-iphone-app`, to try it on a real iPhone | Both. `make install-iphone-app` is not run against a real iPhone yet |
| 4 | The link to a device, and the tools a device offers | The Mac lends folders, read only. The iPhone gives its place | Both. Not tried by hand yet: choosing a folder on the Mac, and the iPhone's switch for its place |
| 5 | Projects with a sidekick, and work that waits for a device | Projects and the talk with a sidekick, on both | Both. Making a project is in the Mac app only. Not tried by hand yet: making one there, and with a real AI |
| 6 | An avatar of your own from a description: the AI writes the recipe | The app checks, draws and offers it, for Marcel and for a sidekick | Server. Not tried with a real AI yet: the test server has no key |
| 7 | Settings in one home each, as a list and as a file; AI accounts and levels | Settings: changed ones first, the file, and the field on top (⌘K) that finds and changes them; the model of each bot | Both. Not tried with a real AI yet, and the family's settings on the Mac not by hand |
| 8 | Nothing new: the requests are there since step 6 | "Your Marcel" on the Mac: its avatar, name and tone, as on the iPhone | |

Not in the first version: changing files on a Mac, tasks, flows, workers, GitHub, routines, the family's costs page, the web.

Next after it, in this order: connections and side chats in the Mac app, then a page that shows what Marcel remembers,
where you can take something away.

## Installing

`make install-server`, `make install-mac-app` and `make install-iphone-app` are separate steps, on the same computer or not.
The apps are built on a Mac with Xcode. With
`EDITION=test` they install the test Marcel. The steps are the same; only the values in `src/editions/` differ.
What is installed is the branch you are on.

- The server runs as a service of your own user, without Docker: systemd on Linux, launchd on a Mac. It starts again
  after a restart of the computer.
- Installing again puts the new version in place and keeps the data. When it does not start, the version before comes back.
- For the real edition only: from another branch than `main` the command asks first, it always makes a copy of the data,
  and it asks again when the way the data is kept has changed.
- `make uninstall-server` and `make uninstall-mac-app` take away the program and leave the data.
