"""Produce a printable one-page HTML version of the generated CFO memo."""
from pathlib import Path
import html
import re

root = Path(__file__).resolve().parent
out = root / "outputs"
source = (out / "CFO_memo.md").read_text(encoding="utf-8")
blocks = []
for paragraph in source.strip().split("\n\n"):
    escaped = html.escape(paragraph.strip())
    if escaped.startswith("# "):
        blocks.append("<h1>" + escaped[2:] + "</h1>")
    else:
        escaped = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", escaped)
        escaped = re.sub(r"`(.+?)`", r"<code>\1</code>", escaped)
        blocks.append("<p>" + escaped + "</p>")
page = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<title>CFO memo — Night Owl</title><style>
@page { size: letter; margin: .68in .75in; }
body { font: 11pt/1.23 'Times New Roman', serif; color: #111; max-width: 7in; margin: .5in auto; }
h1 { font-size: 17pt; line-height: 1.1; margin: 0 0 12pt; }
p { margin: 0 0 9pt; } code { font: inherit; }
@media print { body { margin: 0; max-width: none; } }
</style></head><body>""" + "\n".join(blocks) + "</body></html>\n"
(out / "CFO_memo_print.html").write_text(page, encoding="utf-8")
print("Created outputs/CFO_memo_print.html")
