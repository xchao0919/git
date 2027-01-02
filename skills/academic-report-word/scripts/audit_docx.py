#!/usr/bin/env python3
"""Read-only structural audit for common sequential-numbered scholarly DOCX.

No network calls, no file changes. This checks OOXML, not Microsoft Word rendering.
Run with --strict only when the document is supposed to use ascending numeric
citations, native bibliography lists, and internal numbered REF fields.
"""
import argparse
import collections
import json
import re
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
NS = {"w": W[1:-1]}
BIB = {"参考文献", "参考书目", "references", "bibliography"}
CITE = re.compile(r"\[\s*(\d+(?:\s*[-–—,，、]\s*\d+)*)\s*\]")
REF = re.compile(r'^\s*REF\s+(?:"([^"]+)"|([^\s]+))', re.I)
HEADING_LOOK = re.compile(r"^(?:[一二三四五六七八九十]+、|\d+(?:\.\d+)+\s+|第[一二三四五六七八九十]+章\s)")
EXTRA_STORIES = re.compile(r"word/(?:footnotes|endnotes|header\d+|footer\d+)\.xml$")


def child(el, tag):
    return el.find(W + tag) if el is not None else None


def value(el, tag, default=None):
    e = child(el, tag)
    return e.get(W + "val", default) if e is not None else default


def ptext(p):
    return "".join(e.text or "" for e in p.iter(W + "t"))


def ordered_unique(values):
    return list(dict.fromkeys(values))


def expand_cites(s):
    out = []
    for m in CITE.finditer(s):
        for segment in re.split("[,，、]", m.group(1)):
            parts = re.split("[-–—]", segment)
            try:
                if len(parts) == 1:
                    out.append(int(parts[0]))
                elif len(parts) == 2:
                    a, b = map(int, parts)
                    if 0 < a <= b and b - a <= 500:
                        out.extend(range(a, b + 1))
            except ValueError:
                pass
    return out


def fields_in(p):
    """Collect simple and complex field instructions/cache from normal paragraph flow."""
    fields = []
    stack = []
    for el in p.iter():
        if el.tag == W + "fldSimple":
            fields.append((el.get(W + "instr", ""), ptext(el)))
        elif el.tag == W + "fldChar":
            k = el.get(W + "fldCharType")
            if k == "begin":
                stack.append({"code": [], "result": [], "cache": False})
            elif k == "separate" and stack:
                stack[-1]["cache"] = True
            elif k == "end" and stack:
                f = stack.pop()
                fields.append(("".join(f["code"]), "".join(f["result"])))
        elif el.tag == W + "instrText" and stack and not stack[-1]["cache"]:
            stack[-1]["code"].append(el.text or "")
        elif el.tag == W + "t" and stack and stack[-1]["cache"]:
            stack[-1]["result"].append(el.text or "")
    return fields, len(stack)


def audit(path):
    issues, warnings = [], []
    with zipfile.ZipFile(path) as z:
        def readxml(name, required=False):
            try:
                return ET.fromstring(z.read(name))
            except KeyError:
                if required:
                    raise ValueError(f"required DOCX part missing: {name}")
                return None
        root = readxml("word/document.xml", True)
        styles = readxml("word/styles.xml")
        numbering = readxml("word/numbering.xml")
        extra = [n for n in z.namelist() if EXTRA_STORIES.fullmatch(n)]
        for n in extra:
            x = readxml(n)
            if x is not None and expand_cites(" ".join(t.text or "" for t in x.iter(W+"t"))):
                warnings.append(f"{n} has bracketed numbers; manually merge its citation order if relevant.")

    body = child(root, "body")
    if body is None:
        raise ValueError("No Word body")
    ps = list(body.iter(W + "p"))
    stylemap = {}
    if styles is not None:
        for st in styles.findall(W + "style"):
            stylemap[st.get(W + "styleId")] = {
                "name": value(st, "name", ""),
                "outline": value(child(st, "pPr"), "outlineLvl"),
                "base": value(st, "basedOn"),
            }

    def heading_level(p):
        props = child(p, "pPr")
        direct = value(props, "outlineLvl")
        if direct is not None and direct.isdigit() and int(direct) < 9:
            return int(direct) + 1
        style_id = value(props, "pStyle")
        seen = set()
        while style_id and style_id not in seen:
            seen.add(style_id)
            st = stylemap.get(style_id, {})
            level = st.get("outline")
            if level is not None and level.isdigit() and int(level) < 9:
                return int(level) + 1
            s = st.get("name") or style_id
            match = re.fullmatch(r"(?:heading\s*|标题\s*)([1-9])", s, re.I)
            if match:
                return int(match.group(1))
            style_id = st.get("base")
        return None

    headings = collections.Counter()
    apparent_not_semantic = []
    for i, p in enumerate(ps, 1):
        lev = heading_level(p)
        if lev:
            headings[lev] += 1
        elif HEADING_LOOK.match(ptext(p).strip()):
            apparent_not_semantic.append(i)
    if apparent_not_semantic:
        warnings.append("Some heading-like paragraphs lack a recognized outline level; inspect manually.")
    if not headings:
        warnings.append("No semantic headings detected; check template requirement.")

    bibliography_start = next((i for i, p in enumerate(ps) if ptext(p).strip().casefold() in BIB), None)
    result = {
        "headings_by_level": dict(sorted(headings.items())),
        "apparent_headings_without_outline_paragraphs": apparent_not_semantic,
        "bibliography_found": bibliography_start is not None,
    }
    explicit_colors = collections.Counter()
    for el in body.iter(W + "r"):
        col = child(child(el, "rPr"), "color")
        if col is not None:
            c = col.get(W + "val", "auto").upper()
            if c not in {"000000", "AUTO"}:
                explicit_colors[c] += 1
            if col.get(W + "themeColor") not in (None, "text1", "dark1", "black"):
                warnings.append("A text run uses a non-default theme color; inspect actual rendering.")
    if explicit_colors:
        warnings.append("Explicit non-black text colors present; inspect if authorized by template.")
    result["explicit_nonblack_run_colors"] = dict(explicit_colors)
    result["color_limit"] = "Checks explicit run colors, not all inherited styles, drawings, or pixels."

    if bibliography_start is None:
        warnings.append("No recognized standalone bibliography heading; citation audit not applicable.")
        result.update(issues=issues, warnings=ordered_unique(warnings), scope="static OOXML only")
        return result

    # End reference section at next recognized heading (e.g., appendix).
    stop = next((i for i in range(bibliography_start + 1, len(ps)) if heading_level(ps[i])), len(ps))
    before = ps[:bibliography_start]
    bib_ps = [p for p in ps[bibliography_start + 1:stop] if ptext(p).strip()]
    if stop < len(ps):
        warnings.append("A section follows bibliography; review its citations/appendix separately.")
    if not bib_ps:
        issues.append("Bibliography has no nonempty entries.")

    num_defs, abs_defs = {}, {}
    if numbering is not None:
        for n in numbering.findall(W + "num"):
            num_defs[n.get(W + "numId")] = n
        for a in numbering.findall(W + "abstractNum"):
            abs_defs[a.get(W + "abstractNumId")] = a
    prior_num_ids = {value(child(child(p, "pPr"), "numPr"), "numId") for p in before}
    counters = {}
    refs = []
    anchor_numbers = {}
    seen_bookmarks = collections.Counter(
        e.get(W + "name") for e in body.iter(W + "bookmarkStart") if e.get(W + "name")
    )
    for idx, p in enumerate(bib_ps, 1):
        numpr = child(child(p, "pPr"), "numPr")
        numid, level = value(numpr, "numId"), value(numpr, "ilvl", "0")
        manual = re.match(r"^\s*\[(\d+)\]", ptext(p))
        number, native = None, False
        if numid not in (None, "0"):
            native = True
            num = num_defs.get(numid)
            abstract = abs_defs.get(value(num, "abstractNumId"))
            lvl = next((x for x in abstract.findall(W + "lvl") if x.get(W + "ilvl") == level), None) if abstract is not None else None
            override = next((x for x in num.findall(W + "lvlOverride") if x.get(W + "ilvl") == level), None) if num is not None else None
            override_lvl = child(override, "lvl")
            if override_lvl is not None:
                lvl = override_lvl
            if level != "0" or value(lvl, "numFmt") != "decimal" or value(lvl, "lvlText") != "[%1]" or numid in prior_num_ids:
                warnings.append(f"Reference entry {idx}: unsupported or previously used numbering definition; inspect in Word.")
                issues.append(f"Cannot statically verify native entry {idx} number.")
            else:
                start = value(override, "startOverride", value(lvl, "start", "1"))
                if start and start.isdigit():
                    number = counters.get(numid, int(start) - 1) + 1
                    counters[numid] = number
            if manual:
                issues.append(f"Reference entry {idx}: native numbering plus literal number (possible duplicate).")
        elif manual:
            number = int(manual.group(1))
            warnings.append(f"Reference entry {idx}: literal number, not native Word list.")
        else:
            issues.append(f"Reference entry {idx}: no recognized numbering.")
        refs.append({"expected_position": idx, "number": number, "native_list": native})
        for e in p.iter(W + "bookmarkStart"):
            name = e.get(W + "name")
            if name:
                anchor_numbers[name] = (number, native)

    seq = [x["number"] for x in refs]
    expected = list(range(1, len(refs) + 1))
    if seq != expected:
        issues.append("Bibliography numbering is not confirmed as 1..N in order.")
    visible = [n for p in before for n in expand_cites(ptext(p))]
    first = ordered_unique(visible)
    if first != expected:
        issues.append("First observed bracketed-number order does not equal bibliography order; review candidate citations.")
    field_log, cached_refs = [], []
    for i, p in enumerate(before, 1):
        fields, unclosed = fields_in(p)
        if unclosed:
            warnings.append(f"Paragraph {i}: complex field crosses paragraph boundary or is unclosed.")
        for instruction, cache in fields:
            m = REF.match(instruction)
            if not m:
                continue
            target = m.group(1) or m.group(2)
            # Nonbibliographic REF fields (figures/tables/headings) are not citations.
            is_candidate = target in anchor_numbers or bool(CITE.fullmatch(cache.strip())) or "bibliograph" in target.lower()
            if not is_candidate:
                continue
            number, native = anchor_numbers.get(target, (None, False))
            click = bool(re.search(r"(?:^|\s)\\h(?:\s|$)", instruction))
            takes_num = bool(re.search(r"(?:^|\s)\\[nrw](?:\s|$)", instruction))
            cache_numbers = expand_cites(cache)
            cached_refs.extend(cache_numbers)
            field_log.append({"paragraph": i, "target": target, "expected_number": number, "cached_numbers": cache_numbers, "hyperlink": click, "paragraph_number_switch": takes_num})
            if number is None:
                issues.append(f"Paragraph {i}: citation REF target missing or number unknown.")
            if seen_bookmarks[target] != 1:
                issues.append(f"Paragraph {i}: citation bookmark missing or not unique.")
            if not click:
                issues.append(f"Paragraph {i}: citation REF lacks hyperlink switch.")
            if native and not takes_num:
                issues.append(f"Paragraph {i}: citation REF to a numbered entry lacks number switch.")
            if number is not None and cache_numbers != [number]:
                issues.append(f"Paragraph {i}: REF cached number does not match target; update fields and verify.")
    if collections.Counter(cached_refs) != collections.Counter(visible):
        issues.append("Visible bracketed-number candidates and cached citation REF counts differ; review literal citations or noncitation brackets.")
    if any(not r["native_list"] for r in refs):
        issues.append("Not all bibliography entries are native numbered list paragraphs.")
    if any("Error!" in ptext(p) or "找不到引用源" in ptext(p) for p in ps):
        issues.append("Potential unresolved field-error text visible.")
    result.update(
        bibliography_entries=refs,
        first_observed_citation_order=first,
        bracketed_number_candidates=len(visible),
        citation_ref_fields=len(field_log),
        field_details=field_log,
        issues=ordered_unique(issues),
        warnings=ordered_unique(warnings),
        scope="Static OOXML audit of single-level sequential bibliography. Bracket numbers are candidates, not semantic proof. Render and click-test in Word/compatible export. Does not verify sources, geometry, text in embedded images, or full alternate story order.",
    )
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("docx", type=Path)
    parser.add_argument("--strict", action="store_true", help="Return 1 if issues violate the sequential numbered bibliography workflow.")
    args = parser.parse_args()
    try:
        r = audit(args.docx)
    except (OSError, zipfile.BadZipFile, ET.ParseError, ValueError) as e:
        print(json.dumps({"error": str(e)}, ensure_ascii=False))
        return 2
    print(json.dumps(r, ensure_ascii=False, indent=2))
    return int(args.strict and (bool(r.get("issues")) or not r.get("bibliography_found")))


if __name__ == "__main__":
    sys.exit(main())
