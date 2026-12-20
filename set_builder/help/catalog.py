"""Aggregated Help catalog, search helpers, and dark RTL HTML renderer."""

from __future__ import annotations

import html
import re
from typing import Dict, List, Optional

from ..i18n import get_language, is_rtl, tr
from .en import TOPICS_EN
from .topics_editing import TOPICS_EDITING
from .topics_getting_started import TOPICS_GETTING_STARTED
from .topics_reference import TOPICS_REFERENCE

HELP_TOPICS: List[Dict[str, object]] = [
    *TOPICS_GETTING_STARTED,
    *TOPICS_EDITING,
    *TOPICS_REFERENCE,
]

_TOPICS_BY_LANG: Dict[str, List[Dict[str, object]]] = {
    "he": HELP_TOPICS,
    "en": TOPICS_EN,
}


def get_help_topics(lang: Optional[str] = None) -> List[Dict[str, object]]:
    """Return help topics for `lang` (or the active app language), falling back to English/Hebrew."""
    code = (lang or get_language()).lower()
    if code in _TOPICS_BY_LANG:
        return _TOPICS_BY_LANG[code]
    return _TOPICS_BY_LANG.get("en", HELP_TOPICS)

_TAG_RE = re.compile(r"<[^>]+>")
_CODE_RE = re.compile(r"<code>(.*?)</code>", re.DOTALL)
_BLOCK_RTL_RE = re.compile(r"<(h[1-3]|p|div|table)(\s[^>]*)?>")
_INNER_LIST_RE = re.compile(
    r"<(ol|ul)>((?:(?!<(?:ol|ul)\b).)*?)</\1>",
    re.DOTALL | re.IGNORECASE,
)
_LI_RE = re.compile(r"<li>(.*?)</li>", re.DOTALL | re.IGNORECASE)


def _convert_lists_to_rtl_tables(html_text: str) -> str:
    """Convert <ol>/<ul> lists (including nested ones) to right-aligned RTL tables for Qt QTextBrowser."""

    def _convert_one(match: re.Match[str]) -> str:
        list_type = match.group(1).lower()
        inner = match.group(2)
        items = _LI_RE.findall(inner)
        if not items:
            return match.group(0)
        rows: List[str] = []
        for idx, item_html in enumerate(items, start=1):
            marker = f"\u2066{idx}.\u2069" if list_type == "ol" else "•"
            rows.append(
                "<tr>"
                f'<td valign="top" align="right" '
                f'style="border:none; background:transparent; color:#E5E7EB; padding:3px 4px 3px 0;">{item_html.strip()}</td>'
                f'<td width="22" valign="top" align="right" '
                f'style="border:none; background:transparent; color:#38BDF8; font-weight:700; padding:3px 0 3px 4px; white-space:nowrap;">{marker}</td>'
                "</tr>"
            )
        return (
            '<table width="100%" cellspacing="0" cellpadding="0" '
            'style="border-collapse:collapse; border:none; background:transparent; margin:4px 0 10px 0;">'
            + "".join(rows)
            + "</table>"
        )

    prev = None
    out = html_text
    while prev != out:
        prev = out
        out = _INNER_LIST_RE.sub(_convert_one, out)
    return out


def _inject_qt_rtl(body_html: str) -> str:
    """Apply explicit dir/align attributes, RTL list tables, and bidi isolates for Qt QTextBrowser."""
    out = _CODE_RE.sub(lambda m: f'<code dir="ltr">\u2066{m.group(1)}\u2069</code>', body_html)
    out = _convert_lists_to_rtl_tables(out)

    def _add_rtl(match: re.Match[str]) -> str:
        tag = match.group(1)
        attrs = match.group(2) or ""
        if "dir=" not in attrs:
            attrs += ' dir="rtl"'
        if "align=" not in attrs and tag in ("h1", "h2", "h3", "p", "div"):
            attrs += ' align="right"'
        return f"<{tag}{attrs}>"

    return _BLOCK_RTL_RE.sub(_add_rtl, out)

_TOPIC_CSS = """
body {
    background-color: #23262B;
    color: #E5E7EB;
    font-family: "Segoe UI", "Tahoma", sans-serif;
    font-size: 13px;
    line-height: 1.65;
    direction: rtl;
    text-align: right;
    margin: 0;
    padding: 0;
}
h1 {
    color: #F9FAFB;
    font-size: 20px;
    margin: 0 0 12px 0;
    padding-bottom: 8px;
    border-bottom: 2px solid #006E96;
}
h2 {
    color: #38BDF8;
    font-size: 15px;
    margin: 20px 0 8px 0;
}
h3 {
    color: #E5E7EB;
    font-size: 14px;
    margin: 16px 0 6px 0;
}
p { margin: 6px 0 10px 0; }
p.lead { color: #D1D5DB; font-size: 14px; }
ul, ol { margin: 6px 0 12px 0; padding-right: 22px; }
li { margin: 4px 0; }
code {
    background-color: #1E2126;
    color: #7DD3FC;
    border: 1px solid #3A3F47;
    border-radius: 3px;
    padding: 1px 5px;
    font-family: "Consolas", "Segoe UI", monospace;
    font-size: 12px;
    direction: ltr;
    unicode-bidi: embed;
}
a { color: #38BDF8; text-decoration: none; }
a:hover { text-decoration: underline; }
table {
    width: 100%;
    border-collapse: collapse;
    margin: 10px 0 14px 0;
    background-color: #1E2126;
}
th, td {
    border: 1px solid #3A3F47;
    padding: 7px 10px;
    text-align: right;
    vertical-align: top;
}
th {
    background-color: #2B2F36;
    color: #F9FAFB;
    font-weight: 700;
}
.callout {
    border-right: 4px solid #0284C7;
    background-color: #1E2126;
    padding: 10px 14px;
    margin: 12px 0;
    border-radius: 4px;
}
.callout.tip { border-right-color: #10B981; }
.callout.warn { border-right-color: #F59E0B; }
.callout.note { border-right-color: #38BDF8; }
.meta {
    color: #9CA3AF;
    font-size: 11px;
    margin-top: 22px;
    padding-top: 8px;
    border-top: 1px solid #3A3F47;
}
"""


def find_topic(topic_id: str, lang: Optional[str] = None) -> Optional[Dict[str, object]]:
    """Return the topic dict matching topic_id, or None."""
    for topic in get_help_topics(lang):
        if topic["id"] == topic_id:
            return topic
    return None


def _strip_html(text: str) -> str:
    return html.unescape(_TAG_RE.sub(" ", text)).lower()


def search_topics(query: str, lang: Optional[str] = None) -> List[Dict[str, object]]:
    """Filter and rank topics: title/keyword matches before body-only matches."""
    topics = get_help_topics(lang)
    q = query.strip().lower()
    if not q:
        return list(topics)
    scored: List[tuple[int, int, Dict[str, object]]] = []
    for idx, topic in enumerate(topics):
        title = str(topic["title"]).lower()
        category = str(topic["category"]).lower()
        keywords = " ".join(str(k) for k in topic.get("keywords", [])).lower()
        body = _strip_html(str(topic["body"]))
        if q in title:
            score = 0
        elif q in keywords:
            score = 1
        elif q in category:
            score = 2
        elif q in body:
            score = 3
        else:
            continue
        scored.append((score, idx, topic))
    scored.sort(key=lambda item: (item[0], item[1]))
    return [item[2] for item in scored]


def render_topic_html(topic: Dict[str, object], standalone: bool = False, lang: Optional[str] = None) -> str:
    """Wrap a topic HTML snippet into a full dark-themed RTL or LTR document."""
    active_lang = (lang or get_language()).lower()
    rtl = active_lang == "he" or (lang is None and is_rtl())
    doc_dir = "rtl" if rtl else "ltr"
    align = "right" if rtl else "left"
    title = html.escape(str(topic["title"]))
    category = html.escape(str(topic["category"]))
    body = str(topic["body"])
    css = _TOPIC_CSS
    if not rtl:
        css = css.replace("direction: rtl;", "direction: ltr;").replace("text-align: right;", "text-align: left;").replace("padding-right: 22px;", "padding-left: 22px;")
    if standalone:
        # Convert internal help:// links into simple anchors when opened in a browser
        body = body.replace('href="help://', 'href="#')
    elif rtl:
        body = _inject_qt_rtl(body)
    app_label = "\u2066Korg Pa600 Set Builder Help\u2069" if rtl else "Korg Pa600 Set Builder Help"
    meta_text = tr("help.category_meta", category=category, app=app_label)
    return (
        "<!DOCTYPE html>"
        f'<html lang="{html.escape(active_lang)}" dir="{doc_dir}"><head><meta charset="utf-8">'
        f"<title>{title}</title>"
        f"<style>{css}</style></head><body dir=\"{doc_dir}\">"
        f"{body}"
        f'<div class="meta" dir="{doc_dir}" align="{align}">{meta_text}</div>'
        "</body></html>"
    )
