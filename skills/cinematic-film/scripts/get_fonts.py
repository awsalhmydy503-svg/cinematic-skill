#!/usr/bin/env python3
"""Fetch open-licensed fonts for any text role this machine cannot match (Linux and Windows lack the
Mac faces the looks were designed with), into <project>/fonts/<role>.ttf where the engine finds them.

  python3 get_fonts.py --project my-film            # only roles that would fall back to the system default
  python3 get_fonts.py --project my-film --arabic   # also fetch open-licensed Arabic fonts (Cairo, Tajawal, Amiri)
  python3 get_fonts.py --project my-film --force    # replace them all

  cond     -> Bebas Neue (SIL Open Font License 1.1)
  hand     -> Homemade Apple (Apache License 2.0)
  ar_cond  -> Cairo (SIL Open Font License 1.1)
  ar_body  -> Tajawal (SIL Open Font License 1.1)
  ar_serif -> Amiri (SIL Open Font License 1.1)

All fonts come from the Google Fonts repository on GitHub. Keep LICENSES.txt with the project.
"""
import argparse
import pathlib
import sys
import urllib.request

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
UA = "cinematic-film/2.0 (+https://github.com/Moh4696/cinematic-skill)"

FONTS_LATIN = {
    "cond": ("https://raw.githubusercontent.com/google/fonts/main/ofl/bebasneue/BebasNeue-Regular.ttf", "Bebas Neue", "SIL Open Font License 1.1"),
    "hand": ("https://raw.githubusercontent.com/google/fonts/main/apache/homemadeapple/HomemadeApple-Regular.ttf", "Homemade Apple", "Apache License 2.0"),
}

FONTS_ARABIC = {
    "ar_cond": ("https://raw.githubusercontent.com/google/fonts/main/ofl/cairo/Cairo%5Bslnt%2Cwght%5D.ttf", "Cairo", "SIL Open Font License 1.1"),
    "ar_body": ("https://raw.githubusercontent.com/google/fonts/main/ofl/tajawal/Tajawal-Medium.ttf", "Tajawal", "SIL Open Font License 1.1"),
    "ar_serif": ("https://raw.githubusercontent.com/google/fonts/main/ofl/amiri/Amiri-Regular.ttf", "Amiri", "SIL Open Font License 1.1"),
}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--project", required=True)
    ap.add_argument("--arabic", action="store_true", help="fetch open-licensed Arabic fonts (Cairo, Tajawal, Amiri)")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    from engine import resolve_typeface
    fdir = pathlib.Path(a.project) / "fonts"; fdir.mkdir(parents=True, exist_ok=True)
    notes = []
    targets = dict(FONTS_LATIN)
    if a.arabic:
        targets.update(FONTS_ARABIC)
    for role, (url, name, lic) in targets.items():
        _, desc = resolve_typeface(role, fdir)
        out = fdir / f"{role}.ttf"
        if not a.force and out.exists():
            print(f"{role:<9} already {out.name}")
            continue
        if not a.force and not role.startswith("ar_") and not desc.startswith("system default"):
            print(f"{role:<9} already {desc}")
            continue
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=60) as r:
                out.write_bytes(r.read())
            print(f"{role:<9} -> fonts/{role}.ttf  ({name}, {lic})")
            notes.append(f"{role}.ttf: {name}, {lic}, from {url}")
        except Exception as e:
            print(f"{role:<9} FAILED ({e}) - download manually from {url}", file=sys.stderr)
    if notes:
        with open(fdir / "LICENSES.txt", "a", encoding="utf-8") as f:
            f.write("\n".join(notes) + "\n")


if __name__ == "__main__":
    main()
