# MarcelLink

What a device lends its member's Marcel, and the link the server asks it over. The rules are in
`docs/contract.md`, under "The link".

It has two parts.

- **`LentFolders`** reads the folders a member lent on a Mac, and refuses everything else. It uses nothing from
  outside, so the part that guards the member's files is small.
- **`MarcelLink`** keeps the link to the server open and answers over it. It speaks MCP (the Model Context
  Protocol), an open standard for offering tools to an AI, with the official MCP Swift SDK.

## What a device lends

| Device | What | When |
|---|---|---|
| Mac | The folders its member lent: listing, reading and searching, never writing | While the app is open |
| iPhone | Where it is | While the app is open, and only after the member turned it on in Marcel |

A device tells the server only about what its member lent. A Mac with no lent folder offers nothing, and neither
does an iPhone whose member did not turn its place on. So the list of devices says of each one what is true now.

## What a lent folder never gives

The Mac checks every request itself, whatever the server asks.

- Nothing outside the folder, also not through a link inside it. This is checked on the file that was really
  opened, not on its name before opening.
- Nothing in the usual places for keys. The contract names `.env` files, private keys, `.ssh`, `.git/config` and
  the server's own folders. In full, the Mac skips:
  - a name that starts with `.env` or ends in `.env`, such as `.env.local` and `secrets.env`;
  - private keys by their name: `id_rsa`, `id_ed25519`, `id_ecdsa`, `id_dsa`, and files that end in `.pem`, `.key`,
    `.p12`, `.pfx`, `.p8`, `.ppk`, `.jks`, `.keystore` or `.kdbx`;
  - the folders `.ssh`, `.gnupg`, `.aws`, `.kube`, `.docker`, `.azure`, `.terraform.d`, `.password-store` and
    `Keychains`;
  - the files `.netrc`, `.git-credentials`, `.npmrc`, `.pypirc`, `.pgpass`, `.htpasswd`, `.vault-token` and
    `.my.cnf`;
  - `.git/config`, `.config/gh`, `.config/gcloud`, `.config/op`, `.config/rclone`, `.cargo/credentials` and
    `.cargo/credentials.toml`;
  - `.zsh_history` and `.bash_history`: what was typed in a terminal, passwords among it;
  - **Marcel's own server**, which may run on the Mac that lends: every folder whose name starts with `.marcel`,
    a folder that starts with `marcel` inside `.config`, and one that starts with `marcel` and ends in `-backups`.
    They hold every member's conversations, the copies of them, and that computer's keys;
  - everything in the `Library` folder of somebody's home, where apps keep their own sign-ins, wherever that home
    stands: on this disk, on an old Mac's disk, in a copy of a disk. Two folders in it are not skipped, because
    they hold the member's own documents: `Mobile Documents` (iCloud Drive) and `CloudStorage` (Dropbox, Google
    Drive, OneDrive). Inside those two the names above are still skipped;
  - any file that starts as a private key, under whatever name.
- **This goes by names and places only.** Everything else in a lent folder can be read, also a password that
  somebody wrote in a document. The app says so where a folder is lent.
- Names are compared without capitals, so `.ENV` and `ID_RSA` are skipped like `.env` and `id_rsa`.
- A path is cut and compared by its bytes. Swift's own letters would join an accent at the start of a name to the
  slash before it, and then miss where one name ends and the next begins.
- A pipe or a device is not even opened. Opening one can do something by itself: a serial port signals what is
  plugged into it.
- An answer is counted as it is written on the link. A quote or a backslash takes two bytes there and a control
  sign six, so a file full of them is given in smaller parts and stays under the contract's megabyte.
- A number from the server that fits no whole number, such as 1e300, is taken as the largest there is. Nothing the
  server sends stops the app.
- A skipped file's **name** shows in the list of its folder. Its content is never read, and a search never finds a
  line of it.
- A file or folder that is only in iCloud is not fetched, also not a folder on the way to what was asked. The
  answer says it is not on this Mac. With a folder in iCloud Drive this happens every day.
- A folder that is itself one of those places, such as `.ssh`, cannot be lent at all.
- A whole home folder or a whole disk can be lent, but the app asks once first. The places above stay skipped in
  it.

A folder that was taken back is gone at once, also for a request that is under way. A Mac that is signed out takes
every folder back: whoever signs in next lends their own.

## What it brings from outside

Only `MarcelLink` uses code from outside, and no other package of the apps may. Every version is written down in
`Package.resolved`, here and beside each Xcode project, and the build takes no other
(`-disableAutomaticPackageResolution`). A test holds the files to each other
(`../mac/scripts/test_project.py`).

Five packages end up in the app:

| Package | Version | Licence | What it is for |
|---|---|---|---|
| [swift-sdk](https://github.com/modelcontextprotocol/swift-sdk) (the MCP Swift SDK) | 1.0.0 | Apache-2.0, with older parts still under MIT | Speaks MCP |
| [swift-system](https://github.com/apple/swift-system) | 1.9.1 | Apache-2.0 | Used by the SDK |
| [swift-log](https://github.com/apple/swift-log) | 1.18.0 | Apache-2.0 | Used by the SDK |
| [swift-crypto](https://github.com/apple/swift-crypto) | 5.4.0 | Apache-2.0 | Used by the SDK |
| [yams](https://github.com/jpsim/Yams) | 6.4.1 | MIT | Used by the SDK |

Four more are fetched when the app is built, because the SDK's own examples and tests name them. They are **not**
built into the app:

| Package | Version | Licence |
|---|---|---|
| [swift-nio](https://github.com/apple/swift-nio) | 2.106.1 | Apache-2.0 |
| [swift-collections](https://github.com/apple/swift-collections) | 1.7.8 | Apache-2.0 |
| [swift-atomics](https://github.com/apple/swift-atomics) | 1.3.1 | Apache-2.0 |
| [swift-asn1](https://github.com/apple/swift-asn1) | 1.8.1 | Apache-2.0 |

The first build fetches these from GitHub, so it needs the internet once.

### Taking a newer version

1. Change the version in `Package.swift`.
2. Run `swift package resolve` in this folder.
3. Copy `Package.resolved` to `../mac/MarcelMac.xcodeproj/project.xcworkspace/xcshareddata/swiftpm/` and to
   `../ios/Marcel.xcodeproj/project.xcworkspace/xcshareddata/swiftpm/`, and run `swift package resolve` in
   `../mac/Window`.
4. Change the versions in the two tables above.
5. Run `make check-apps EDITION=test` from the top of the repository.

## Tests

```
swift test
```

They run on this Mac, with no simulator and no real server: a test plays the server over a real WebSocket. The
search over 100,000 files takes about half a minute.
