"""Build app/data/plz_canton.json (exact postcode -> canton) from GeoNames.

    python scripts/build_plz.py

Downloads https://download.geonames.org/export/zip/CH.zip (GeoNames, CC BY 4.0, https://www.geonames.org)
and keeps, per postcode, the canton shared by most of its places. Commit the resulting file; the app
uses it automatically in preference to the coarse built-in ranges.
"""

import collections
import io
import json
import urllib.request
import zipfile
from pathlib import Path

URL = "https://download.geonames.org/export/zip/CH.zip"
OUT = Path(__file__).resolve().parent.parent / "app" / "data" / "plz_canton.json"

with urllib.request.urlopen(URL, timeout=60) as resp:
    archive = zipfile.ZipFile(io.BytesIO(resp.read()))
votes: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
for line in archive.read("CH.txt").decode("utf-8").splitlines():
    cols = line.split("\t")
    # country, postcode, place, admin1 name, admin1 code (canton), ...
    if len(cols) > 4 and cols[1].isdigit() and len(cols[4]) == 2:
        votes[cols[1]][cols[4]] += 1
table = {plz: counter.most_common(1)[0][0] for plz, counter in sorted(votes.items())}
OUT.parent.mkdir(parents=True, exist_ok=True)
OUT.write_text(json.dumps(table, ensure_ascii=False, indent=0), encoding="utf-8")
print(f"{len(table)} postcodes written to {OUT}")
