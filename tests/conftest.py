"""Synthetic exports in every supported format. Everyone talks to 'Alice Smith' so that
cross-platform identity linking can be checked."""
import json
import sqlite3
import zipfile
from pathlib import Path

import pytest

# 2024-03-01 12:00:00 UTC
T0 = 1709294400


def moji(s: str) -> str:
    """Encode like Meta exports do (UTF-8 bytes as latin-1 code points)."""
    return s.encode("utf-8").decode("latin-1")


def write(p: Path, text: str, enc="utf-8"):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding=enc)
    return p


@pytest.fixture
def exports(tmp_path) -> dict:
    root = tmp_path / "exports"
    out = {}

    # WhatsApp Android, US locale, 12h clock with narrow no-break space, multi-line message
    out["wa_android"] = write(root / "WhatsApp Chat with Alice Smith.txt", "\n".join([
        "3/1/24, 9:00 AM - Messages and calls are end-to-end encrypted. No one outside of this chat can read them.",
        "3/1/24, 9:01 AM - Alice Smith: Morning!",
        "3/1/24, 9:02 AM - Sam Owner: hey 😀",
        "3/13/24, 11:15 PM - Alice Smith: line one",
        "line two",
        "3/13/24, 11:16 PM - Sam Owner: <Media omitted>",
        "3/14/24, 12:05 AM - Alice Smith: Missed voice call",
        "3/14/24, 12:30 PM - Sam Owner: https://example.com",
        "3/14/24, 12:31 PM - Alice Smith: This message was deleted",
    ]) + "\n")

    # WhatsApp iOS, D/M/Y with seconds, LRM marks, inside a zip as _chat.txt
    ios = "\n".join([
        "[01/03/2024, 10:00:00] Group Fun: ‎Messages and calls are end-to-end encrypted.",
        "[01/03/2024, 10:00:05] Alice Smith: hi all",
        "[01/03/2024, 10:00:09] Bob Jones: yo",
        "[25/03/2024, 18:30:00] Sam Owner: ‎image omitted",
        "[25/03/2024, 18:31:00] Bob Jones: nice",
    ]) + "\n"
    zp = root / "WhatsApp Chat - Group Fun.zip"
    with zipfile.ZipFile(zp, "w") as z:
        z.writestr("_chat.txt", ios)
        z.writestr("IMG-0001.jpg", b"\xff\xd8 not really a jpeg")
    out["wa_ios_zip"] = zp

    # Facebook Messenger classic (your_facebook_activity layout), two files for one thread, mojibake
    fb = root / "facebook" / "your_facebook_activity" / "messages" / "inbox" / "alicesmith_10101"
    write(fb / "message_1.json", json.dumps({
        "participants": [{"name": "Alice Smith"}, {"name": "Sam Owner"}],
        "messages": [
            {"sender_name": "Alice Smith", "timestamp_ms": (T0 + 600) * 1000, "content": moji("Café ☕"), "is_geoblocked_for_viewer": False},
            {"sender_name": "Sam Owner", "timestamp_ms": (T0 + 500) * 1000, "photos": [{"uri": "x.jpg"}]},
        ],
        "title": "Alice Smith", "is_still_participant": True, "thread_path": "inbox/alicesmith_10101",
    }))
    write(fb / "message_2.json", json.dumps({
        "participants": [{"name": "Alice Smith"}, {"name": "Sam Owner"}],
        "messages": [{"sender_name": "Sam Owner", "timestamp_ms": (T0 + 400) * 1000, "content": "first!"}],
        "title": "Alice Smith", "thread_path": "inbox/alicesmith_10101",
    }))
    write(root / "facebook" / "your_facebook_activity" / "messages" / "inbox" / "bobjones_20202" / "message_1.json", json.dumps({
        "participants": [{"name": "Bob Jones"}, {"name": "Sam Owner"}],
        "messages": [
            {"sender_name": "Bob Jones", "timestamp_ms": (T0 + 100) * 1000, "content": "Bob here"},
            {"sender_name": "Sam Owner", "timestamp_ms": (T0 + 160) * 1000, "content": "Sam here", "reactions": []},
            {"sender_name": "Sam Owner", "timestamp_ms": (T0 + 170) * 1000, "content": "Sam called you.", "call_duration": 30, "type": "Call"},
        ],
        "title": "Bob Jones", "thread_path": "inbox/bobjones_20202",
    }))
    out["messenger"] = root / "facebook"

    # Messenger end-to-end encrypted export (2024+)
    out["e2ee"] = write(root / "e2ee" / "Alice Smith_1.json", json.dumps({
        "participants": ["Alice Smith", "Sam Owner"], "threadName": "Alice Smith",
        "messages": [
            {"isUnsent": False, "media": [], "reactions": [], "senderName": "Alice Smith", "text": "secret hi", "timestamp": (T0 + 7200) * 1000, "type": "text"},
            {"isUnsent": False, "media": [{"uri": "a.jpg"}], "reactions": [], "senderName": "Sam Owner", "text": "", "timestamp": (T0 + 7260) * 1000, "type": "media"},
        ],
    }))

    # Instagram (your_instagram_activity layout)
    ig = root / "instagram-sam" / "your_instagram_activity" / "messages" / "inbox" / "alice_s_303"
    write(ig / "message_1.json", json.dumps({
        "participants": [{"name": "Alice Smith"}, {"name": "Sam O"}],
        "messages": [
            {"sender_name": "Alice Smith", "timestamp_ms": (T0 + 86400) * 1000, "content": moji("ok 👍")},
            {"sender_name": "Sam O", "timestamp_ms": (T0 + 86460) * 1000, "share": {"link": "https://instagram.com/p/x"}},
            {"sender_name": "Sam O", "timestamp_ms": (T0 + 86470) * 1000, "content": "lol"},
        ],
        "title": "Alice Smith", "thread_path": "inbox/alice_s_303",
    }))
    write(root / "instagram-sam" / "your_instagram_activity" / "messages" / "inbox" / "carl_404" / "message_1.json", json.dumps({
        "participants": [{"name": "Carl"}, {"name": "Sam O"}],
        "messages": [{"sender_name": "Carl", "timestamp_ms": (T0 + 3) * 1000, "content": "hey"},
                     {"sender_name": "Sam O", "timestamp_ms": (T0 + 4) * 1000, "content": "hey carl"}],
        "title": "Carl", "thread_path": "inbox/carl_404",
    }))
    out["instagram"] = root / "instagram-sam"

    # Snapchat 2022+ format
    sc = root / "snapchat" / "json"
    write(sc / "chat_history.json", json.dumps({
        "alice_smith": [
            {"From": "alice_smith", "Media Type": "TEXT", "Created": "2024-03-02 10:00:00 UTC", "Content": "snap hi", "Conversation Title": None, "IsSender": False, "Created(microseconds)": (T0 + 79200) * 1_000_000},
            {"From": "sam.owner", "Media Type": "MEDIA", "Created": "2024-03-02 10:01:00 UTC", "Content": "", "Conversation Title": None, "IsSender": True, "Created(microseconds)": (T0 + 79260) * 1_000_000},
        ],
    }))
    write(sc / "snap_history.json", json.dumps({
        "alice_smith": [{"From": "alice_smith", "Media Type": "IMAGE", "Created": "2024-03-02 11:00:00 UTC", "Conversation Title": None, "IsSender": False}],
    }))
    out["snapchat"] = root / "snapchat"

    # Telegram Desktop result.json
    out["telegram"] = write(root / "telegram" / "result.json", json.dumps({
        "personal_information": {"user_id": 111, "first_name": "Sam", "last_name": "Owner"},
        "chats": {"list": [
            {"name": "Alice Smith", "type": "personal_chat", "id": 222, "messages": [
                {"id": 1, "type": "message", "date": "2024-03-03T09:00:00", "date_unixtime": str(T0 + 2 * 86400), "from": "Alice Smith", "from_id": "user222", "text": "tg hello"},
                {"id": 2, "type": "message", "date": "2024-03-03T09:01:00", "date_unixtime": str(T0 + 2 * 86400 + 60), "from": "Sam Owner", "from_id": "user111", "text": [{"type": "bold", "text": "bold"}, " reply"]},
                {"id": 3, "type": "service", "date": "2024-03-03T09:02:00", "date_unixtime": str(T0 + 2 * 86400 + 120), "actor": "Sam Owner", "action": "phone_call"},
                {"id": 4, "type": "message", "date": "2024-03-03T09:03:00", "date_unixtime": str(T0 + 2 * 86400 + 180), "from": "Alice Smith", "from_id": "user222", "text": "", "media_type": "sticker", "file": "s.webp"},
            ]},
            {"type": "saved_messages", "id": 111, "messages": [{"id": 9, "type": "message", "date_unixtime": str(T0), "from": "Sam Owner", "from_id": "user111", "text": "note"}]},
        ]},
    }))

    # Skype export (messages.json)
    out["skype"] = write(root / "skype" / "messages.json", json.dumps({
        "userId": "8:live:sam.owner", "exportDate": "2024-04-01T00:00:00Z",
        "conversations": [{
            "id": "8:live:alice.smith", "displayName": "Alice Smith", "threadProperties": None,
            "MessageList": [
                {"id": "1", "displayName": "Alice Smith", "originalarrivaltime": "2024-03-04T10:00:00.123Z", "messagetype": "RichText", "conversationid": "8:live:alice.smith", "from": "8:live:alice.smith", "content": "<b>skype</b> hi &amp; bye"},
                {"id": "2", "displayName": "Sam Owner", "originalarrivaltime": "2024-03-04T10:01:00.000Z", "messagetype": "Event/Call", "conversationid": "8:live:alice.smith", "from": "8:live:sam.owner", "content": "<partlist/>"},
                {"id": "3", "displayName": None, "originalarrivaltime": "2024-03-04T10:02:00.000Z", "messagetype": "ThreadActivity/AddMember", "conversationid": "8:live:alice.smith", "from": "8:live:sam.owner", "content": ""},
            ]}],
    }))

    # iMessage chat.db
    db = root / "imessage" / "chat.db"
    db.parent.mkdir(parents=True)
    con = sqlite3.connect(db)
    con.executescript("""
        CREATE TABLE handle (ROWID INTEGER PRIMARY KEY, id TEXT);
        CREATE TABLE chat (ROWID INTEGER PRIMARY KEY, chat_identifier TEXT, display_name TEXT);
        CREATE TABLE message (ROWID INTEGER PRIMARY KEY, date INTEGER, text TEXT, is_from_me INTEGER,
                              handle_id INTEGER, cache_has_attachments INTEGER, item_type INTEGER);
        CREATE TABLE chat_message_join (chat_id INTEGER, message_id INTEGER);
        CREATE TABLE chat_handle_join (chat_id INTEGER, handle_id INTEGER);
        INSERT INTO handle VALUES (1, '+15551234567');
        INSERT INTO chat VALUES (1, '+15551234567', '');
        INSERT INTO chat_handle_join VALUES (1, 1);
    """)
    apple = 978307200
    for i, (dt, text, me, att) in enumerate([(T0 + 3 * 86400, "imsg hi", 0, 0), (T0 + 3 * 86400 + 30, "imsg back", 1, 0),
                                             (T0 + 3 * 86400 + 60, None, 1, 1)], start=1):
        con.execute("INSERT INTO message VALUES (?,?,?,?,?,?,0)", (i, (dt - apple) * 10**9, text, me, 1, att))
        con.execute("INSERT INTO chat_message_join VALUES (1, ?)", (i,))
    con.commit()
    con.close()
    out["imessage"] = db

    # BBM CSV with a multi-line message, plus a contact file named by PIN
    write(root / "bbm" / "alicesmith.csv", "\n".join([
        "BlackBerry Messenger,6.1.0.71",
        f'20130224{(T0 - 10**8) * 1000},"AAAA1111","BBBB2222",hello from bbm',
        "",
        "second line",
        f'20130224{(T0 - 10**8 + 60) * 1000},"BBBB2222","AAAA1111",reply',
    ]) + "\n")
    write(root / "bbm" / "C0FFEE01.csv", "\n".join([
        "BlackBerry Messenger,6.1.0.71",
        f'20130225{(T0 - 10**8 + 999) * 1000},"BBBB2222","C0FFEE01",hey stranger',
    ]) + "\n")
    out["bbm"] = root / "bbm"

    # Generic CSV
    out["csv"] = write(root / "csv" / "sms.csv", "timestamp,sender,conversation,text,is_me\n"
                       f"{T0 + 5 * 86400},Alice Smith,Alice Smith,csv hi,0\n"
                       "2024-03-06T12:00:00Z,Sam Owner,Alice Smith,csv reply,1\n")
    out["root"] = root
    return out


APPLE_EPOCH = 978307200


@pytest.fixture
def wa_ios_db(tmp_path) -> dict:
    """A small WhatsApp iPhone ChatStorage.sqlite (hashed, extensionless name as in an iPhone
    backup) plus a .txt export of the Alice chat that overlaps part of it."""
    d = tmp_path / "backup" / "7c"
    d.mkdir(parents=True)
    db = d / "7c7fba66680ef796b916b067077cc246adacf01d"
    con = sqlite3.connect(db)
    con.executescript("""
        CREATE TABLE ZWACHATSESSION (Z_PK INTEGER PRIMARY KEY, ZCONTACTJID TEXT, ZPARTNERNAME TEXT, ZSESSIONTYPE INTEGER);
        CREATE TABLE ZWAGROUPMEMBER (Z_PK INTEGER PRIMARY KEY, ZMEMBERJID TEXT, ZCONTACTNAME TEXT, ZFIRSTNAME TEXT);
        CREATE TABLE ZWAPROFILEPUSHNAME (Z_PK INTEGER PRIMARY KEY, ZJID TEXT, ZPUSHNAME TEXT);
        CREATE TABLE ZWAMESSAGE (Z_PK INTEGER PRIMARY KEY, ZCHATSESSION INTEGER, ZISFROMME INTEGER,
            ZGROUPMEMBER INTEGER, ZMESSAGETYPE INTEGER, ZTEXT TEXT, ZMESSAGEDATE REAL, ZPUSHNAME TEXT);
    """)
    con.executemany("INSERT INTO ZWACHATSESSION VALUES (?,?,?,?)", [
        (1, "61400000001@s.whatsapp.net", "Alice Smith", 0),
        (2, "120363000000@g.us", "Group Fun", 1),
        (3, "status@broadcast", None, 3),
    ])
    con.executemany("INSERT INTO ZWAGROUPMEMBER VALUES (?,?,?,?)", [
        (1, "99999@lid", "Alice Smith", "Alice"),          # same person as the phone number above
        (2, "61400000002@s.whatsapp.net", "", "Bob"),
        (3, "61400000003@s.whatsapp.net", "", "+EAA="),        # encoded blob, not a name
        (4, "61400000004@s.whatsapp.net", "", "+GLeLv9gG"),
        (5, "55555@lid", "", "+EAA="),                         # Dave again, by private id
    ])
    con.execute("INSERT INTO ZWAPROFILEPUSHNAME VALUES (1, '61400000002@s.whatsapp.net', 'Bobby')")
    t = T0 - APPLE_EPOCH
    msgs = []
    # Alice 1:1: ten text messages one minute apart, plus a photo
    for i in range(10):
        msgs.append((1, i % 2, None, 0, f"alice msg {i}", t + 60 * i))
    msgs.append((1, 0, None, 1, None, t + 60 * 10))
    # group: alice via @lid, bob, me, and a system notice
    msgs += [(2, 0, 1, 0, "hi group", t + 3600), (2, 0, 2, 0, "yo", t + 3660),
             (2, 1, None, 0, "hello both", t + 3720), (2, 0, None, 6, None, t + 3000),
             (2, 0, 3, 0, "carol here", t + 3780), (2, 0, 4, 0, "dave here", t + 3840),
             (2, 0, 5, 0, "dave via lid", t + 3900)]
    # status update: skipped
    msgs.append((3, 1, None, 0, "my status", t))
    con.executemany("INSERT INTO ZWAMESSAGE(ZCHATSESSION, ZISFROMME, ZGROUPMEMBER, ZMESSAGETYPE, ZTEXT, "
                    "ZMESSAGEDATE) VALUES (?,?,?,?,?,?)", msgs)
    con.execute("UPDATE ZWAMESSAGE SET ZPUSHNAME = 'Carol' WHERE ZTEXT = 'carol here'")
    con.commit()
    con.close()

    # The same Alice chat as a .txt export (minute precision), plus one older message
    # that only the export has.
    from datetime import datetime, timezone
    def stamp(ts):
        return datetime.fromtimestamp(ts, timezone.utc).strftime("%d/%m/%Y, %H:%M")
    lines = [f"{stamp(T0 - 86400)} - Alice Smith: from before the phone",
             f"{stamp(T0 - 86400 + 60)} - Sam Owner: yes, old"]
    for i in range(10):
        who = "Sam Owner" if i % 2 else "Alice Smith"
        lines.append(f"{stamp(T0 + 60 * i)} - {who}: alice msg {i}")
    lines.append(f"{stamp(T0 + 600)} - Alice Smith: <Media omitted>")
    txt = write(tmp_path / "txt" / "WhatsApp Chat with Alice Smith.txt", "\n".join(lines) + "\n")
    # WhatsApp's address book (ContactsV2.sqlite): Dave's phone number <-> private id
    book = tmp_path / "backup" / "b8" / "b8548dc30aa1030df0ce18ef08b882cf7ab5212f"
    book.parent.mkdir(parents=True)
    con = sqlite3.connect(book)
    con.execute("CREATE TABLE ZWAADDRESSBOOKCONTACT (Z_PK INTEGER PRIMARY KEY, ZWHATSAPPID TEXT, ZLID TEXT, "
                "ZFULLNAME TEXT, ZGIVENNAME TEXT, ZLASTNAME TEXT)")
    con.executemany("INSERT INTO ZWAADDRESSBOOKCONTACT(ZWHATSAPPID, ZLID, ZFULLNAME, ZGIVENNAME, ZLASTNAME) "
                    "VALUES (?,?,?,?,?)", [
                        ("61400000004@s.whatsapp.net", "55555@lid", "Dave Davies", "Dave", "Davies"),
                        ("61400000009@s.whatsapp.net", None, "Nobody Here", None, None),
                    ])
    con.commit()
    con.close()
    return {"db": db, "dir": tmp_path / "backup", "txt": txt, "book": book}
