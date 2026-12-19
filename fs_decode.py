"""Decode FamilySearch historical-record identifiers (1:1: ARKs) as base-30 numbers.

Alphabet from Murphy's Lab (2014), re-tested in Corva, "Record numbers as line
pointers in Ancestry and FamilySearch census indexes" (working paper, 2026).

    python fs_decode.py 6XTT-1NCD            # decode
    python fs_decode.py 6XTT-1NCD --around 2 # print neighbouring identifiers

A neighbouring identifier is a candidate only. Open it and check it against the
record image before using it. Do not step through identifiers automatically.
"""
import argparse

ALPHABET = "M9S3Q7W4HCZ8D6XFNJVK2LGP5RTYB1"  # M = 0 ... 1 = 29


def decode(ark: str) -> int:
    s = ark.strip().split(":")[-1].replace("-", "").upper()
    v = 0
    for c in s:
        if c not in ALPHABET:
            raise ValueError(f"{c!r} is not in the FamilySearch alphabet")
        v = v * 30 + ALPHABET.index(c)
    return v


def encode(value: int, length: int) -> str:
    chars = []
    for _ in range(length):
        value, r = divmod(value, 30)
        chars.append(ALPHABET[r])
    if value:
        raise ValueError("value does not fit in that many characters")
    s = "".join(reversed(chars))
    return s[:4] + "-" + s[4:]


def neighbours(ark: str, k: int = 1):
    s = ark.strip().split(":")[-1].replace("-", "").upper()
    v = decode(s)
    return [(d, encode(v + d, len(s))) for d in range(-k, k + 1) if d]


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("ark")
    ap.add_argument("--around", type=int, default=0)
    a = ap.parse_args()
    print(a.ark, decode(a.ark))
    for d, n in neighbours(a.ark, a.around) if a.around else []:
        print(f"{d:+d}  1:1:{n}")
