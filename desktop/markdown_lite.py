"""Zero-dependency, HTML-safe Markdown-lite to Qt RichText renderer for NexusDesk v7.

Renders agent messages (fenced code blocks, inline code, bold, bullet lists, headings,
and #D*/#A*/#G* member mention highlights) cleanly inside Qt QLabel widgets without any
heavy WebEngine overhead.
"""

from __future__ import annotations

import html
import re

from .theme import palette

_FENCE_RE = re.compile(r"```([a-zA-Z0-9_+-]*)\n?(.*?)```", re.DOTALL)
_INLINE_CODE_RE = re.compile(r"`([^`\n]+)`")
_BOLD_RE = re.compile(r"\*\*([^\n*]+?)\*\*")
_MENTION_RE = re.compile(r"(@?#[DAG]\d+)\b")

COLLAPSE_CHAR_LIMIT = 560
COLLAPSE_LINE_LIMIT = 11


def needs_collapse(text: str) -> bool:
    s = str(text or "")
    return len(s) > COLLAPSE_CHAR_LIMIT or s.count("\n") >= COLLAPSE_LINE_LIMIT


def make_preview_text(text: str) -> str:
    s = str(text or "").strip()
    lines = s.splitlines()
    if len(lines) > 8:
        s = "\n".join(lines[:8])
    if len(s) > 420:
        s = s[:416].rstrip()
    return s + "…"


def _format_inline(escaped_line: str, p: dict[str, str]) -> str:
    code_tokens: list[str] = []

    def _stash_code(m: re.Match[str]) -> str:
        idx = len(code_tokens)
        code_tokens.append(
            f"<span style='font-family:Cascadia Code,Consolas,monospace;font-size:11.5px;"
            f"background:{p['code_bg']};color:{p['code_fg']};padding:1px 4px;'>{m.group(1)}</span>"
        )
        return f"\x00CODE{idx}\x00"

    out = _INLINE_CODE_RE.sub(_stash_code, escaped_line)
    out = _BOLD_RE.sub(f"<b style='color:{p['text_strong']};'>\\1</b>", out)
    out = _MENTION_RE.sub(
        f"<span style='font-family:Cascadia Code,Consolas,monospace;font-weight:700;"
        f"color:{p['accent']};'>\\1</span>",
        out,
    )
    for idx, snippet in enumerate(code_tokens):
        out = out.replace(f"\x00CODE{idx}\x00", snippet)
    return out


def render_markdown_html(text: str, theme_mode: str = "neutral") -> str:
    """Convert raw agent message text into safe, styled Qt RichText HTML."""
    p = palette(theme_mode)
    raw = str(text or "").replace("\r\n", "\n").replace("\r", "\n")

    # Split out fenced code blocks first so their contents stay verbatim monospace
    parts: list[str] = []
    pos = 0
    for m in _FENCE_RE.finditer(raw):
        if m.start() > pos:
            parts.append(_render_prose_block(raw[pos : m.start()], p))
        lang = html.escape((m.group(1) or "").strip())
        code = html.escape(m.group(2).strip("\n"))
        lang_hdr = f"<span style='font-size:10px;color:{p['text_subtle']};'>[{lang}]</span><br/>" if lang else ""
        code_lines = "<br/>".join(line.replace(" ", "&nbsp;") for line in code.split("\n"))
        parts.append(
            f"<p style='margin-top:4px;margin-bottom:4px;background-color:{p['code_bg']};"
            f"font-family:Cascadia Code,Consolas,monospace;font-size:11.5px;color:{p['code_fg']};'>"
            f"{lang_hdr}{code_lines}</p>"
        )
        pos = m.end()
    if pos < len(raw):
        parts.append(_render_prose_block(raw[pos:], p))
    return "".join(parts)


def _render_prose_block(block: str, p: dict[str, str]) -> str:
    out_lines: list[str] = []
    for raw_line in block.split("\n"):
        stripped = raw_line.strip()
        if not stripped:
            out_lines.append("<div style='height:4px;'></div>")
            continue
        esc = html.escape(raw_line)
        # Headings (# / ## / ###)
        hm = re.match(r"^#{1,3}\s+(.+)$", stripped)
        if hm:
            title_html = _format_inline(html.escape(hm.group(1)), p)
            out_lines.append(
                f"<div style='font-weight:700;color:{p['text_strong']};margin:3px 0 2px 0;'>{title_html}</div>"
            )
            continue
        # Bullet list (- / * / •)
        bm = re.match(r"^[-*•]\s+(.+)$", stripped)
        if bm:
            item_html = _format_inline(html.escape(bm.group(1)), p)
            out_lines.append(
                f"<div style='margin:1px 0 1px 6px;'><span style='color:{p['accent']};font-weight:700;'>•</span> {item_html}</div>"
            )
            continue
        out_lines.append(f"<div style='margin:1px 0;'>{_format_inline(esc, p)}</div>")
    return "".join(out_lines)
