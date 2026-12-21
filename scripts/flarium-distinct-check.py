#!/usr/bin/env python3
"""Distinct-face guard for the Flair apps.

Alyshia's rule: each app gets a distinct look within the same Ember
family, not one shared UI template. The palette guard already proves
the family colours agree; this guard proves the faces did not collapse
into copies of each other. Shared palette colours are expected and
allowed -- what must stay distinct is each app's words, structure and
QML body. A copy-pasted template (the failure this catches) shows up
as near-identical normalised lines, identical structure counts, or
shared headline text.

Read-only. Exit 1 with one line per problem, 0 when every face is
distinct. This proves source-level distinctness only; it renders
nothing and says nothing about how a window looks on glass.
"""
import hashlib
import itertools
import os
import re
import sys

# Real apps sit at 0.05-0.22 pairwise line similarity (shared Ember
# scaffolding). 0.35 leaves room for that scaffolding while a copied
# template lands far above it.
MAX_LINE_SIMILARITY = 0.35
STRUCTURE_KEYS = ("RowLayout", "ColumnLayout", "GridLayout", "ListView",
                  "Repeater", "MouseArea", "Rectangle", "TextField",
                  "TextArea", "Flickable", "ScrollView")


def fingerprint(path):
    with open(path, encoding="utf-8") as fh:
        body = fh.read()
    lines = {re.sub(r"\s+", " ", line.strip())
             for line in body.splitlines()
             if line.strip() and line.strip() not in "{}"}
    texts = {t.strip() for t in re.findall(r'text:\s*"([^"]+)"', body)
             if t.strip()}
    structure = tuple(len(re.findall(r"\b%s\b" % key, body))
                      for key in STRUCTURE_KEYS)
    return {
        "hash": hashlib.sha256(body.encode()).hexdigest(),
        "lines": lines,
        "texts": texts,
        "structure": structure,
    }


def check(root):
    apps_dir = os.path.join(root, "apps")
    apps = {}
    problems = []
    if os.path.isdir(apps_dir):
        for name in sorted(os.listdir(apps_dir)):
            qml = os.path.join(apps_dir, name, "qml", "main.qml")
            if os.path.isfile(qml):
                apps[name] = fingerprint(qml)
    if len(apps) < 2:
        problems.append("found %d Flair app QML face(s), expected at "
                        "least 2 to compare" % len(apps))
        return problems, apps
    for name, face in apps.items():
        if len(face["texts"]) < 3:
            problems.append("%s: only %d static text label(s); a face "
                            "needs its own words" % (name, len(face["texts"])))
    for (a_name, a), (b_name, b) in itertools.combinations(
            sorted(apps.items()), 2):
        if a["hash"] == b["hash"]:
            problems.append("%s and %s: identical QML -- one face copied"
                            % (a_name, b_name))
            continue
        union = a["lines"] | b["lines"]
        similarity = len(a["lines"] & b["lines"]) / len(union) if union else 1.0
        if similarity > MAX_LINE_SIMILARITY:
            problems.append(
                "%s and %s: %.0f%% of QML lines shared (limit %.0f%%) -- "
                "distinct faces, not one template"
                % (a_name, b_name, similarity * 100,
                   MAX_LINE_SIMILARITY * 100))
        if a["structure"] == b["structure"]:
            problems.append("%s and %s: identical layout/control "
                            "structure %s" % (a_name, b_name, a["structure"]))
        shared = a["texts"] & b["texts"]
        if shared:
            problems.append("%s and %s: shared static label(s) %s -- each "
                            "app speaks in its own words"
                            % (a_name, b_name,
                               ", ".join(sorted(repr(t) for t in shared))))
    return problems, apps


def main(argv):
    root = argv[1] if len(argv) > 1 else os.path.dirname(
        os.path.dirname(os.path.abspath(__file__)))
    problems, apps = check(root)
    for problem in problems:
        print("FAIL", problem)
    if problems:
        return 1
    print("ok   %d Flair faces distinct (words, structure, QML body); "
          "shared Ember palette allowed" % len(apps))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
