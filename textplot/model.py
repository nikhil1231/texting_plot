"""Platform-neutral representation that every importer produces."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

# Message kinds. "system" messages are stored but excluded from every stat.
KINDS = ("text", "media", "call", "sticker", "link", "snap", "deleted", "system")

PLATFORMS = {
    "whatsapp": "WhatsApp",
    "messenger": "Messenger",
    "instagram": "Instagram",
    "snapchat": "Snapchat",
    "skype": "Skype",
    "telegram": "Telegram",
    "imessage": "iMessage",
    "bbm": "BBM",
    "csv": "CSV",
}


@dataclass
class RawMessage:
    conversation: str          # conversation key, unique within the platform
    sender: Optional[str]      # handle; None for system lines
    ts: float                  # unix seconds, UTC
    text: Optional[str] = None
    kind: str = "text"


@dataclass
class RawConversation:
    key: str
    title: str
    participants: set = field(default_factory=set)   # handles
    is_group: Optional[bool] = None                   # None = infer from participants


@dataclass
class ParsedSource:
    platform: str
    label: str
    conversations: dict = field(default_factory=dict)   # key -> RawConversation
    messages: list = field(default_factory=list)
    owner: Optional[str] = None                          # handle of the account owner, if known
    display_names: dict = field(default_factory=dict)   # handle -> human name
    warnings: list = field(default_factory=list)
    precise: bool = False      # second-accurate timestamps (a database, not a minute-level text export)
    links: list = field(default_factory=list)  # (handle, handle) pairs known to be the same person

    def conv(self, key: str, title: Optional[str] = None) -> RawConversation:
        c = self.conversations.get(key)
        if c is None:
            c = self.conversations[key] = RawConversation(key=key, title=title or key)
        elif title and c.title == c.key:
            c.title = title
        return c

    def add(self, conv_key: str, sender: Optional[str], ts: float, text: Optional[str] = None,
            kind: str = "text") -> None:
        self.messages.append(RawMessage(conv_key, sender, ts, text, kind))
        if sender is not None:
            self.conv(conv_key).participants.add(sender)

    def infer_owner(self) -> Optional[str]:
        """Owner = the handle present in the most conversations (and in most of them)."""
        if self.owner:
            return self.owner
        convs = [c for c in self.conversations.values() if c.participants]
        if not convs:
            return None
        counts: dict = {}
        for c in convs:
            for p in c.participants:
                counts[p] = counts.get(p, 0) + 1
        best, n = max(counts.items(), key=lambda kv: kv[1])
        if len(convs) == 1:
            # Single chat: the owner is whoever is not named in the title.
            c = convs[0]
            others = [p for p in c.participants
                      if _norm(self.display_names.get(p, p)) != _norm(c.title)]
            if len(c.participants) == 2 and len(others) == 1:
                return others[0]
            return None
        ties = [p for p, k in counts.items() if k == n]
        if len(ties) > 1:
            # Someone a 1:1 chat is named after is that chat's other person, not the owner.
            titled = {_norm(c.title) for c in convs if c.is_group is False or len(c.participants) == 2}
            ties = [p for p in ties if _norm(self.display_names.get(p, p)) not in titled]
            best = ties[0] if ties else best
        if n >= 2 and n > len(convs) * 0.5 and len(ties) == 1:
            return best
        return None


def _norm(s: str) -> str:
    from .util import normalize_name
    return normalize_name(s)
