#!/bin/sh
# Rebuild spectrum-analyzer-manual.html (images embedded) and .pdf from manual.html.
cd "$(dirname "$0")"
python3 - <<'PY'
import base64, re
s = open("manual.html").read()
s = re.sub(r'src="(fig-[^"]+\.png)"',
           lambda m: 'src="data:image/png;base64,' + base64.b64encode(open(m.group(1), "rb").read()).decode() + '"', s)
open("../spectrum-analyzer-manual.html", "w").write(s)
PY
cd .. && rm -f spectrum-analyzer-manual.pdf
soffice --headless --convert-to "pdf:writer_web_pdf_Export" --outdir . spectrum-analyzer-manual.html > /dev/null 2>&1
ls -la spectrum-analyzer-manual.html spectrum-analyzer-manual.pdf
