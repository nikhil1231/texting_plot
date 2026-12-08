from collections import Counter
from datetime import datetime

from textplot.importers import Context, load_path
from textplot.util import LocalTime, fix_mojibake, normalize_name

from .conftest import T0

UTC = Context(lt=LocalTime("UTC"))


def one(path, **kw):
    sources, detected = load_path(path, UTC, **kw)
    assert len(sources) == 1, (sources, detected)
    return sources[0]


def kinds(src):
    return Counter(m.kind for m in src.messages)


def test_util():
    assert normalize_name("Óssian  Keith") == "ossiankeith"
    assert normalize_name("ossian_keith") == "ossiankeith"
    assert fix_mojibake("CafÃ©") == "Café"
    assert fix_mojibake("plain") == "plain"
    assert fix_mojibake("Café") == "Café"  # already-correct text is left alone


def test_whatsapp_android_us(exports):
    s = one(exports["wa_android"])
    assert s.platform == "whatsapp"
    assert s.owner == "Sam Owner"
    conv = s.conversations["Alice Smith"]
    assert conv.is_group is False and conv.participants == {"Alice Smith", "Sam Owner"}
    k = kinds(s)
    assert k == {"system": 1, "text": 3, "media": 1, "call": 1, "link": 1, "deleted": 1}
    multi = [m for m in s.messages if m.text and m.text.startswith("line one")][0]
    assert multi.text == "line one\nline two"
    # month-first detected from 3/13/24; 11:15 PM -> 23:15
    assert datetime.utcfromtimestamp(multi.ts) == datetime(2024, 3, 13, 23, 15)
    midnight = [m for m in s.messages if m.kind == "call"][0]
    assert datetime.utcfromtimestamp(midnight.ts) == datetime(2024, 3, 14, 0, 5)


def test_whatsapp_ios_zip(exports):
    s = one(exports["wa_ios_zip"])
    conv = s.conversations["Group Fun"]
    assert conv.is_group is True
    assert {"Alice Smith", "Bob Jones", "Sam Owner"} <= conv.participants
    late = [m for m in s.messages if m.text == "nice"][0]
    assert datetime.utcfromtimestamp(late.ts) == datetime(2024, 3, 25, 18, 31)  # day-first
    assert kinds(s)["media"] == 1 and kinds(s)["system"] == 1


def test_messenger_classic(exports):
    s = one(exports["messenger"])
    assert s.platform == "messenger" and s.owner == "Sam Owner"
    assert set(s.conversations) == {"alicesmith_10101", "bobjones_20202"}
    alice = [m for m in s.messages if m.conversation == "alicesmith_10101"]
    assert len(alice) == 3  # message_1 + message_2 combined
    assert any(m.text == "Café ☕" for m in alice)  # mojibake repaired
    assert kinds(s)["media"] == 1 and kinds(s)["call"] == 1


def test_messenger_e2ee(exports):
    s = one(exports["e2ee"])
    assert s.platform == "messenger"
    assert [m.kind for m in sorted(s.messages, key=lambda m: m.ts)] == ["text", "media"]
    assert s.conversations[next(iter(s.conversations))].title == "Alice Smith"


def test_instagram(exports):
    s = one(exports["instagram"])
    assert s.platform == "instagram"   # detected from the path
    assert s.owner == "Sam O"
    assert any(m.text == "ok 👍" for m in s.messages)
    assert kinds(s)["link"] == 1


def test_instagram_hint_overrides(exports):
    # a Meta thread folder with no 'instagram' in its path can be forced
    s = one(exports["messenger"], platform_hint="instagram")
    assert s.platform == "instagram"


def test_snapchat_new_format(exports):
    s = one(exports["snapchat"])
    assert s.platform == "snapchat" and s.owner == "sam.owner"
    assert kinds(s) == {"text": 1, "media": 1, "snap": 1}
    assert min(m.ts for m in s.messages) == T0 + 79200


def test_telegram(exports):
    s = one(exports["telegram"])
    assert s.owner == "user111"
    assert set(s.conversations) == {"222"}  # saved messages skipped
    texts = [m.text for m in s.messages if m.kind == "text"]
    assert texts == ["tg hello", "bold reply"]
    assert kinds(s)["sticker"] == 1 and kinds(s)["system"] == 1
    assert s.display_names["user222"] == "Alice Smith"


def test_skype_json(exports):
    s = one(exports["skype"])
    assert s.owner == "live:sam.owner"
    assert kinds(s) == {"text": 1, "call": 1, "system": 1}
    assert [m.text for m in s.messages if m.kind == "text"] == ["skype hi & bye"]


def test_imessage(exports):
    s = one(exports["imessage"])
    assert s.platform == "imessage" and s.owner == "(me)"
    assert kinds(s) == {"text": 2, "media": 1}
    assert abs(min(m.ts for m in s.messages) - (T0 + 3 * 86400)) < 1


def test_bbm(exports):
    s = one(exports["bbm"])
    assert s.owner == "BBBB2222"
    hello = [m for m in s.messages if m.text and m.text.startswith("hello")][0]
    assert hello.text == "hello from bbm\nsecond line"
    assert s.display_names["AAAA1111"] == "alicesmith"


def test_csv(exports):
    s = one(exports["csv"])
    assert s.platform == "csv" and s.owner == "Sam Owner"
    assert len(s.messages) == 2


def test_everything_at_once(exports):
    sources, detected = load_path(exports["root"], UTC)
    plats = Counter(s.platform for s in sources)
    assert plats == {"whatsapp": 1, "messenger": 2, "instagram": 1, "snapchat": 1, "telegram": 1,
                     "skype": 1, "imessage": 1, "bbm": 1, "csv": 1}
    assert detected["whatsapp"] == 2


def test_whatsapp_ios_db(wa_ios_db):
    s = one(wa_ios_db["db"].parent)  # found by sniffing the extensionless file
    assert s.platform == "whatsapp" and s.precise and s.owner == "(me)"
    assert set(s.conversations) == {"jid:61400000001@s.whatsapp.net", "jid:120363000000@g.us"}
    assert s.conversations["jid:120363000000@g.us"].is_group is True
    assert kinds(s) == {"text": 16, "media": 1, "system": 1}
    group = [m for m in s.messages if m.conversation == "jid:120363000000@g.us" and m.kind == "text"]
    # the @lid member folded onto Alice's phone number; Bob named by his push name
    assert [m.sender for m in group] == ["+61400000001", "+61400000002", "(me)", "+61400000003", "+61400000004",
                                         "lid:55555"]
    assert s.display_names["+61400000001"] == "Alice Smith"
    assert s.display_names["+61400000002"] == "Bob"
    # encoded ZFIRSTNAME blobs are not names: fall back to the message push name, else the number
    assert s.display_names["+61400000003"] == "Carol"
    assert "+61400000004" not in s.display_names
    first = min(s.messages, key=lambda m: m.ts)
    assert first.ts == T0


def test_whatsapp_ios_contacts(wa_ios_db):
    s = one(wa_ios_db["book"])
    assert s.links == [("+61400000004", "lid:55555")] and not s.messages
    assert s.display_names["lid:55555"] == "Dave Davies"
    sources, detected = load_path(wa_ios_db["dir"], UTC)
    assert detected == {"whatsapp-ios-db": 1, "whatsapp-ios-contacts": 1}
