"""Comparison of an observed test output with its committed expected output (the crash-retry unit tests).

An expected value matches when it is equal, or when it is a placeholder string:
  "<num>"       any number >= 0
  "<ge:X>"      a number >= X        "<lt:X>"  a number < X
  "<re:P>"      a string that matches the regular expression P in full (re.DOTALL)
  "<any>"       anything
Dicts must have exactly the expected keys (expected keys starting with "_" are notes and are skipped); lists the
expected length.
"""
import json
import re


def _num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def match(exp, got, path="$"):
    """[] when `got` matches `exp`, else the list of differences (path: what)."""
    if isinstance(exp, str) and exp.startswith("<") and exp.endswith(">"):
        body = exp[1:-1]
        if body == "any":
            return []
        if body == "num":
            return [] if _num(got) and got >= 0 else ["%s: want a number >= 0, got %r" % (path, got)]
        if body.startswith("ge:"):
            x = float(body[3:])
            return [] if _num(got) and got >= x else ["%s: want >= %s, got %r" % (path, x, got)]
        if body.startswith("lt:"):
            x = float(body[3:])
            return [] if _num(got) and got < x else ["%s: want < %s, got %r" % (path, x, got)]
        if body.startswith("re:"):
            ok = isinstance(got, str) and re.fullmatch(body[3:], got, re.DOTALL) is not None
            return [] if ok else ["%s: want /%s/, got %r" % (path, body[3:], got)]
    if isinstance(exp, dict):
        if not isinstance(got, dict):
            return ["%s: want a dict, got %r" % (path, got)]
        exp = {k: v for k, v in exp.items() if not k.startswith("_")}   # "_case" / "_about": notes, not outputs
        out = []
        if set(exp) != set(got):
            out.append("%s: keys %s missing, %s extra" % (path, sorted(set(exp) - set(got)), sorted(set(got) - set(exp))))
        for k in exp:
            if k in got:
                out += match(exp[k], got[k], "%s.%s" % (path, k))
        return out
    if isinstance(exp, list):
        if not isinstance(got, list):
            return ["%s: want a list, got %r" % (path, got)]
        if len(exp) != len(got):
            return ["%s: want %d items, got %d: %s" % (path, len(exp), len(got), json.dumps(got)[:400])]
        out = []
        for i, (a, b) in enumerate(zip(exp, got)):
            out += match(a, b, "%s[%d]" % (path, i))
        return out
    if _num(exp) and _num(got):
        return [] if exp == got else ["%s: want %r, got %r" % (path, exp, got)]
    return [] if exp == got else ["%s: want %r, got %r" % (path, exp, got)]


def load(path):
    with open(path, encoding="utf-8") as f:
        d = json.load(f)
    return {k: v for k, v in d.items() if not k.startswith("_")}
