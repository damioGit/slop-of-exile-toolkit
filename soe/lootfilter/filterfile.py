"""Path of Exile 2 item filter files: read, match an item, change a block, write.

A filter is a list of blocks; each starts with Show / Hide (Minimal in newer filters) and holds conditions
(`Class == "Rings"`, `ItemLevel >= 75`, `BaseType "Gold Ring" "Ruby Ring"`) and actions (`SetFontSize 40`,
`SetTextColor 255 0 0 255`, `PlayAlertSound 6 300`, `MinimapIcon 1 Red Star`, `PlayEffect Red`, `Continue`).
The game uses the first block that matches; a block with `Continue` applies its actions and keeps looking.

Blocks keep their original text, so writing an unchanged filter gives back the same file. A changed block is
written again from its parts.
"""
from __future__ import annotations

import re
import shlex
from dataclasses import dataclass, field

STARTS = ("Show", "Hide", "Minimal")
ACTIONS = {"SetFontSize", "SetTextColor", "SetBorderColor", "SetBackgroundColor", "PlayAlertSound",
           "PlayAlertSoundPositional", "CustomAlertSound", "CustomAlertSoundOptional", "DisableDropSound",
           "EnableDropSound", "DisableDropSoundIfAlertSound", "EnableDropSoundIfAlertSound", "MinimapIcon",
           "PlayEffect", "Continue"}
RARITY = ["Normal", "Magic", "Rare", "Unique"]
_OP = re.compile(r"^(==|!=|<=|>=|=|<|>|!)$")


@dataclass
class Block:
    kind: str                      # Show / Hide / Minimal
    conditions: list = field(default_factory=list)   # [(key, op, [values])]
    actions: list = field(default_factory=list)      # [(key, [args])]
    raw: list = field(default_factory=list)          # original lines (block start .. last line)
    line: int = 0                  # 1-based line of the block start
    section: str = ""              # the last "#####" heading above it
    comment: str = ""              # comment after Show/Hide on the same line
    dirty: bool = False

    @property
    def cont(self) -> bool:
        return any(k == "Continue" for k, _ in self.actions)

    def action(self, key: str):
        return next((a for k, a in self.actions if k == key), None)

    def set_action(self, key: str, args: list | None) -> None:
        self.actions = [(k, a) for k, a in self.actions if k != key]
        if args is not None:
            cont = [(k, a) for k, a in self.actions if k == "Continue"]
            self.actions = [(k, a) for k, a in self.actions if k != "Continue"] + [(key, list(args))] + cont
        self.dirty = True

    def text(self) -> list[str]:
        if not self.dirty:
            return self.raw
        head = self.kind + (f" # {self.comment}" if self.comment else "")
        out = [head]
        for k, op, vals in self.conditions:
            out.append("  " + " ".join([k] + ([op] if op else []) + [_q(v) for v in vals]))
        for k, args in self.actions:
            out.append("  " + " ".join([k] + [str(a) for a in args]))
        return out


def _q(v: str) -> str:
    return f'"{v}"' if (" " in v or not re.fullmatch(r"[\w'.-]+", v)) else v


def _uncomment(line: str) -> str:
    """The line without a trailing # comment (a # inside quotes stays)."""
    inq = False
    for i, ch in enumerate(line):
        if ch == '"':
            inq = not inq
        elif ch == "#" and not inq:
            return line[:i]
    return line


def _split(line: str) -> list[str]:
    code = _uncomment(line)
    try:
        return shlex.split(code, posix=True)
    except ValueError:
        return code.split()


class FilterFile:
    def __init__(self, text: str, name: str = ""):
        self.name = name
        self.parts: list = []      # str (a line outside blocks) or Block
        self.blocks: list[Block] = []
        self.source = text.replace("\r\n", "\n").replace("\r", "\n")
        self._parse(self.source)

    def _parse(self, text: str) -> None:
        cur: Block | None = None
        section = ""
        pending_blank: list[str] = []
        for i, ln in enumerate(text.split("\n"), 1):
            s = ln.strip()
            word = s.split(None, 1)[0] if s else ""
            if word in STARTS:
                if cur:
                    self._close(cur)
                cur = Block(kind=word, raw=[ln], line=i, section=section,
                            comment=s.split("#", 1)[1].strip() if "#" in s else "")
                continue
            if cur and s.startswith("#") and ln[:1] in (" ", "	"):
                cur.raw.append(ln)  # an indented comment inside the block
                continue
            if cur and s and not s.startswith("#"):
                cur.raw.append(ln)
                toks = _split(s)
                if not toks:
                    continue
                key = toks[0]
                if key in ACTIONS:
                    cur.actions.append((key, toks[1:]))
                else:
                    op = toks[1] if len(toks) > 1 and _OP.match(toks[1]) else ""
                    vals = toks[2:] if op else toks[1:]
                    cur.conditions.append((key, op, vals))
                continue
            if cur:  # a blank line or comment ends the block
                self._close(cur)
                cur = None
            if s.startswith("#"):
                head = s.strip("# ").strip()
                if head and re.match(r"^#{3,}", s) and not set(head) <= {"#", "-", "="}:
                    section = head
            self.parts.append(ln)
        if cur:
            self._close(cur)

    def _close(self, b: Block) -> None:
        self.parts.append(b)
        self.blocks.append(b)

    def text(self) -> str:
        out = []
        for p in self.parts:
            out += p.text() if isinstance(p, Block) else [p]
        return "\n".join(out)

    # ---- matching ----------------------------------------------------------------------------------------
    def match(self, item: dict, area_level: int | None = None) -> dict:
        """The block the game would use for this item (from soe.items.parse), with the style after Continue
        blocks. Conditions this tool cannot check (unknown keys) count as met and are listed."""
        style: dict = {}
        used: list[int] = []
        unknown: set = set()
        for idx, b in enumerate(self.blocks):
            ok, unk = _matches(b, item, area_level)
            if not ok:
                continue
            unknown |= unk
            for k, args in b.actions:
                if k != "Continue":
                    style[k] = args
            used.append(idx)
            if not b.cont:
                return {"block": idx, "kind": b.kind, "line": b.line, "section": b.section, "style": style,
                        "via": used, "unchecked": sorted(unknown)}
        return {"block": None, "kind": "Show", "line": None, "section": None, "style": style, "via": used,
                "unchecked": sorted(unknown)}


def _num(v) -> float | None:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _cmp(have, op: str, want) -> bool:
    if have is None:
        return False
    op = op or "=="
    if op in ("=", "=="):
        return have == want
    if op in ("!=", "!"):
        return have != want
    return {"<": have < want, "<=": have <= want, ">": have > want, ">=": have >= want}[op]


def _matches(b: Block, item: dict, area_level: int | None) -> tuple[bool, set]:
    unknown = set()
    for key, op, vals in b.conditions:
        if not vals:
            continue
        if key in ("Class", "BaseType"):
            have = (item.get("class") if key == "Class" else item.get("base_type") or item.get("base")) or ""
            exact = op == "=="
            hit = any((have.lower() == v.lower()) if exact else (v.lower() in have.lower()) for v in vals)
            if op in ("!=", "!"):
                hit = not hit
            if not hit:
                return False, set()
        elif key == "Rarity":
            r = item.get("rarity")
            if r not in RARITY:
                return False, set()
            ri = RARITY.index(r)
            if not op or op in ("=", "=="):
                if r not in vals:
                    return False, set()
            elif not _cmp(ri, op, RARITY.index(vals[0]) if vals[0] in RARITY else -1):
                return False, set()
        elif key in ("ItemLevel", "Quality", "Sockets", "StackSize", "GemLevel", "WaystoneTier", "AreaLevel"):
            have = {"ItemLevel": item.get("ilvl"), "Quality": item.get("quality"), "Sockets": item.get("sockets"),
                    "StackSize": item.get("stack"), "GemLevel": item.get("level"),
                    "WaystoneTier": item.get("tier"), "AreaLevel": area_level}[key]
            if key == "AreaLevel" and area_level is None:
                unknown.add(key)
                continue
            if not _cmp(have, op, _num(vals[0])):
                return False, set()
        elif key in ("Corrupted", "Mirrored", "Identified"):
            want = vals[0].lower() == "true"
            have = bool(item.get(key.lower())) if key != "Identified" else not item.get("unidentified")
            if have != want:
                return False, set()
        elif key == "HasExplicitMod":
            names = [m.get("name") or "" for m in item.get("mods", [])]
            texts = " ".join(m["text"] for m in item.get("mods", [])).lower()
            if not any(v and (v in names or v.lower() in texts) for v in vals if not v.isdigit()):
                unknown.add(key)  # needs affix names (Ctrl+Alt+C copy)
        else:
            unknown.add(key)
    return True, unknown


def style_of(actions: list | dict) -> dict:
    """Label style for the page preview: font size, colours (r,g,b,a), sound, effect, minimap icon."""
    d = dict(actions) if isinstance(actions, list) else actions

    def col(k):
        v = d.get(k)
        if not v:
            return None
        n = [int(x) for x in v[:4] if str(x).lstrip("-").isdigit()]
        return n + [255] * (4 - len(n)) if len(n) >= 3 else None
    return {"font": int(d["SetFontSize"][0]) if d.get("SetFontSize") else 32, "text": col("SetTextColor"),
            "border": col("SetBorderColor"), "background": col("SetBackgroundColor"),
            "sound": d.get("PlayAlertSound"), "effect": d.get("PlayEffect"), "icon": d.get("MinimapIcon")}
