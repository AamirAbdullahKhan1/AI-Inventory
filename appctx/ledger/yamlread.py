"""Reads the part of YAML that API specifications use, and JSON, keeping the line of every key and item. No dependency.
Scalars stay strings. Anchors and aliases are refused, never expanded."""
import json
import re


class Map(dict):
    def __init__(self):
        super().__init__()
        self.lines = {}


class Seq(list):
    def __init__(self):
        super().__init__()
        self.lines = []


class Unsupported(ValueError):
    pass


def _scalar(text):
    text = text.strip()
    if len(text) > 1 and text[0] == text[-1] and text[0] in "\"'":
        return json.decoder.scanstring(text, 1)[0] if text[0] == '"' else text[1:-1].replace("''", "'")
    if text[:1] in ("&", "*"):
        raise Unsupported("YAML anchors and aliases are not read")
    return None if text in ("", "~", "null") else text


def _uncomment(line):
    quote = None
    for i, ch in enumerate(line):
        if quote:
            quote = None if ch == quote else quote
        elif ch in "\"'" and (i == 0 or line[i - 1] in " :[{,-"):
            quote = ch
        elif ch == "#" and (i == 0 or line[i - 1] in " \t"):
            return line[:i].rstrip()
    return line.rstrip()


def _flow(text, first_line):
    """[..] / {..} / a JSON document, over several lines."""
    pos = 0

    def line():
        return first_line + text.count("\n", 0, pos)

    def skip():
        nonlocal pos
        while pos < len(text) and text[pos] in " \t\r\n,":
            pos += 1

    def value(stops):
        nonlocal pos
        skip()
        if text[pos] == "{":
            pos += 1
            out = Map()
            while True:
                skip()
                if text[pos] == "}":
                    pos += 1
                    return out
                at = line()
                key = value(":}")
                skip()
                if text[pos] != ":":
                    raise Unsupported(f"expected ':' on line {line()}")
                pos += 1
                out[key] = value(",}")
                out.lines[key] = at
        if text[pos] == "[":
            pos += 1
            out = Seq()
            while True:
                skip()
                if text[pos] == "]":
                    pos += 1
                    return out
                out.lines.append(line())
                out.append(value(",]"))
        if text[pos] == '"':
            found, pos = json.decoder.scanstring(text, pos + 1)
            return found
        start = pos
        while pos < len(text) and text[pos] not in stops and text[pos] != "\n":
            pos += 1
        return _scalar(text[start:pos])

    try:
        return value("")
    except IndexError:
        raise Unsupported("unfinished list or object")


KEY = re.compile(r"""^(?P<key>"(?:[^"\\]|\\.)*"|'[^']*'|[^:"'\[\]{}][^:]*?|\$ref)\s*:(?:\s+(?P<value>.*))?$""")


def parse(text):
    if text.lstrip().startswith(("{", "[")):
        start = len(text) - len(text.lstrip())
        return _flow(text[start:], 1 + text.count("\n", 0, start))
    raw = text.expandtabs(2).split("\n")
    rows = [(len(body) - len(body.lstrip()), body.strip(), number) for number, body in
            ((n, _uncomment(l)) for n, l in enumerate(raw, 1)) if body.strip() and body.strip() not in ("---", "...")]
    at = 0

    def block(indent):
        nonlocal at
        if rows[at][1] == "-" or rows[at][1].startswith("- "):
            out = Seq()
            while at < len(rows) and rows[at][0] == indent and (rows[at][1] == "-" or rows[at][1].startswith("- ")):
                _, body, number = rows[at]
                rest = body[1:].strip()
                out.lines.append(number)
                if rest.startswith(("[", "{")):
                    out.append(value(rest, indent, number))
                elif rest and KEY.match(rest):
                    rows[at] = (indent + len(body) - len(rest), rest, number)
                    out.append(block(rows[at][0]))
                else:
                    at += 1
                    out.append(_scalar(rest) if rest else nested(indent))
            return out
        out = Map()
        while at < len(rows) and rows[at][0] == indent:
            _, body, number = rows[at]
            match = KEY.match(body)
            if not match:
                raise Unsupported(f"line {number} is not 'key: value'")
            key = _scalar(match["key"])
            out.lines[key] = number
            out[key] = value((match["value"] or "").strip(), indent, number)
        return out

    def nested(indent):
        if at < len(rows) and (rows[at][0] > indent or rows[at][0] == indent and rows[at][1].startswith("-")):
            return block(rows[at][0])
        return None

    def value(rest, indent, number):
        nonlocal at
        if re.fullmatch(r"[|>][+-]?\d*", rest):
            at += 1
            last, parts = number, []
            while at < len(rows) and rows[at][0] > indent:
                last = rows[at][2]
                at += 1
            parts = [l.strip() for l in raw[number:last]]
            return (" " if rest[0] == ">" else "\n").join(parts).strip()
        if rest.startswith(("[", "{")):
            joined, last = rest, number
            while joined.count("[") + joined.count("{") > joined.count("]") + joined.count("}") and at + 1 < len(rows):
                at += 1
                joined += "\n" * (rows[at][2] - last) + rows[at][1]
                last = rows[at][2]
            at += 1
            return _flow(joined, number)
        at += 1
        if rest:
            while at < len(rows) and rows[at][0] > indent and not KEY.match(rows[at][1]) and not rows[at][1].startswith("-"):
                rest += " " + rows[at][1]          # a plain or quoted scalar continued on the next line
                at += 1
            return _scalar(rest)
        return nested(indent)

    return block(rows[0][0]) if rows else Map()


def documents(text):
    """Every document of a multi-document YAML file, each keeping its line numbers in the whole file."""
    if text.lstrip().startswith(("{", "[")):
        return [parse(text)]
    lines = text.split("\n")
    cuts = [-1] + [n for n, line in enumerate(lines) if line.rstrip() == "---" or line.startswith("--- ")] + [len(lines)]
    out = []
    for start, end in zip(cuts, cuts[1:]):
        tree = parse("\n" * (start + 1) + "\n".join(lines[start + 1:end]))
        if tree:
            out.append(tree)
    return out


def is_api_spec(tree):
    return isinstance(tree, dict) and any(k in tree for k in ("openapi", "swagger", "asyncapi"))
