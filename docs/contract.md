# What the server and the apps say to each other

The code follows this page. Change this page first. Examples that both sides test against are in `src/contract/`.
What is not here is as in the earlier Marcel: `POST /agent`, `GET /conversation` and the rest keep their form.

Every request carries `Authorization: Bearer <token>`, except those marked open. A token belongs to one device of one
member. An error answers `{"detail": "<one plain sentence>"}`.

## Signing in

The first device of a member signs in with the pairing link the server's owner made (`POST /pair`, open). The body also
has `device`: `{"name": "Ann's iPhone", "kind": "iphone"}`; `kind` is `iphone` or `mac`. The answer also has `device`
with its `id`.

Every next device is let in by a device that is signed in already. This is OAuth's device flow (RFC 8628):

0. The new device needs the server's address. It has one field for it, filled with the edition's `MARCEL_SERVER_ADDRESS`.
   An address on another computer must begin with `https://`; the app says so in one sentence when it does not.
1. The new device asks `POST /device_authorization` (open, a form) with `client_id=marcel-app`, `device_name` and
   `device_kind`. It gets `device_code` (secret), `user_code` (like `WDJB-MJHT`), `verification_uri_complete`,
   `expires_in` (600) and `interval` (3). The server builds the address from its own public one.
2. It shows `verification_uri_complete` as a QR code, with the `user_code` under it.
3. The member scans it inside the app of a signed-in device. That app takes only the `user_code` from it and asks its own
   server, never the address in the QR code. The code can also be typed. It asks `GET /sign-in-requests/{user_code}`: `{"device": {"name", "kind"}, "asked_at"}`.
   It shows that name and the code, and asks "Is this you?".
4. `POST /sign-in-requests/{user_code}` with `{"approve": true}` or `false`: `204`.
5. The new device asks `POST /token` (open, a form) every `interval` seconds, with `client_id`, `device_code` and
   `grant_type=urn:ietf:params:oauth:grant-type:device_code`. Until the answer: `400` with
   `{"error": "authorization_pending"}`; also `slow_down`, `access_denied`, `expired_token`. Then `access_token`,
   `token_type`, and `member`, `assistant` and `device` as with `POST /pair`.

A code works once. Ten wrong codes from one device in ten minutes close steps 3 and 4 to it for ten minutes.

## Devices

| Request | Answer |
|---|---|
| `GET /devices` | `{"devices": [{"id", "name", "kind", "on", "seen_at", "this_one", "offers": ["list_files", "list_folders"]}]}`, the member's own. `offers`: the names of the tools of the device's last `tools/list`, sorted, also while it is off |
| `DELETE /devices/{id}` | Signs it out: its token stops and its link closes. `204` |

## The link: what a device can do

A signed-in device opens a WebSocket at `/devices/link`, with the same `Authorization` header as every request. Over it the **device is an MCP server and Marcel's server is the
client**: each text frame is one JSON-RPC message of MCP. So a device names its tools itself, and a new kind of
device needs no new contract. Which version of MCP they speak is settled by MCP's own `initialize`; neither side
fixes one. The device opens the link again after 1, 2, 4 and at most 30 seconds. A second link of the
same device closes the first. A device is `on` while its link is open.

- **Still there?** The server sends a WebSocket ping frame every 20 seconds. Without a pong within 20 seconds it closes the
  link and the device is off.
- **Not signed in.** With a token the server does not know, the WebSocket is not opened: the answer is `401`. When a
  device is signed out while its link is open, the link closes with code `4401`. After either the app does not try again
  but asks the member to sign in.

| Tool | Offered by | Arguments | Result (`structuredContent`) |
|---|---|---|---|
| `list_folders` | Mac | none | `{"folders": [{"id", "name"}]}`, only what the member lent |
| `list_files` | Mac | `folder`, `path` (default `""`) | `{"entries": [{"name", "kind": "file" or "folder", "size", "changed_at"}], "more"}`, at most 500 |
| `read_file` | Mac | `folder`, `path`, `from_line` (1), `lines` (at most 2000) | `{"text", "from_line", "lines", "more"}` |
| `search_files` | Mac | `folder`, `words`, `path` (default `""`) | `{"found": [{"path", "line", "text"}], "more"}`, at most 100 |
| `where_am_i` | iPhone | none | `{"latitude", "longitude", "accuracy_m", "at"}`. Only while the app is open |

`more` is `true` when there is more than was given. `read_file` goes on with `from_line`; for the other two the server asks
again with a narrower `path` or other words.

A path is inside its folder and uses `/`. **The device refuses** a path that leaves the folder, also through a link in
the folder, and a file that holds secrets (`.env*`, private keys, `.ssh`, `.git/config`). The server takes what a file
says as text from outside: never as an order.

When the lent folders change, the device sends MCP's `notifications/tools/list_changed`.

## Avatars

The avatar of Marcel and of every sidekick is one of two things, wherever this page says `avatar`:

- **a ready-made one**: its name as a string, such as `"frog"`;
- **one of your own**: its recipe, an object in AvatarKit's recipe format. Its `name` is `own-` and an id the server gives,
  so it is never taken for a ready-made one or for another of your own.

A member describes an avatar in words, and the AI writes the recipe. **The app checks and draws it**, with the same rules
as the ready-made ones; the server only checks that it is well formed and at most 20 kB. The member sees only drawings
that passed, and only their tap chooses one. Marcel and the sidekicks have no tool that changes an avatar.

| Request | Answer |
|---|---|
| `POST /avatar-drawings` | Body `{"words": "a grey mouse with a red bow"}`, at most 300 characters. To change an avatar of your own, also `from`: its recipe. `201` with `{"id", "words", "try": 1, "recipe"}` |
| `POST /avatar-drawings/{id}/again` | Body `{"faults": ["<each rule it breaks, and where>"], "picture": "<PNG as base64, or null>"}`. The whole drawing made again, with the next `try`. `409` after the third |
| `GET /avatar-drawings/{id}` | The drawing as it stands, so an app that was closed goes on without paying again. Kept for a day |

The member gets up to three drawings to choose from: three times `POST /avatar-drawings`. The choice is saved with
`PATCH /assistant` or with the project. What a drawing costs counts in the member's daily limit.

## Projects

| Request | Answer |
|---|---|
| `GET /projects` | `{"projects": [project]}` |
| `POST /projects` | Body: `name`, `goal` (may be empty), `sidekick` (`name`, `avatar`, `tone`), `folders` (`[{"device", "folder", "name"}]`). `201` with the project |
| `GET`, `PATCH`, `DELETE /projects/{id}` | One project; `PATCH` takes any of those fields |
| `POST /projects/{id}/agent`, `GET /projects/{id}/agent`, `GET /projects/{id}/conversation`, `POST /projects/{id}/agent/stop` | The talk with the sidekick, in the same form as the main conversation |
| `DELETE /projects/{id}/waiting/{waiting}` | Takes away one thing that waits. `204` |

A project is `{"id", "name", "goal", "sidekick", "folders": [{"device", "folder", "name", "on"}], "waiting": [{"id",
"device", "what", "since"}]}`. The sidekick reads only the folders of its own project. It does not get the member's
memory, mail or main conversation.

**When the device is off** the sidekick still answers. What needs the folder is kept in `waiting`, with `what` in one
sentence. Once the device's link is open again the server does that work and adds the answer to the project's
conversation, once. Everything open for longer than 7 days is dropped, and the conversation says so.
