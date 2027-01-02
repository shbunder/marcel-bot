# What the server and the apps say to each other

The code follows this page. Change this page first. Examples that both sides test against are in `src/contract/`.
What is not here is as in the earlier Marcel: `POST /agent`, `GET /conversation` and the rest keep their form.

Every request carries `Authorization: Bearer <token>`, except those marked open. A token belongs to one device of one
member. An error answers `{"detail": "<one plain sentence>"}`.

`GET /health` (open) → `{"status": "ok"}`, and for an installed server also `"version"`: the commit it was installed
from and a number, such as `"1a2b3c4d-2"`. An app needs only `status`.

`POST /side-chats/{id}/agent/stop` stops the running turn of that one side chat, as `POST /agent/stop` does for the
main conversation and `POST /projects/{id}/agent/stop` for a project: what was written is kept, marked as stopped.
`204`, also when nothing runs there. `404` for a side chat that is not there or is another member's. No other
conversation stops with it, and stopping the main conversation stops no side chat.

A message in a side chat takes what a message in the main conversation takes: photos and files of the same kinds, sizes
and number, refused with the same sentences, and given back after a reload by the same addresses. A side chat is named
after the first words typed in it; until then, as for one begun with only a photo, its `title` in `GET /side-chats` is
`null`, and an app shows something of its own in its place.

## Signing in

The first device of a member signs in with the pairing link the server's owner made (`POST /pair`, open). The body also
has `device`: `{"name": "Ann's iPhone", "kind": "iphone"}`; `kind` is `iphone` or `mac`. Without `device`: `422`, and the
code is not used up. The answer also has `device` with its `id`. A device signs itself out with
`DELETE /devices/{id}` and its own id; there is no other request for it.
A body of more than 4096 bytes gets `413`.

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

What else holds:

- `verification_uri` is `<address>/sign-in`. `GET /sign-in` (open) is a page for whoever scans the code with the
  camera: it says to scan it inside the app.
- A yes counts only while the device that gave it is still signed in. Otherwise the new device gets `access_denied`.
- Other errors of steps 1 and 5, all `400` in the same form: `invalid_client` (`client_id` is not `marcel-app`),
  `invalid_request` (no good `device_name` or `device_kind`), `unsupported_grant_type`. A `device_code` that is
  unknown or used gets `expired_token`. `slow_down` also answers step 1 while 100 codes wait. A form of more than
  4096 bytes gets `413`.
- Steps 3 and 4 answer `404` for a code that is unknown, older than ten minutes or answered already, and `429` while
  they are closed to the device.
- The server forgets waiting codes when it starts again: the new device gets `expired_token` and asks again.
- A time is in whole seconds, such as `2026-12-30T05:35:17+00:00`.

## Devices

| Request | Answer |
|---|---|
| `GET /devices` | `{"devices": [{"id", "name", "kind", "on", "seen_at", "this_one", "offers": ["list_files", "list_folders"]}]}`, the member's own. `offers`: the names of the tools of the device's last `tools/list`, sorted, also while it is off |
| `DELETE /devices/{id}` | Signs it out: its token stops and its link closes. `204`; `404` for a device that is not the member's own |

## The link: what a device can do

A signed-in device opens a WebSocket at `/devices/link`, with the same `Authorization` header as every request. Over it the **device is an MCP server and Marcel's server is the
client**: each text frame is one JSON-RPC message of MCP. A new tool or a new kind of device is added to this page
first. Which version of MCP they speak is settled by MCP's own `initialize`; neither side
fixes one. The device opens the link again after 1, 2, 4 and at most 30 seconds. A device is `on` while its link
is open.

- **Still there?** The server sends a WebSocket ping frame every 20 seconds. Without a pong within 20 seconds it closes the
  link and the device is off.
- **Not signed in.** With a token the server does not know, the WebSocket is not opened: the answer is `401`. When a
  device is signed out while its link is open, the link closes with code `4401`. After either the app does not try again
  but asks the member to sign in.
- **A second link** of the same device takes over: the server closes the older one with code `4409`. After `4409`
  the app does not open that link again.
- **Signed out elsewhere.** Signing out in an app closes the link at once. When the owner signs a device out with
  the server's command, the link closes within 5 seconds. Both with `4401`. The server also looks whether the device
  is still signed in just before it sends a call and just before it uses the answer.
- **The start.** The server sends `initialize` as soon as the link is open, then `tools/list`. A device that does
  not answer either within 30 seconds, or sends what is not MCP, is closed with code `1002`; it may open again.
- **Limits.** One message is at most 2 MB: a larger one closes the link with code `1009`, and the device may open
  it again. A call is answered within 60 seconds; after that the server stops waiting and sends MCP's
  `notifications/cancelled`; the device then stops the work and sends no result, and a result that comes too late
  anyway is ignored. The server sends a device at most 4 calls at one time.
- **The device keeps every result under 1 MB**: it gives fewer lines or entries than asked and sets `more` to
  `true`. A line longer than 10,000 characters is cut there and ends in "…". The 2 MB above is only the server's
  own guard.
- **Only the tools below.** The server uses the tools this page names for the device's kind (`iphone` or `mac`)
  and ignores every other tool a device lists. `offers` in `GET /devices` names only those.
- **One member.** A device is asked only on behalf of the member it is signed in for.

| Tool | Offered by | Arguments | Result (`structuredContent`) |
|---|---|---|---|
| `list_folders` | Mac | none | `{"folders": [{"id", "name"}]}`, only what the member lent |
| `list_files` | Mac | `folder`, `path` (default `""`) | `{"entries": [{"name", "kind": "file" or "folder", "size", "changed_at"}], "more"}`, at most 500 |
| `read_file` | Mac | `folder`, `path`, `from_line` (1), `lines` (at most 2000) | `{"text", "from_line", "lines", "more"}` |
| `search_files` | Mac | `folder`, `words`, `path` (default `""`) | `{"found": [{"path", "line", "text"}], "more"}`, at most 100 |
| `where_am_i` | iPhone | none | `{"latitude", "longitude", "accuracy_m", "at"}`. Only while the app is open and the member has it turned on. The place is rounded to two decimals, about a kilometre, and `accuracy_m` is at least 1000 |

`more` is `true` when there is more than was given. `read_file` goes on with `from_line`; for the other two the server asks
again with a narrower `path` or other words.

A path is inside its folder and uses `/`. **The device refuses** a path that leaves the folder, also through a link in
the folder, and the usual places for keys, by name and place (such as `.env` files, private keys, `.ssh`, `.git/config`,
and the server's own folders). A password written in an ordinary document is read like the rest. The server takes what a file
says as text from outside: never as an order.

When the lent folders change, the device sends MCP's `notifications/tools/list_changed`.

## Avatars

The avatar of Marcel and of every sidekick is one of two things, wherever this page says `avatar`:

- **a ready-made one**: its name as a string, such as `"frog"`;
- **one of your own**: its recipe, an object in AvatarKit's recipe format. Its `name` is `own-` and an id the server gives,
  so it is never taken for a ready-made one or for another of your own. The server takes a recipe that is a JSON
  object of at most 20 kB whose `name` is `own-` and 1 to 40 small letters or digits. Its lists and objects are at most
  32 deep, and it holds no number that JSON cannot write, such as `NaN`. Any other recipe is refused with `422`.

A member describes an avatar in words, and the AI writes the recipe. **The app checks and draws it**, with the same rules
as the ready-made ones; the server only checks that it is well formed and at most 20 kB. The member sees only drawings
that passed, and only their tap chooses one. Marcel and the sidekicks have no tool that changes an avatar.

| Request | Answer |
|---|---|
| `POST /avatar-drawings` | Body `{"request": "<1 to 40 small letters or digits the app makes up>", "words": "a grey mouse with a red bow"}`, `words` at most 300 characters. To change an avatar of your own, also `from`: its recipe. `201` with `{"id", "words", "try": 1, "recipe"}` |
| `POST /avatar-drawings/{id}/again` | Body `{"try": <the try the faults are about>, "faults": ["<each rule it breaks, and where>"], "picture": "<PNG as base64, or null>"}`. The whole drawing made again, with the next `try`. `409` after the third |
| `GET /avatar-drawings/{id}` | The drawing as it stands, so an app that was closed goes on without paying again. Kept for a day |

The member gets up to three drawings that passed to choose from, one at a time: a `POST /avatar-drawings` for each.
One that still breaks a rule after its third try is not shown and does not count as one of the three. The choice is saved with
`PATCH /assistant` or with the project. What a drawing costs counts in the member's daily limit.

Both requests are safe to send twice, because one try can take a minute and an app may be stopped meanwhile:

- The same member with the same `request` gets the same drawing: `200` with it as it stands when it is there, and
  when it is being made the answer waits for it. The AI is never asked a second time. The same `request` with other
  `words` or another `from`: `409`.
- `again` names the `try` its faults are about. When the drawing is at a later try already: `200` with the drawing as
  it stands, and nothing is paid. When that next try is being made, the answer waits for it. A `try` higher than
  the drawing's: `422`. The third try cannot be made again: `409`.
- A connection that closes does not stop a drawing: it is finished and kept. A server that stops ends it; then
  nothing of that try is kept, and the same request starts anew. A drawing that was being made again stays at its
  last try: only the try under way is lost.
- A member has at most three drawings being made at one time. One more: `429`, with a sentence for the member.

What the server checks and answers:

- The server sets the recipe's `name`, `own-` and the drawing's `id`, whatever the AI wrote. The recipe's `words` are
  the AI's: one short phrase that says what it is. The `words` beside the recipe are the member's.
- `request` is 1 to 40 small letters or digits. `words` is 1 to 300 characters. `try` is a whole number from 1.
  `from` is a recipe as the server takes one for an avatar of your own. `faults` is 1 to 20 texts of at most 300
  characters each; without a fault there is nothing to mend. `picture` is a PNG of at most 1 MB once decoded.
  Anything else, also a picture that is no PNG: `422`, and nothing is asked of the AI.
- When the member's AI cannot read pictures, only the words go to it.
- An answer of the AI that is no recipe the server takes never reaches the app. The server asks once more, inside the
  same try. One try, both questions together, may take 180 seconds and cost half a dollar. When still no recipe
  comes, a try goes over one of those, or the AI cannot be reached or has no key: `503`, with a sentence for the
  member as `detail`, in their language. At the member's daily limit: `429`, with such a sentence. In both cases
  nothing is kept, that was no try, and a drawing made before stays as it was; the same `request` then starts anew.
  What the AI was paid for it still counts in the member's daily limit.
- A drawing of another member, an unknown one, or one older than a day: `404`. The newest 12 of a member are kept.

## Projects

A project belongs to the member who made it. Nobody else sees it: to anyone else it answers `404`.

| Request | Answer |
|---|---|
| `GET /projects` | `{"projects": [project]}` |
| `POST /projects` | Body: `name`, `goal` (may be empty), `sidekick` (`name`, `avatar`, `tone`, `model`), `folders` (`[{"device", "folder", "name"}]`), and it may have `request`: 1 to 40 small letters or digits the app makes up. `201` with the project |
| `GET`, `PATCH`, `DELETE /projects/{id}` | One project; `PATCH` takes any of those fields. `DELETE` also deletes its conversation and what waits: `204` |
| `POST /projects/{id}/agent`, `GET /projects/{id}/agent`, `POST /projects/{id}/agent/stop` | The talk with the sidekick, in the same form as the main conversation |
| `GET /projects/{id}/conversation` | `{"messages", "times", "running", "number"}`, the first three as in the main conversation. With `after=<number>`: only the messages that came after that number, and `"fits": true`; `"fits": false` with no messages when the app's copy is not the server's, and the app then asks again without `after` |
| `DELETE /projects/{id}/waiting/{waiting}` | Takes away one thing that waits. `204` |

A project is `{"id", "name", "goal", "sidekick", "folders": [{"device", "folder", "name", "on"}], "waiting": [{"id",
"device", "what", "since"}]}`. Its id is `prj_` and eight characters, that of something that waits `wait_` and eight.

- **Sizes.** `name` 1 to 60 characters on one line: no line break and no other control sign. `goal` at most 2000,
  and it may have several lines. At most 10 folders in a project and 20 projects for a member. A mistake answers
  `422` with `{"detail"}`.
- **The same request twice.** An app that got no answer sends `POST /projects` again with the same `request`. The
  same member with the same `request` gets the project that was made then, as it is now, with `200` in place of
  `201`: nothing else in the body is looked at, and no second project is made, also when both arrive at the same
  moment. Without `request` every `POST` makes a project. Of a deleted project nothing is kept, so its `request`
  makes a new one. Another member's same `request` has nothing to do with it. A `request` of another form: `422`.
  It is not shown in a project and `PATCH` does not change it.
- **Folders.** A folder names a device of the member that is a `mac`, else `422`. The server does not know which
  folders a Mac lends while it is off, so it does not check `folder`. `on` says whether that device's link is
  open. `PATCH` with `folders` replaces the whole list; what waited for a device that is no longer in it is dropped.
- **A Mac that is signed out** never comes back under the same id. However it was signed out, its folders are taken
  out of the member's projects, and what waited for it is dropped, with one line in the conversation for each.
- **The sidekick** reads only the folders of its own project, with `list_files`, `read_file` and `search_files`.
  It does not get the member's memory, mail, files on the server, the web, jobs or main conversation. What it
  spends counts in the member's daily limit.
- **Its model.** `model` is kept as given. Until the family's AI accounts exist (see "Which AI"), every sidekick
  runs on the server's one model.
- **Not for a project in the first version:** side chats, photos and files in a message, and a notification when
  an answer ends unseen. A message with a photo or a file answers `422` with one sentence.
- **Showing it.** An app asks for a project's conversation only while it shows it: the server takes a device that
  was given an answer as one that showed it.

**When the device is off** the sidekick still answers. What needs the folder is kept in `waiting`, with `what` in
one sentence: the sidekick's own words for it, or, when it gave none, the member's message, cut to 200 characters.
At most 10 things wait in a project. After the member's stop the server keeps nothing itself; what the sidekick
kept before the stop stays. Once the device's link is open again the server does that work and adds the
answer to the project's conversation, once. When a device goes off during that work, it waits again, for the
device that was off, with the same `since`. It is tried three times at most. After the third, or when the work
fails for another reason, one line in the conversation says so and it waits no longer. While the member is at
their daily limit the work keeps waiting, and is done once they can spend again; that is no try. While the work is
being done it still waits, and stays in `waiting`, until its line is in the conversation. A server that restarts
meanwhile does it again, and that was a try. Taken away by the member while it is being done, nothing is said of it.
Everything open for longer than 7 days is dropped, and the conversation says so. When waiting work was
done, the member's devices get a notification, but not a device that is showing that conversation.

**Hearing of changes.** `GET /conversation/changes`, the one stream a device keeps open, also tells of projects,
with an event of its own: `event: project_changed` with `{"project": "<id>", "number": <the newest number of its
conversation>}`. It comes once for each project when the stream opens, and again whenever its number moves or
something else of the project changes that an app shows: a folder going on or off, something added to or taken
from `waiting`, and the project being changed or deleted, also from another device. The app then asks
`GET /projects/{id}`, and `GET /projects/{id}/conversation` with `after`; a `404` means the project is gone. For a
project that is gone `number` is the last one told. Nothing is kept of a project that was deleted while a device had no
stream open: each time the stream opens the app also asks `GET /projects`, and a project that is not in that list
is gone. `event: changed` is about the main conversation only, as before.

The same stream tells of settings: `event: settings_changed` with `{"file": "mine", "version": 5}`. It comes once
when the stream opens, and again whenever the version of the file moves, by whichever door. The app then asks
`GET /settings/mine`. The devices of the owner and of parents get the same for `"file": "family"`. The file of a
project has no such event: `project_changed` tells of it.

## Settings

Every setting has one home:

| Home | Holds | Who changes it |
|---|---|---|
| The device itself | The folders it lends, how its window is laid out | The member, on that device. The server does not know them |
| `mine` | Look, language, quiet hours, Marcel's name, tone and model | The member. The same on every device |
| `projects/{id}` | Name, goal, the sidekick's name, tone and model | The member the project belongs to |
| `family` | AI accounts, what each level means, limits, who may do what | Parents and the owner |

The port and the folders of the server are in `src/editions/`, not here. An avatar and the folders of a project are
not in a file: `PATCH /assistant` and `PATCH /projects/{id}` are their only doors. A name, goal, tone or model has
one value, whichever door changed it.

The settings of `mine`:

| Key | Kind | Value | Normal |
|---|---|---|---|
| `look` | `choice` | `device`, `light` or `dark` | `device` |
| `language` | `choice` | `device`, `en` or `nl` | `device` |
| `quiet_hours` | `time` | Two times of the day, as `"22:00-07:00"`, or `"off"` | `"22:00-07:00"` |
| `marcel.name` | `text` | As `PATCH /assistant` takes it | `Marcel` |
| `marcel.tone` | `choice` | `plain`, `warm` or `playful` | `plain` |
| `marcel.model` | `choice` | See "Which AI" | `auto` |

- `language` says in which language the server writes for this member: what a setting `says`, a mistake, a
  notification, a note in a conversation. `device` is the language the app asks for with each request; another value
  wins over that, on every device.
- Within `quiet_hours` a notification still comes, without sound; one that asks the member something too. The times
  are in the family's time zone. `"off"`: always with sound.

The settings of `projects/{id}`, one file for each project of the member:

| Key | Kind | Value | Normal |
|---|---|---|---|
| `name` | `text` | As `PATCH /projects/{id}` takes it | None |
| `goal` | `text` | As `PATCH /projects/{id}` takes it | `""` |
| `sidekick.name` | `text` | As `PATCH /projects/{id}` takes it | None |
| `sidekick.tone` | `choice` | `plain`, `warm` or `playful` | `plain` |
| `sidekick.model` | `choice` | See "Which AI" | `auto` |

- A setting without a normal value: `normal` is the `value`, `changed` is false, and `null` for it, or leaving it out
  of typed text, is a mistake: a project and a sidekick need a name.
- `GET /settings` names a file for each project the member has, in the order of `GET /projects`. The file of a project
  that is gone, or is somebody else's: `404`.
- A change through `PATCH /projects/{id}` makes the `version` of the file one higher too, and a change of the file is
  told on the stream as any change of the project.

The settings of `family`, for the owner and parents. For another member the file is not listed and answers `404`.
Its keys come and go with the accounts and the members:

| Key | Kind | Value | Normal |
|---|---|---|---|
| `accounts.<name>.provider` | `choice` | `anthropic`, `openai`, `google`, `groq`, `mistral`, `cohere`, `xai` or `bedrock` | None |
| `accounts.<name>.quick`, `.normal`, `.deep` | `text` | The model behind that level, as `"claude-sonnet-5-6"` | The provider's usual model, or none |
| `accounts.<name>.free` | `yes_no` | Whether the account costs nothing. `says` says it as what is so when it is on: `"home" costs nothing, so what it answers counts in nobody's limit` | `false` |
| `accounts.<name>.has_key` | `yes_no` | Whether the server has the account's key. `fixed`: the key is given with `PUT /keys/…`, see "AI keys" | `true` |
| `people.<id>.account` | `choice` | The name of an account | The first account |
| `people.<id>.levels` | `choices` | Some of `quick`, `normal`, `deep`, at least one | All three |
| `people.<id>.dollars_a_day` | `number` | Above 0, at most 1000000, at most two decimals; `null` is no limit. `says` calls it empty, as a page shows it: `How many dollars Ann may spend in a day; empty is no limit`. Only the comment in the text names `null`, where somebody types it | `null` |
| `people.<id>.own_accounts` | `yes_no` | Whether this member may add AI accounts of their own, see "AI keys". Only for a member who is no parent; `says`: `Ben may add AI accounts of his own, with his own key` | `false` |
| `people.<id>.web` | `yes_no` | Whether Marcel may search the web and read pages for this member. `says` says it as what is so when it is on: `Marcel may search the web and read pages for Ann` | `true` |

- **An account** has a name of 1 to 20 small letters or digits that starts with a letter. Setting
  `accounts.<name>.provider` of a name that is not there makes the account; its three levels come in the same request,
  or are that provider's usual models when the server knows them. `"accounts.<name>": null` takes the whole account
  away, in `changes` and in typed text alike. Leaving an account out of typed text is a mistake that says so: nothing
  that costs or decides something goes away by being left out. Taking away an account that a member uses is a mistake
  that names them, also when they have it as the normal one; so is taking away the last one. An account in typed text
  holds its provider, its three levels and `free`: all five risk `money`.
- **A setting without a normal value** (a provider, and a level of a provider whose usual models the server does not
  know) shows its own value as `normal`, as a project's name does, and cannot be put back with `null`.
- **Its key** is given in the app, see "AI keys", or stands in the server's secrets file as `MARCEL_KEY_<NAME>`, the
  name in capitals. The provider's own variable, such as `ANTHROPIC_API_KEY`, counts for the account `home` and for no
  other; `MARCEL_KEY_HOME` goes before it, and a key given in the app goes before both. No part of a key is ever in an
  answer, and neither is where a key is kept. `has_key` is in `settings` only; in `text` it is a comment inside the
  account: `// has its key: yes`, or `// has its key: no, add it in the app`. Its normal is `true`, so a key that is
  not there stands with the changed settings, where a screen begins. When the key is not there, `says` of `has_key`
  says what to do: `"work" has no key yet. Add it here.`, in Dutch `"work" heeft nog geen sleutel. Voeg hem hier
  toe.` An app lets the row of `has_key` be the place where a key is given, replaced and removed, so "here" is true.
  With its key, `says` is the question as for any setting.
- **A model** is written without its provider. One the price list does not know is a mistake that names it, unless the
  account is `free`: what a free account answers counts in nobody's limit.
- **A member** has their settings from the day they are in the family, under their id; `says` names them by their
  name. A key of an id that is no member is a mistake. `account`, `levels` and `dollars_a_day` risk `money` and `web`
  risks `share`, and so does `own_accounts`, so in typed text every member is there with all of theirs. What a new member has is the normal value.
- `dollars_a_day` is the member's one daily limit: the owner's command changes the same value, and the `version` of
  `family` with it. Roles are not in the file.
- A parent may change every line, their own and the owner's too.
- A change holds from a member's next message. A turn that runs ends on the model it began with, and the conversation
  stays.
- **Before the first save** the file shows one account, `home`, made from the server's own settings, and `changed`
  says the same as always. Reading it writes nothing. The first save keeps all of it, and from then on the file alone
  says which AI is used.
- A value that stays as it was is not looked at again, so a limit the owner's command set outside these rules does
  not stop a save of something else. Nothing that looks like a key is taken as the name of a model.
- `kind` `choices`: the value is a list of some of `choices`, each once, in their order.

| Request | Answer |
|---|---|
| `GET /settings` | `{"files": ["mine", "family", "projects/prj_garden"]}`, those this member may change |
| `GET /settings/{file}` | `{"version", "text", "settings": [setting]}` |
| `PATCH /settings/{file}` | Body `{"version", "changes": {"<key>": value}}`; `null` puts a setting back to normal. Answers as `GET` |
| `PUT /settings/{file}` | Body `{"version", "text"}`: the whole file as the member typed it. Answers as `GET` |

- `text` is JSON with comments: every setting, with its one line of explanation above it. The server writes it from the
  values, so the list, the search and the file can never differ. A key with a dot is nested: `marcel.model` is `model`
  inside `marcel`. A comment the member adds is not kept. In what the member types, a comma after the last one is no mistake.
- A setting is `{"key", "name", "says", "value", "normal", "changed", "kind", "choices", "risks", "fixed", "about"}`. `kind` is `text`,
  `number`, `yes_no`, `choice`, `choices` or `time`. `choices` is a list for a `choice` and for `choices`, else `null`.
  For a `model` the choices are those this member may use; an exact model the member may use is taken as well. A screen
  of settings begins with those that are `changed`. `says` is in the member's language.
- `name` is what the setting is, in a few words: at most 30 characters, no full stop, in the member's language, never
  empty. An app shows `name` on the row of a setting, and `says` when the row is open. In `family` it leaves out the
  member or the account, which `about` names above it. No two settings under one `about` in one file have the same
  `name`. The comment above a setting in `text` stays the sentence of `says`.
- `about` is whose setting it is, in `family`: the name of the member, or the name of the account. An app puts it
  above that member's or that account's settings. It is a name to show and not an id: the id is in the `key`. `null`
  for every setting of `mine` and of a project.
- `fixed` is true for a setting that only shows how things are. Naming it in `changes` or in typed text is a
  mistake, with its line: it cannot be changed here.
- `version` is a whole number that goes up with every save, and with every change of a value of the file by another
  door: `PATCH /assistant`, `PATCH /projects/{id}`, the owner's command. A change of an avatar is none. `PATCH` and
  `PUT` send the `version` they read; when it is not the one the server has: `409`.
- `PATCH` changes the settings it names and leaves the others. `PUT` takes the whole file: a setting the text leaves
  out goes back to normal, except one with `risks`: leaving that out is a mistake that names it.
- A key the file does not have, and a value that is not of its kind, are mistakes. All mistakes of one request come
  together.
- **What may be hidden.** `risks` holds `money`, `share` or `send` when a wrong value can cost money, share something or
  send something. The app always shows such a setting on a page. One without risks may be found by search only.
- A mistake answers `422` with `{"mistakes": [{"line", "key", "says"}]}`, and nothing is changed. `line` counts from
  1 in the text the member typed; it is 0 for a mistake in `changes`, and for a setting the text leaves out. `key` is
  the setting it is about, so an app can show the sentence beside it; `null` when it is about the text itself. `says`
  is in the member's language. `409`: somebody saved in between; read it again.
- A file that is not there, or not this member's: `404`.
- **Two homes that disagree:** for taste (`tone`, `model`) the closest one wins, for a limit the strictest one.
- A protection, such as asking before paying, is not a setting. A key or password is never in a settings file: `family`
  and `mine` only say whether an account has its key. Marcel can propose a change; only the member's own tap saves it.

## Which AI

`model` of Marcel and of a sidekick is one of:

- `"auto"`, the normal value: the server picks a level by the kind of work, once for a conversation and not for each message.
  Marcel and the sidekicks get `normal`, small work in the background gets `quick`.
- `"quick"`, `"normal"` or `"deep"`: always that level;
- an exact model of an account the member may use: `"<account>/<model>"`, such as `"home/claude-opus-5-6"`, or
  `"mine.<account>/<model>"` for an account of their own. The older `"anthropic:claude-opus-5-6"` is still taken, and
  means that model at the account the member's levels go by.

In `family`, parents name one or more AI accounts, each with a provider and the model behind each level, and choose the
account, the allowed levels and the daily limit of each member. In the file's text:

```
"accounts": {
  "home": { "provider": "anthropic", "quick": "claude-haiku-5-5", "normal": "claude-sonnet-5-6", "deep": "claude-opus-5-6", "free": false }
},
"people": {
  "ann": { "account": "home", "levels": ["quick", "normal", "deep"], "dollars_a_day": null, "web": true },
  "ben": { "account": "home", "levels": ["quick", "normal"], "dollars_a_day": 2, "web": true }
}
```

- **Which level for what, with `auto`.** `normal`: the main conversation, a side chat, the talk in a project, drawing an
  avatar, a job and a helper's task: what the member reads or trusts. `quick`: what nobody reads as it is, such as a
  look on the web or a title. A summary of a conversation is written at the level of that conversation.
- **What the member chose** for Marcel holds for the main conversation and its side chats, and what they chose for a
  sidekick for the talk in that project. Work of a project that waited for a device uses exactly what that talk uses.
  A job and a helper's task are never above the level chosen for Marcel: with `quick` chosen they are `quick`, with
  `deep` they stay `normal`. An exact model changes nothing for them.
- A choice the family does not allow is not offered. One made before, and a level the work would get, falls to the
  nearest level below that the member may use, and only when there is none below to the nearest above. An exact model
  is one of an account the member may use; it counts as the level it stands behind in that account, and one behind no
  level is only for a member who may use `deep`. `choices` of a `model` are the four levels; an app asks
  `GET /keys` for the accounts whose models may be named.
- An exact model the price list does not know is a mistake at the save, on its line, unless the member's account is
  `free`: the daily limit could not count it. One saved before, when the list or the account was another, counts as
  `auto` for as long as that holds.
- **When a model cannot answer now**, the next level down of the same account that the member may use answers: `deep`
  falls to `normal`, `normal` to `quick`. Never another account: that is another key and another bill.
- **When the server cannot read the accounts**, because their file on the server is broken, nobody is answered by
  another account in their place. Every request that needs them, a message and `family` among them, answers `503`
  with `{"detail": "Marcel cannot answer now: the family's AI accounts cannot be read on the server."}`, in Dutch
  `"Marcel kan nu niet antwoorden: de AI-accounts van de familie kunnen op de server niet gelezen worden."`. The
  server's log says which file and where. Once the file can be read again, the next request is answered.
- A Claude plan is not an account here: it is one person's own, and comes with the workers.

## AI keys

A key is what an AI company gives to who pays. It reaches the server once, through the app, and never comes back.

| Request | Answer |
|---|---|
| `GET /keys` | `{"accounts": [{"account", "provider", "has_key", "own", "models": {"quick", "normal", "deep"}}]}`: every account this member may use. `account` as a model names it, `"home"` or `"mine.work"` |
| `PUT /keys/family/{account}` | Body `{"key"}`. Gives or replaces the key of a family account. Owner and parents; `404` for others. `204` |
| `DELETE /keys/family/{account}` | Takes the key given in the app away. `204`, also when there was none |
| `PUT /keys/mine/{account}`, `DELETE /keys/mine/{account}` | The same for an account of the member's own |

- **Before a key is kept** the server asks the company whether it works, with a request that costs nothing. A key the
  company refuses: `422` with `{"detail": "That key does not work at <company>. Nothing was changed."}`. A company that
  does not answer: `503` with `{"detail": "<company> could not be reached to check the key. Nothing was changed. Try
  again in a moment."}`. Either way nothing is kept, and a key that was there stays. What is no key by its form (under
  20 or over 500 signs, a space, a line break): `422`, as a wrong one. At most ten tries an hour for one member: `429`.
- **A key counts at once**, without a restart, from the next message. Giving or removing one makes the `version` of
  its settings file one higher and is told on the stream as any change of that file, without the key.
- **A key taken away** leaves the account. When the secrets file holds a key for a family account, that one counts
  again, and `has_key` stays true: only who runs the server can take that one away.
- **Where it is kept:** in one file beside the server's secrets file, readable by the server's own user only, outside
  the data folder. So no backup and no export holds a key, and after a move to another computer each key is given
  again. Who runs the server can read that file, as they can read the secrets file.
- **Never again in sight.** No answer, event, notification, log line, settings file, export or backup holds a key or
  a part of one, not its last signs either. A sentence of the company about a key is never passed on: the server says
  its own. A request that brings a key is answered without repeating what it brought, also when its body is not what
  this page says. A key typed in a conversation or as the name of a model is still refused, as before.
- **An account of one's own.** A parent, the owner, and a member whose `own_accounts` is on, may have accounts in
  `mine`: `accounts.<name>.provider`, `.quick`, `.normal`, `.deep` and `.has_key`, with the rules of a family account,
  and without `free`. `"accounts.<name>": null` takes one away, with its key. Nobody else is shown such an account, its
  name, or that it exists: not in `family`, not in another member's `GET /keys`, not in a sentence. Turning
  `own_accounts` off keeps the member's accounts and their keys, unused, until it is on again or they take them away.
- **Which account the levels go by:** `account` in `mine`, a `choice` of `family` (normal: the account the parents
  chose in `people.<id>.account`) and the member's own accounts. `auto`, `quick`, `normal` and `deep` mean that
  account's models. An account without a key is not offered, and one chosen before counts as `family`.
- **What counts in the daily limit.** What a family account answers counts in the member's `dollars_a_day`, as
  before. What an own account answers is that person's own bill: for a parent and the owner it counts in no limit of
  the family. For a member who is no parent it counts as well: their `dollars_a_day`, their `levels` and `web` hold
  for every account they use, so an own key is no way around what a parent set. The server counts and logs every
  answer either way, and says on whose account it was.
- **When a model cannot answer now**, the next level down of the same account answers, as before: never another
  account, also not from an own one to the family's.
- **`bedrock`** has no single key: its account keeps its key in the secrets file only, and `PUT` for it answers `422`
  with `{"detail": "A Bedrock account is set up on the server, not in the app."}`.
