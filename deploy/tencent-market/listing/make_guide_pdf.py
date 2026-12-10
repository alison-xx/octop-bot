"""Render guide.md to octop-bot-tencent-market-guide.pdf with headless Chrome.

uv run --no-project --with markdown python deploy/tencent-market/listing/make_guide_pdf.py
"""

import subprocess
import sys
import tempfile
from pathlib import Path

import markdown

HERE = Path(__file__).parent
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
CSS = """
body { font-family: "PingFang SC", "Microsoft YaHei", sans-serif; font-size: 11pt;
       line-height: 1.65; color: #222; margin: 0 8mm; }
h1 { color: #e0483f; font-size: 20pt; border-bottom: 2px solid #f25c54; padding-bottom: 6px; }
h2 { font-size: 14pt; margin-top: 22px; color: #333; }
table { border-collapse: collapse; width: 100%; margin: 8px 0; }
th, td { border: 1px solid #ddd; padding: 5px 8px; text-align: left; vertical-align: top; }
th { background: #fff1ee; }
code { background: #f5f5f5; padding: 1px 4px; border-radius: 3px; font-size: 10pt; }
pre { background: #f5f5f5; padding: 10px; border-radius: 4px; white-space: pre-wrap; }
pre code { padding: 0; }
"""


def main() -> int:
    body = markdown.markdown((HERE / "guide.md").read_text(), extensions=["tables", "fenced_code"])
    html = f'<!doctype html><html lang="zh"><meta charset="utf-8"><style>{CSS}</style><body>{body}</body></html>'
    out = HERE / "octop-bot-tencent-market-guide.pdf"
    with tempfile.TemporaryDirectory() as tmp:
        page = Path(tmp) / "guide.html"
        page.write_text(html)
        subprocess.run(
            [
                CHROME,
                "--headless=new",
                "--disable-gpu",
                "--no-pdf-header-footer",
                f"--user-data-dir={tmp}/profile",
                f"--print-to-pdf={out}",
                page.as_uri(),
            ],
            check=True,
            capture_output=True,
        )
    print(out, out.stat().st_size, "bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
