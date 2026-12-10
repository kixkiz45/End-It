"""Parse RSS 2.0, RSS 1.0 (RDF, e.g. allAfrica) and Atom (e.g. Reddit, Blogger)
into the common post shape. Stdlib only; namespace-agnostic."""
import email.utils
import html
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

_TAG_RE = re.compile(r"<[^>]+>")


def _local(tag):
    return tag.rsplit("}", 1)[-1].lower() if isinstance(tag, str) else ""


def _child(el, *names):
    for c in el:
        if _local(c.tag) in names:
            return c
    return None


def _text(el, *names):
    c = _child(el, *names)
    return (c.text or "").strip() if c is not None and c.text else ""


def strip_html(s):
    s = _TAG_RE.sub(" ", s or "")
    return " ".join(html.unescape(s).split())


def parse_date(s):
    """RFC 822 (RSS) or ISO 8601 (Atom/RDF) -> naive UTC datetime, or None."""
    s = (s or "").strip()
    if not s:
        return None
    try:
        dt = email.utils.parsedate_to_datetime(s)
    except (TypeError, ValueError, IndexError):
        dt = None
    if dt is None:
        try:
            dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        except ValueError:
            return None
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def _atom_link(entry):
    best = ""
    for c in entry:
        if _local(c.tag) == "link":
            href = c.get("href") or (c.text or "").strip()
            if c.get("rel", "alternate") == "alternate" and href:
                return href
            best = best or href
    return best


def parse_feed(data, source, lang=None, max_items=None, now=None):
    """bytes/str of a feed -> list of posts. Raises ValueError on non-XML."""
    if isinstance(data, bytes):
        data = data.lstrip(b"\xef\xbb\xbf \t\r\n")
    try:
        root = ET.fromstring(data)
    except ET.ParseError as e:
        raise ValueError(f"not a valid feed ({e})")
    now = now or datetime.now(timezone.utc).replace(tzinfo=None)
    out = []
    for el in root.iter():
        kind = _local(el.tag)
        if kind == "item":                      # RSS 2.0 and RSS 1.0/RDF
            title = _text(el, "title")
            desc = _text(el, "description") or _text(el, "encoded")
            link = _text(el, "link") or (el.get("{http://www.w3.org/1999/02/22-rdf-syntax-ns#}about") or "")
            guid = _text(el, "guid")
            dt = parse_date(_text(el, "pubdate") or _text(el, "date"))
        elif kind == "entry":                   # Atom
            title = _text(el, "title")
            desc = _text(el, "summary") or _text(el, "content")
            link = _atom_link(el)
            guid = _text(el, "id")
            dt = parse_date(_text(el, "published") or _text(el, "updated"))
        else:
            continue
        title, desc = strip_html(title), strip_html(desc)
        if not (title or desc):
            continue
        if desc.lower().startswith(title.lower()):   # Google News repeats the title
            desc = desc[len(title):].strip(" .-")
        text = f"{title}. {desc[:800]}".strip(" .") if desc else title
        post = {"id": link or guid or title, "date": (dt or now).isoformat(timespec="seconds"),
                "text": text, "source": source, "url": link or None}
        if lang and lang != "en":
            post["lang"] = lang
        out.append(post)
        if max_items and len(out) >= max_items:
            break
    return out
