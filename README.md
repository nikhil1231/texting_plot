# textplot

See how your messaging habits change over time. textplot reads chat exports from most messaging
platforms, merges them into one local SQLite database, links each person's accounts across
platforms, and shows it all in a web UI.

Nothing leaves your computer: the server listens on `127.0.0.1` and all data is in `textplot.db`.
The deployed copy on the home box is LAN-only (see [On the home box](#on-the-home-box)).

## Supported exports

| Platform | What to import |
|---|---|
| **WhatsApp** | Every chat from an iPhone backup (`ChatStorage.sqlite`, backup file `7c7fba66680ef796b916b067077cc246adacf01d`), or "Export chat" `.txt` / `.zip` (Android and iOS, any locale or date order, 12/24h). Also add `ContactsV2.sqlite` (backup file `b8548dc30aa1030df0ce18ef08b882cf7ab5212f`) to link WhatsApp private ids (`lid:`) to phone numbers. Chats already imported from `.txt` are replaced by the database copy, not double-counted. |
| **Messenger** | Facebook "Download your information" (JSON), old and current `your_facebook_activity/` layouts, plus the 2024+ end-to-end-encrypted chat download |
| **Instagram** | "Download your information" (JSON): current `your_instagram_activity/` layout, the 2020–23 layout, and the pre-2020 `messages.json` |
| **Snapchat** | My Data export, `chat_history.json` / `snap_history.json` (2019 and 2022+ formats) |
| **Telegram** | Telegram Desktop export, `result.json` (machine-readable JSON) |
| **Skype** | Export `messages.json` / `.tar`, or an old desktop `main.db` |
| **iMessage** | macOS `~/Library/Messages/chat.db` (copy it first) |
| **BBM** | BlackBerry Messenger CSV chat history |
| **CSV** | Any CSV with `timestamp, sender, conversation` columns (optional `text`, `platform`, `is_me`) |

Point it at a single file, a folder or a `.zip`, and it detects what's inside. Re-importing a newer
export only adds new messages, because messages are de-duplicated. A newer Messenger or Instagram
export is matched to the stored chats by exact millisecond timestamps, because Meta renumbers chat folders
between exports and blanks the names of deactivated accounts. Their old names are kept, and people who
renamed themselves stay one person. A newer Snapchat export takes the place of the text-less
records an old (2019-2021) export left for the same messages, and its friends list names bare usernames.

## Running it

Requirements: Python 3.10+, [uv](https://docs.astral.sh/uv/) and Node 18+ (Node is only needed to build the UI).

```powershell
uv sync
cd web; npm install; npm run build; cd ..
.venv\Scripts\python -m textplot serve
```

Then open http://127.0.0.1:8765 and drop your exports on the **Sources** page.

Command-line import works too:

```powershell
.venv\Scripts\python -m textplot import data\messenger data\whatsapp "data\BBM copy" data\main.db
.venv\Scripts\python -m textplot stats
```

## The UI

- **Overview**: totals, activity stacked by platform, top people, a weekday × hour heatmap and a daily calendar.
- **Timeline**: compare up to 8 people, groups or platforms by day, week, month or year. Includes Gaussian or moving-average smoothing, stacked and share-% views, sent/received split, log scale and a table view.
- **People**: a page per person or group with sent vs received, median reply time, who starts conversations, longest streak, the first message, favourite words and emoji, and breakdowns by platform or member.
- **Rankings**: your top-N people each year, as a bump chart and a leaderboard.
- **Identities**: merge a person's handles across platforms. It offers merge suggestions, split/move for single handles, a "this is me" fix for chats where the owner is ambiguous, and a bulk JSON alias map.
- **Sources**: drag-and-drop or path import, per-platform export instructions, and removal of an import.
- **Personal data** (its own sidebar section, apart from the message charts): browse a Facebook or Instagram
  "Download your information" folder, or a Snapchat "My Data" folder (all parts extracted into one), in place:
  profile, friends, searches, logins, ads, settings, media folders, Snapchat memories.
  Every JSON file gets a page, shown as a searchable table, cards or a settings list. Add a folder by path on that page.

## How people are linked

Each platform account (a "handle") belongs to a person. A new handle is linked to an existing person
automatically only when the full names match exactly (e.g. `Ossian Keith` on Messenger and `ossian_keith`
on Snapchat). Anything fuzzier, such as `Shami` vs `Shami De Zylva`, is listed as a suggestion for you to accept or dismiss.
Charts about a person count the 1:1 chats with any of their handles.

The account owner ("you") comes from the export when it says so (Skype, Telegram, Snapchat). Otherwise
it's the participant common to every chat, or the name you've already been seen under on another
platform. You can always correct it on the Identities page.

## On the home box

The laptop runs it in Docker, deployed by `nikhil1231/infra` (`stacks/textplot`): every push to
`master` is built and redeployed within a couple of minutes. It's LAN-only, with no Cloudflare hostname and no
login: `http://<box>:8765` from the home network.

- State: `~/data/textplot` on the box, mounted at `/data`, which is the container's working directory.
  It holds `textplot.db` and the raw exports in `data/`. Personal-data folders are stored by relative
  paths (`data/facebook-...`), so they resolve both there and in a checkout that has the same layout.
  To import from the Sources page, give a path under `/data`, e.g. `/data/data/whatsapp`.
- Env vars: none. The image runs `python -m textplot --db /data/textplot.db serve --host 0.0.0.0`.
- Health: `GET /health`.

## Development

```powershell
uv run pytest tests                            # parser, store and API tests on synthetic exports
cd web; npm run dev                            # UI with hot reload on :5173 (proxies /api to :8765)
```

Layout: `textplot/importers/` (one parser per format, and detection in `__init__.py`), `textplot/store.py`
(SQLite schema, de-duplication, identities), `textplot/stats.py` (aggregations), `textplot/api.py` (FastAPI),
`web/` (React + ECharts). The original 2019–21 scripts are kept in `legacy/`.
