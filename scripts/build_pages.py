"""Build the static, read-only demo for GitHub Pages into docs/.

  .venv/bin/python scripts/build_pages.py

Copies the demo page and the saved results. Live agent calls (the "try to fool it" box and starting a
red-team run) need the Python server and an API key, so the hosted copy shows saved runs only.
"""

import shutil
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs"
RESULTS = ROOT / "results"


def main():
    OUT.mkdir(exist_ok=True)
    html = (ROOT / "static" / "index.html").read_text()
    flag = "<script>window.TRIPWIRE_STATIC = true;</script>\n"
    assert "</head>" in html
    (OUT / "index.html").write_text(html.replace("</head>", flag + "</head>", 1))

    results = next((RESULTS / n for n in ("latest.json", "offline.json") if (RESULTS / n).exists()), None)
    if results is None:
        raise SystemExit("No results yet. Run: .venv/bin/python -m tripwire.run_eval --offline")
    shutil.copy(results, OUT / "results.json")
    redteam = RESULTS / "redteam_latest.json"
    if redteam.exists():
        shutil.copy(redteam, OUT / "redteam.json")
    else:
        (OUT / "redteam.json").unlink(missing_ok=True)
    if (ROOT / "static" / "demo.mp4").exists():
        shutil.copy(ROOT / "static" / "demo.mp4", OUT / "demo.mp4")
    for name in ("demo-poster.jpg", "demo-flow.mp4", "demo-flow-poster.jpg"):
        if (ROOT / "static" / name).exists():
            shutil.copy(ROOT / "static" / name, OUT / name)
    ext = ROOT / "extension"
    if ext.exists():
        # The extension's sample inbox works as a plain web page, and judges can download the extension itself.
        shutil.rmtree(OUT / "extension", ignore_errors=True)
        shutil.copytree(ext, OUT / "extension", ignore=shutil.ignore_patterns("*.zip", ".DS_Store"))
        with zipfile.ZipFile(OUT / "tripwire-extension.zip", "w", zipfile.ZIP_DEFLATED) as z:
            for f in sorted(ext.rglob("*")):
                if f.is_file() and f.name != ".DS_Store":
                    z.write(f, Path("tripwire-extension") / f.relative_to(ext))
    (OUT / ".nojekyll").write_text("")
    print(f"Built {OUT} from {results.name}" + (" + redteam_latest.json" if redteam.exists() else ""))


if __name__ == "__main__":
    main()
