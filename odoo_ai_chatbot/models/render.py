"""Render only known Markdown constructs, escaping all model-provided text."""
import re
from html import escape

from odoo.tools import html_sanitize


_LINK = r'/(?:odoo/[\w.]+/\d+|web/content/\d+(?:\?download=(?:true|1))?)'
_TOKEN = re.compile(
    r'\*\*(.+?)\*\*|`([^`]+)`|\[([^\]]+)\]\((' + _LINK + r')\)'
    r'|<a href="(' + _LINK + r')"(?: target="_blank")?>([^<]+)</a>'
)


def _inline(line):
    parts = []
    pos = 0
    for m in _TOKEN.finditer(line):
        parts.append(escape(line[pos:m.start()]))
        bold, code, label, url, link, text = m.groups()
        if bold:
            parts.append(f'<strong>{escape(bold)}</strong>')
        elif code:
            parts.append(f'<code>{escape(code)}</code>')
        else:
            parts.append(f'<a href="{escape(url or link)}">{escape(label or text)}</a>')
        pos = m.end()
    return ''.join(parts) + escape(line[pos:])


def render(text):
    lines = text.splitlines()
    out = []
    i = 0
    while i < len(lines):
        line = lines[i].strip()
        i += 1
        if line.startswith('```'):
            start = i
            while i < len(lines) and not lines[i].strip().startswith('```'):
                i += 1
            out.append('<pre><code>' + escape('\n'.join(lines[start:i])) + '</code></pre>')
            i += 1
        elif '|' in line and i < len(lines) and re.fullmatch(r'[\s:|\-]+', lines[i]) and '-' in lines[i]:
            def row(value, tag):
                return '<tr>' + ''.join(f'<{tag}>{_inline(c.strip())}</{tag}>'
                                       for c in value.strip().strip('|').split('|')) + '</tr>'
            out.append('<table><thead>' + row(line, 'th') + '</thead><tbody>')
            i += 1
            while i < len(lines) and '|' in lines[i]:
                out.append(row(lines[i], 'td'))
                i += 1
            out.append('</tbody></table>')
        elif line.startswith(('- ', '* ')):
            out.append('<ul>')
            i -= 1
            while i < len(lines) and lines[i].strip().startswith(('- ', '* ')):
                out.append('<li>' + _inline(lines[i].strip()[2:]) + '</li>')
                i += 1
            out.append('</ul>')
        elif line:
            heading = re.match(r'^#{1,6}\s+(.+)', line)
            out.append('<p>' + ('<strong>' + _inline(heading[1]) + '</strong>'
                                 if heading else _inline(line)) + '</p>')
    return html_sanitize(''.join(out))
