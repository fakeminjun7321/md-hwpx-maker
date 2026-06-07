from __future__ import annotations

import re
import tempfile
import uuid
import zipfile
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path

from hwpx import HwpxDocument
from lxml import etree


NS_HH = "{http://www.hancom.co.kr/hwpml/2011/head}"
NS_HP = "{http://www.hancom.co.kr/hwpml/2011/paragraph}"
NS_HC = "{http://www.hancom.co.kr/hwpml/2011/core}"
HP_NS = "http://www.hancom.co.kr/hwpml/2011/paragraph"

PAGE_WIDTH = 59528
PAGE_HEIGHT = 84186
PAGE_MARGIN_LR = 5668
PAGE_MARGIN_TOP = 5668
PAGE_MARGIN_BOTTOM = 5668
PAGE_HEADER_FOOTER = 4252
TABLE_WIDTH = 47600

SIZE_TITLE = 1800
SIZE_H1 = 1600
SIZE_H2 = 1400
SIZE_H3 = 1250
SIZE_BODY = 1100
SIZE_SMALL = 950
LINE_SPACING_PERCENT = 160
INDENT_UNIT = 900

DEFAULT_FONT_FACE = "Malgun Gothic"
FONT_ALIASES = {
    "맑은 고딕": "Malgun Gothic",
    "malgun-gothic": "Malgun Gothic",
    "nanum-gothic": "Nanum Gothic",
    "nanum-myeongjo": "Nanum Myeongjo",
    "hamchorom-batang": "함초롬바탕",
    "함초롱바탕": "함초롬바탕",
}
ALLOWED_FONT_FACES = {
    "함초롬바탕",
    "Malgun Gothic",
    "Nanum Gothic",
    "Nanum Myeongjo",
}
CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


@dataclass
class InlineSegment:
    text: str = ""
    bold: bool = False
    italic: bool = False
    code: bool = False
    sub: bool = False
    sup: bool = False
    equation_script: str = ""
    numbered_equation: bool = False


@dataclass
class Block:
    kind: str
    text: str = ""
    level: int = 0
    rows: list[list[str]] | None = None
    ordered: bool = False
    items: list[tuple[int, str]] | None = None


class EquationNumbering:
    def __init__(self) -> None:
        self.next = 1

    def take(self) -> int:
        value = self.next
        self.next += 1
        return value


def clean_text(value: object) -> str:
    return CONTROL_RE.sub("", str(value or "")).replace("\r\n", "\n").replace("\r", "\n")


def normalize_font_face(face: object) -> str:
    value = str(face or "").strip()
    value = FONT_ALIASES.get(value, value)
    return value if value in ALLOWED_FONT_FACES else DEFAULT_FONT_FACE


def _next_id(container) -> str:
    used = [
        int(child.get("id"))
        for child in container
        if child.get("id") is not None and child.get("id").lstrip("-").isdigit()
    ]
    return str(max(used) + 1) if used else "1"


def _char_props(doc):
    hdr = doc.oxml.headers[0]
    for child in hdr.element.iter(f"{NS_HH}charProperties"):
        return hdr, child
    return hdr, None


def _para_props(doc):
    hdr = doc.oxml.headers[0]
    for child in hdr.element.iter(f"{NS_HH}paraProperties"):
        return hdr, child
    return hdr, None


def apply_default_font(doc, face: str) -> None:
    hdr = doc.oxml.headers[0]
    changed = False
    for font in hdr.element.iter(f"{NS_HH}font"):
        if font.get("face") != face:
            font.set("face", face)
            changed = True
    if changed:
        hdr.mark_dirty()


def apply_page_layout(doc) -> None:
    changed = False
    for sec in getattr(doc.oxml, "sections", []):
        for page_pr in sec.element.iter(f"{NS_HP}pagePr"):
            page_pr.set("width", str(PAGE_WIDTH))
            page_pr.set("height", str(PAGE_HEIGHT))
            margin = page_pr.find(f"{NS_HP}margin")
            if margin is not None:
                margin.set("left", str(PAGE_MARGIN_LR))
                margin.set("right", str(PAGE_MARGIN_LR))
                margin.set("top", str(PAGE_MARGIN_TOP))
                margin.set("bottom", str(PAGE_MARGIN_BOTTOM))
                margin.set("header", str(PAGE_HEADER_FOOTER))
                margin.set("footer", str(PAGE_HEADER_FOOTER))
                margin.set("gutter", "0")
                changed = True
    if changed:
        for sec in getattr(doc.oxml, "sections", []):
            if hasattr(sec, "mark_dirty"):
                sec.mark_dirty()


def make_char_pr(
    doc,
    *,
    size: int = SIZE_BODY,
    bold: bool = False,
    italic: bool = False,
    sub: bool = False,
    sup: bool = False,
    color: str | None = None,
) -> str | None:
    cache = getattr(doc, "_md_hwpx_char_cache", None)
    if cache is None:
        cache = {}
        setattr(doc, "_md_hwpx_char_cache", cache)
    key = (size, bold, italic, sub, sup, color)
    if key in cache:
        return cache[key]

    hdr, char_props = _char_props(doc)
    if char_props is None or not list(char_props):
        return None

    new_cp = deepcopy(list(char_props)[0])
    new_id = _next_id(char_props)
    new_cp.set("id", new_id)
    new_cp.set("height", str(size))
    if color:
        new_cp.set("textColor", color)

    font_ref = new_cp.find(f"{NS_HH}fontRef")
    if font_ref is not None:
        for lang in ("hangul", "latin", "hanja", "japanese", "other", "symbol", "user"):
            font_ref.set(lang, "0")

    for tag in ("bold", "italic", "subscript", "superscript", "subScript", "supScript", "superScript"):
        for elem in new_cp.findall(f"{NS_HH}{tag}"):
            new_cp.remove(elem)
    if bold:
        etree.SubElement(new_cp, f"{NS_HH}bold")
    if italic:
        etree.SubElement(new_cp, f"{NS_HH}italic")

    if sub or sup:
        rel_sz = new_cp.find(f"{NS_HH}relSz")
        offset = new_cp.find(f"{NS_HH}offset")
        if rel_sz is not None:
            for lang in ("hangul", "latin", "hanja", "japanese", "other", "symbol", "user"):
                rel_sz.set(lang, "70")
        if offset is not None:
            value = "-35" if sup else "35"
            for lang in ("hangul", "latin", "hanja", "japanese", "other", "symbol", "user"):
                offset.set(lang, value)

    char_props.append(new_cp)
    char_props.set("itemCnt", str(int(char_props.get("itemCnt") or 0) + 1))
    hdr.mark_dirty()
    cache[key] = new_id
    return new_id


def make_para_pr(
    doc,
    *,
    align: str = "LEFT",
    indent_left: int = 0,
    line_spacing: int = LINE_SPACING_PERCENT,
    space_after: int = 0,
    space_before: int = 0,
) -> str | None:
    cache = getattr(doc, "_md_hwpx_para_cache", None)
    if cache is None:
        cache = {}
        setattr(doc, "_md_hwpx_para_cache", cache)
    key = (align, indent_left, line_spacing, space_before, space_after)
    if key in cache:
        return cache[key]

    hdr, para_props = _para_props(doc)
    if para_props is None or not list(para_props):
        return None

    new_pp = deepcopy(list(para_props)[0])
    new_id = _next_id(para_props)
    new_pp.set("id", new_id)

    align_elem = new_pp.find(f"{NS_HH}align")
    if align_elem is not None:
        align_elem.set("horizontal", align)

    switch = new_pp.find(f"{NS_HP}switch")
    if switch is not None:
        for branch in switch:
            margin = branch.find(f"{NS_HH}margin")
            if margin is not None:
                left = margin.find(f"{NS_HC}left")
                if left is not None:
                    left.set("value", str(indent_left))
                prev = margin.find(f"{NS_HC}prev")
                if prev is not None:
                    prev.set("value", str(space_before))
                nxt = margin.find(f"{NS_HC}next")
                if nxt is not None:
                    nxt.set("value", str(space_after))
            spacing = branch.find(f"{NS_HH}lineSpacing")
            if spacing is not None:
                spacing.set("value", str(line_spacing))

    para_props.append(new_pp)
    para_props.set("itemCnt", str(int(para_props.get("itemCnt") or 0) + 1))
    hdr.mark_dirty()
    cache[key] = new_id
    return new_id


@dataclass(frozen=True)
class _LatexToken:
    type: str
    value: str


@dataclass(frozen=True)
class _LatexAtom:
    text: str
    keyword: bool = False


class LatexToHwp:
    """Convert common Markdown LaTeX into Hancom equation script.

    Parser structure and conversion policy are adapted from minigu5/latex-to-hwp
    (MIT). The renderer feeds the result directly into HWPX equation objects.
    """

    GREEK = {
        "alpha", "beta", "gamma", "delta", "epsilon", "varepsilon", "zeta", "eta",
        "theta", "vartheta", "iota", "kappa", "lambda", "mu", "nu", "xi", "omicron",
        "pi", "varpi", "rho", "varrho", "sigma", "varsigma", "tau", "upsilon",
        "phi", "varphi", "chi", "psi", "omega",
        "Gamma", "Delta", "Theta", "Lambda", "Xi", "Pi", "Sigma", "Upsilon",
        "Phi", "Psi", "Omega", "Alpha", "Beta", "Epsilon", "Zeta", "Eta", "Iota",
        "Kappa", "Mu", "Nu", "Omicron", "Rho", "Tau", "Chi",
    }
    FUNCTIONS = {
        "sin", "cos", "tan", "cot", "sec", "csc", "sinh", "cosh", "tanh", "coth",
        "ln", "log", "lg", "lim", "Lim", "max", "min", "exp", "Exp", "det", "gcd",
        "mod", "arcsin", "arccos", "arctan", "arg", "deg", "dim", "ker", "hom", "Pr",
    }
    SYMBOLS = {
        "times": "times", "div": "div", "pm": "plusminus", "mp": "minusplus",
        "cdot": "cdot", "le": "leq", "leq": "leq", "ge": "geq", "geq": "geq",
        "ne": "neq", "neq": "neq", "equiv": "equiv", "approx": "approx", "sim": "sim",
        "simeq": "simeq", "cong": "cong", "propto": "propto", "doteq": "doteq",
        "prec": "prec", "succ": "succ", "ll": "<<", "gg": ">>", "in": "in",
        "ni": "owns", "notin": "notin", "subset": "subset", "supset": "supset",
        "subseteq": "subseteq", "supseteq": "supseteq", "cup": "union",
        "cap": "inter", "bigcup": "union", "bigcap": "inter", "sqcap": "sqcap",
        "sqcup": "sqcup", "emptyset": "emptyset", "varnothing": "emptyset",
        "aleph": "aleph", "uplus": "uplus", "oplus": "oplus", "ominus": "ominus",
        "otimes": "otimes", "odot": "odot", "oslash": "oslash", "vee": "vee",
        "lor": "vee", "wedge": "wedge", "land": "wedge", "circ": "circ",
        "bullet": "bullet", "ast": "ast", "star": "star", "infty": "inf",
        "partial": "partial", "forall": "forall", "exists": "exist",
        "therefore": "therefore", "because": "because", "cdots": "cdots",
        "ldots": "ldots", "dots": "ldots", "vdots": "vdots", "ddots": "ddots",
        "angle": "angle", "triangle": "triangle", "dagger": "dagger",
        "ddagger": "ddagger", "lnot": "lnot", "neg": "lnot", "top": "top",
        "bot": "bot", "perp": "bot", "models": "models", "vdash": "vdash",
        "prime": "prime", "nabla": "nabla", "hbar": "hbar",
        "leftarrow": "larrow", "gets": "larrow", "rightarrow": "rarrow",
        "to": "rarrow", "uparrow": "uparrow", "downarrow": "downarrow",
        "leftrightarrow": "lrarrow", "updownarrow": "udarrow", "Leftarrow": "LARROW",
        "Rightarrow": "RARROW", "Uparrow": "UPARROW", "Downarrow": "DOWNARROW",
        "Leftrightarrow": "LRARROW", "mapsto": "mapsto", "nwarrow": "nwarrow",
        "nearrow": "nearrow", "swarrow": "swarrow", "searrow": "searrow",
        "hookleftarrow": "hookleft", "hookrightarrow": "hookright",
    }
    ACCENTS = {
        "hat": "hat", "widehat": "hat", "check": "check", "tilde": "tilde",
        "widetilde": "tilde", "acute": "acute", "grave": "grave", "dot": "dot",
        "ddot": "ddot", "bar": "bar", "overline": "bar", "vec": "vec",
        "underline": "under", "overrightarrow": "dyad",
    }
    SPACING = {",": "`", ":": "~", ";": "~", "!": "", " ": "~", "quad": "~", "qquad": "~~"}
    MATRIX_ENV = {
        "matrix": "matrix", "pmatrix": "pmatrix", "bmatrix": "bmatrix",
        "Bmatrix": "matrix", "vmatrix": "dmatrix", "Vmatrix": "dmatrix",
        "smallmatrix": "matrix",
    }
    WRAP_OPS = {"+", "-", "=", "<", ">"}

    def convert(self, latex: str) -> str:
        if not latex or not latex.strip():
            return ""
        body = self._strip_delimiters(latex)
        tokens = self._tokenize(body)
        pos = {"i": 0}
        return self._cleanup(self._parse_seq(tokens, pos))

    def _tokenize(self, value: str) -> list[_LatexToken]:
        tokens: list[_LatexToken] = []
        i = 0
        while i < len(value):
            char = value[i]
            if char == "\\":
                j = i + 1
                if j < len(value) and value[j].isalpha() and value[j].isascii():
                    while j < len(value) and value[j].isalpha() and value[j].isascii():
                        j += 1
                    tokens.append(_LatexToken("cmd", value[i + 1 : j]))
                    i = j
                else:
                    tokens.append(_LatexToken("cmd", value[j] if j < len(value) else ""))
                    i = j + 1
            elif char in "{}_^&":
                tokens.append(_LatexToken("ctrl", char))
                i += 1
            elif char.isspace():
                tokens.append(_LatexToken("space", " "))
                i += 1
            elif char.isdigit():
                j = i
                while j < len(value) and (value[j].isdigit() or value[j] == "."):
                    j += 1
                tokens.append(_LatexToken("char", value[i:j]))
                i = j
            elif not char.isascii():
                j = i
                while j < len(value) and not value[j].isascii():
                    j += 1
                tokens.append(_LatexToken("text", value[i:j]))
                i = j
            else:
                tokens.append(_LatexToken("char", char))
                i += 1
        return tokens

    def _parse_seq(self, tokens: list[_LatexToken], pos: dict[str, int], stop=None) -> str:
        parts: list[str] = []
        while pos["i"] < len(tokens):
            token = tokens[pos["i"]]
            if token.type == "ctrl" and token.value == "}":
                break
            if stop and stop(token):
                break
            atom = self._parse_atom(tokens, pos)
            if atom is None:
                continue
            text = self._attach_scripts(atom.text, tokens, pos)
            if text:
                parts.append(text)
        return " ".join(parts)

    def _attach_scripts(self, text: str, tokens: list[_LatexToken], pos: dict[str, int]) -> str:
        while pos["i"] < len(tokens):
            token = tokens[pos["i"]]
            if token.type == "ctrl" and token.value in {"_", "^"}:
                pos["i"] += 1
                text += f" {token.value}{{{self._read_arg(tokens, pos)}}}"
            else:
                break
        return text

    def _read_arg(self, tokens: list[_LatexToken], pos: dict[str, int]) -> str:
        self._skip_spaces(tokens, pos)
        token = self._peek(tokens, pos)
        if token is None:
            return ""
        if token.type == "ctrl" and token.value == "{":
            pos["i"] += 1
            inner = self._parse_seq(tokens, pos)
            close = self._peek(tokens, pos)
            if close and close.type == "ctrl" and close.value == "}":
                pos["i"] += 1
            return inner
        atom = self._parse_atom(tokens, pos)
        return "" if atom is None else atom.text

    def _read_raw_name(self, tokens: list[_LatexToken], pos: dict[str, int]) -> str:
        self._skip_spaces(tokens, pos)
        token = self._peek(tokens, pos)
        if token is None or token.type != "ctrl" or token.value != "{":
            return ""
        pos["i"] += 1
        name = []
        while pos["i"] < len(tokens):
            token = tokens[pos["i"]]
            if token.type == "ctrl" and token.value == "}":
                pos["i"] += 1
                break
            if token.type in {"char", "cmd", "text"}:
                name.append(token.value)
            pos["i"] += 1
        return "".join(name)

    def _read_delim(self, tokens: list[_LatexToken], pos: dict[str, int]) -> str:
        self._skip_spaces(tokens, pos)
        token = self._peek(tokens, pos)
        if token is None:
            return ""
        pos["i"] += 1
        if token.type in {"char", "text"}:
            return "" if token.value == "." else token.value
        if token.type == "cmd":
            mapping = {
                "{": "{", "}": "}", "lbrace": "{", "rbrace": "}", "langle": "<",
                "rangle": ">", "lfloor": "[", "rfloor": "]", "lceil": "[",
                "rceil": "]", "vert": "|", "Vert": "VERT", "lvert": "|",
                "rvert": "|", "lVert": "VERT", "rVert": "VERT",
            }
            return mapping.get(token.value, token.value)
        return ""

    def _parse_atom(self, tokens: list[_LatexToken], pos: dict[str, int]) -> _LatexAtom | None:
        token = self._peek(tokens, pos)
        if token is None:
            return None
        if token.type == "space":
            pos["i"] += 1
            return None
        if token.type == "ctrl":
            if token.value == "{":
                pos["i"] += 1
                inner = self._parse_seq(tokens, pos)
                close = self._peek(tokens, pos)
                if close and close.type == "ctrl" and close.value == "}":
                    pos["i"] += 1
                return _LatexAtom(f"{{{inner}}}")
            if token.value == "}":
                pos["i"] += 1
                return None
            if token.value == "&":
                pos["i"] += 1
                return _LatexAtom("&")
            pos["i"] += 1
            return _LatexAtom(token.value)
        if token.type == "char":
            pos["i"] += 1
            return _LatexAtom(f"`{token.value}`" if token.value in self.WRAP_OPS else token.value)
        if token.type == "text":
            pos["i"] += 1
            return _LatexAtom(f'"{token.value}"')
        pos["i"] += 1
        return self._convert_cmd(token.value, tokens, pos)

    def _convert_cmd(self, name: str, tokens: list[_LatexToken], pos: dict[str, int]) -> _LatexAtom | None:
        if name == "\\":
            return _LatexAtom("#")
        if name in self.SPACING:
            return _LatexAtom(self.SPACING[name])
        if name in {"frac", "dfrac", "tfrac", "cfrac", "fras"}:
            return _LatexAtom(f"{{{self._read_arg(tokens, pos)}}} over {{{self._read_arg(tokens, pos)}}}")
        if name == "substack":
            content = self._read_arg(tokens, pos)
            if content.startswith("{") and content.endswith("}"):
                content = content[1:-1]
            return _LatexAtom(f"matrix{{{content}}}")
        if name == "overset":
            top = self._read_arg(tokens, pos)
            base = self._read_arg(tokens, pos)
            if top.strip() == "!" and base.strip() in {"`=`", "="}:
                return _LatexAtom("!=")
            return _LatexAtom(f"{{{top}}} atop {{{base}}}")
        if name == "underset":
            bottom = self._read_arg(tokens, pos)
            base = self._read_arg(tokens, pos)
            if re.match(r"^(lim|Lim|sum|prod|int|max|min)$", base.strip()):
                return _LatexAtom(f"{base} _{{{bottom}}}")
            return _LatexAtom(f"{{{base}}} atop {{{bottom}}}")
        if name in {"binom", "dbinom", "tbinom"}:
            return _LatexAtom(f"{{{self._read_arg(tokens, pos)}}} CHOOSE {{{self._read_arg(tokens, pos)}}}")
        if name == "sqrt":
            return self._convert_sqrt(tokens, pos)
        if name == "left":
            return _LatexAtom("LEFT" + self._read_delim(tokens, pos))
        if name == "right":
            return _LatexAtom("RIGHT" + self._read_delim(tokens, pos))
        if name in {"bigl", "bigr", "Bigl", "Bigr", "biggl", "biggr", "Biggl", "Biggr"}:
            return _LatexAtom(self._read_delim(tokens, pos))
        if name == "begin":
            return self._parse_environment(tokens, pos)
        if name == "end":
            self._read_raw_name(tokens, pos)
            return None
        if name in self.ACCENTS:
            return _LatexAtom(f"{self.ACCENTS[name]} {{{self._read_arg(tokens, pos)}}}")
        if name in {"mathrm", "text", "textrm", "operatorname"}:
            return _LatexAtom(self._read_arg(tokens, pos), keyword=True)
        if name in {"mathbf", "boldsymbol", "bold", "textbf"}:
            return _LatexAtom("bold " + self._read_arg(tokens, pos), keyword=True)
        if name in {"not", "over", "atop"}:
            return _LatexAtom(name, keyword=True)
        if name in self.FUNCTIONS or name in self.GREEK:
            return _LatexAtom(name, keyword=True)
        if name in self.SYMBOLS:
            return _LatexAtom(self.SYMBOLS[name], keyword=True)
        return _LatexAtom(name, keyword=True)

    def _convert_sqrt(self, tokens: list[_LatexToken], pos: dict[str, int]) -> _LatexAtom:
        self._skip_spaces(tokens, pos)
        nth = None
        token = self._peek(tokens, pos)
        if token and token.type == "char" and token.value == "[":
            pos["i"] += 1
            nth = self._parse_seq(tokens, pos, lambda tk: tk.type == "char" and tk.value == "]")
            close = self._peek(tokens, pos)
            if close and close.type == "char" and close.value == "]":
                pos["i"] += 1
        rad = self._read_arg(tokens, pos)
        return _LatexAtom(f"^{{{nth}}} sqrt {{{rad}}}" if nth else f"sqrt {{{rad}}}")

    def _parse_environment(self, tokens: list[_LatexToken], pos: dict[str, int]) -> _LatexAtom:
        env = self._read_raw_name(tokens, pos)
        if env == "array":
            self._read_arg(tokens, pos)
        content = self._parse_seq(tokens, pos, lambda token: token.type == "cmd" and token.value == "end")
        token = self._peek(tokens, pos)
        if token and token.type == "cmd" and token.value == "end":
            pos["i"] += 1
            self._read_raw_name(tokens, pos)
        if env in self.MATRIX_ENV:
            return _LatexAtom(f"{self.MATRIX_ENV[env]}{{ {content} }}")
        if env == "cases":
            return _LatexAtom(f"cases{{ {content} }}")
        return _LatexAtom(content)

    def _strip_delimiters(self, value: str) -> str:
        value = value.strip()
        for marker in ("$$", "$", r"\[", r"\]", r"\(", r"\)"):
            value = value.replace(marker, "")
        return value.strip()

    def _cleanup(self, value: str) -> str:
        return re.sub(r"[ \t]+", " ", value).strip()

    def _peek(self, tokens: list[_LatexToken], pos: dict[str, int]) -> _LatexToken | None:
        return tokens[pos["i"]] if pos["i"] < len(tokens) else None

    def _skip_spaces(self, tokens: list[_LatexToken], pos: dict[str, int]) -> None:
        while pos["i"] < len(tokens) and tokens[pos["i"]].type == "space":
            pos["i"] += 1


def read_balanced(text: str, start: int, opener: str = "{", closer: str = "}") -> tuple[str, int] | None:
    if start >= len(text) or text[start] != opener:
        return None
    depth = 0
    i = start
    while i < len(text):
        if text[i] == "\\":
            i += 2
            continue
        if text[i] == opener:
            depth += 1
        elif text[i] == closer:
            depth -= 1
            if depth == 0:
                return text[start + 1 : i], i + 1
        i += 1
    return None


def read_equation_placeholder(text: str, start: int) -> tuple[int, str, str] | None:
    prefixes = (
        ("{{EQN-LATEX:", "EQN-LATEX"),
        ("{{EQ-LATEX:", "EQ-LATEX"),
        ("{{EQN:", "EQN"),
        ("{{EQ:", "EQ"),
    )
    found = next(((prefix, kind) for prefix, kind in prefixes if text.startswith(prefix, start)), None)
    if found is None:
        return None
    prefix, kind = found
    body_start = start + len(prefix)
    depth = 0
    i = body_start
    while i < len(text):
        if text[i] == "\\":
            i += 2
            continue
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            if depth == 0 and i + 1 < len(text) and text[i + 1] == "}":
                return i + 2, kind, text[body_start:i]
            if depth > 0:
                depth -= 1
        i += 1
    return None


def equation_script(kind: str, body: str) -> str:
    body = body.strip()
    if kind.endswith("-LATEX"):
        return LatexToHwp().convert(body)
    return body


def normalize_inline_markdown(text: str) -> str:
    text = re.sub(r"!\[([^\]]*)\]\(([^)]+)\)", r"[그림: \1] \2", text)
    text = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r"\1 (\2)", text)
    return text


def parse_inline(text: str, *, bold: bool = False, italic: bool = False) -> list[InlineSegment]:
    text = normalize_inline_markdown(clean_text(text))
    out: list[InlineSegment] = []
    plain: list[str] = []

    def push(value: str, **style) -> None:
        if not value:
            return
        seg = InlineSegment(
            text=value,
            bold=style.get("bold", bold),
            italic=style.get("italic", italic),
            code=style.get("code", False),
            sub=style.get("sub", False),
            sup=style.get("sup", False),
        )
        if (
            out
            and not out[-1].equation_script
            and out[-1].bold == seg.bold
            and out[-1].italic == seg.italic
            and out[-1].code == seg.code
            and out[-1].sub == seg.sub
            and out[-1].sup == seg.sup
        ):
            out[-1].text += seg.text
        else:
            out.append(seg)

    def flush() -> None:
        if plain:
            push("".join(plain))
            plain.clear()

    i = 0
    while i < len(text):
        eq = read_equation_placeholder(text, i)
        if eq is not None:
            flush()
            end, kind, body = eq
            out.append(
                InlineSegment(
                    equation_script=equation_script(kind, body),
                    numbered_equation=kind.startswith("EQN"),
                )
            )
            i = end
            continue

        if text.startswith("**", i):
            end = text.find("**", i + 2)
            if end > i + 2:
                flush()
                out.extend(parse_inline(text[i + 2 : end], bold=True, italic=italic))
                i = end + 2
                continue

        if text[i] == "*" and not text.startswith("**", i):
            end = text.find("*", i + 1)
            if end > i + 1:
                flush()
                out.extend(parse_inline(text[i + 1 : end], bold=bold, italic=True))
                i = end + 1
                continue

        if text[i] == "`":
            end = text.find("`", i + 1)
            if end > i + 1:
                flush()
                push(text[i + 1 : end], code=True)
                i = end + 1
                continue

        if text.startswith("_{", i) or text.startswith("^{", i):
            body = read_balanced(text, i + 1)
            if body is not None:
                flush()
                value, end = body
                push(value, sub=text[i] == "_", sup=text[i] == "^")
                i = end
                continue

        if text[i] == "\\" and i + 1 < len(text):
            plain.append(text[i + 1])
            i += 2
            continue

        plain.append(text[i])
        i += 1

    flush()
    return out


def table_split(line: str) -> list[str]:
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|"):
        stripped = stripped[:-1]
    return [cell.replace(r"\|", "|").strip() for cell in re.split(r"(?<!\\)\|", stripped)]


def is_table_delimiter(line: str) -> bool:
    cells = table_split(line)
    return bool(cells) and all(re.fullmatch(r":?-{3,}:?", cell.strip()) for cell in cells)


def is_table_start(lines: list[str], index: int) -> bool:
    return (
        index + 1 < len(lines)
        and "|" in lines[index]
        and "|" in lines[index + 1]
        and is_table_delimiter(lines[index + 1])
    )


def is_list_line(line: str) -> re.Match[str] | None:
    return re.match(r"^(\s*)([-+*]|\d+[.)])\s+(.+)$", line)


def is_special_start(lines: list[str], index: int) -> bool:
    stripped = lines[index].strip()
    return (
        not stripped
        or re.match(r"^#{1,6}\s+", stripped) is not None
        or stripped.startswith(("```", "~~~"))
        or is_table_start(lines, index)
        or is_list_line(lines[index]) is not None
        or stripped.startswith(">")
        or re.fullmatch(r"[-*_]{3,}", stripped) is not None
    )


def parse_markdown(markdown: str) -> list[Block]:
    lines = clean_text(markdown).split("\n")
    blocks: list[Block] = []
    i = 0
    while i < len(lines):
        stripped = lines[i].strip()
        if not stripped:
            i += 1
            continue

        fence = re.match(r"^(```|~~~)", stripped)
        if fence:
            marker = fence.group(1)
            i += 1
            code_lines = []
            while i < len(lines) and not lines[i].strip().startswith(marker):
                code_lines.append(lines[i])
                i += 1
            if i < len(lines):
                i += 1
            blocks.append(Block("code", text="\n".join(code_lines)))
            continue

        heading = re.match(r"^(#{1,6})\s+(.+)$", stripped)
        if heading:
            blocks.append(Block("heading", level=len(heading.group(1)), text=heading.group(2).strip()))
            i += 1
            continue

        if re.fullmatch(r"[-*_]{3,}", stripped):
            blocks.append(Block("hr"))
            i += 1
            continue

        if is_table_start(lines, i):
            rows = [table_split(lines[i])]
            i += 2
            while i < len(lines) and lines[i].strip() and "|" in lines[i]:
                rows.append(table_split(lines[i]))
                i += 1
            width = max(len(row) for row in rows)
            blocks.append(Block("table", rows=[row + [""] * (width - len(row)) for row in rows]))
            continue

        list_match = is_list_line(lines[i])
        if list_match:
            ordered = bool(re.match(r"\d", list_match.group(2)))
            items: list[tuple[int, str]] = []
            while i < len(lines):
                match = is_list_line(lines[i])
                if not match:
                    break
                depth = min(len(match.group(1).replace("\t", "    ")) // 2, 6)
                text = match.group(3).strip()
                i += 1
                continuation: list[str] = []
                while i < len(lines) and lines[i].startswith("    ") and not is_list_line(lines[i]):
                    continuation.append(lines[i].strip())
                    i += 1
                if continuation:
                    text = " ".join([text, *continuation])
                items.append((depth, text))
                if i >= len(lines) or not lines[i].strip():
                    break
            blocks.append(Block("list", ordered=ordered, items=items))
            continue

        if stripped.startswith(">"):
            quote_lines = []
            while i < len(lines) and lines[i].strip().startswith(">"):
                quote_lines.append(re.sub(r"^\s*>\s?", "", lines[i]))
                i += 1
            blocks.append(Block("quote", text=" ".join(line.strip() for line in quote_lines if line.strip())))
            continue

        para_lines = [stripped]
        i += 1
        while i < len(lines) and not is_special_start(lines, i):
            para_lines.append(lines[i].strip())
            i += 1
        blocks.append(Block("paragraph", text=" ".join(part for part in para_lines if part)))

    return blocks


def make_equation_element(paragraph, script: str):
    eq_id = str(uuid.uuid4().int % 2147483647 or 1)
    equation = paragraph.element.makeelement(
        f"{NS_HP}equation",
        {
            "id": eq_id,
            "type": "0",
            "textColor": "#000000",
            "baseUnit": "1000",
            "letterSpacing": "0",
            "lineThickness": "100",
            "baseLine": "0",
        },
    )
    etree.SubElement(
        equation,
        f"{NS_HP}sz",
        {
            "width": "0",
            "height": "0",
            "widthRelTo": "ABS",
            "heightRelTo": "ABS",
        },
    )
    etree.SubElement(
        equation,
        f"{NS_HP}pos",
        {
            "treatAsChar": "1",
            "affectLSpacing": "0",
            "flowWithText": "0",
            "allowOverlap": "0",
            "holdAnchorAndSO": "0",
            "rgroupWithPrevCtrl": "0",
            "vertRelTo": "PARA",
            "horzRelTo": "PARA",
            "vertAlign": "TOP",
            "horzAlign": "LEFT",
            "vertOffset": "0",
            "horzOffset": "0",
        },
    )
    script_elem = etree.SubElement(equation, f"{NS_HP}script")
    script_elem.text = script.strip()
    return equation


def add_equation_run(paragraph, script: str, char_pr_id: str | None) -> None:
    run = paragraph.element.makeelement(f"{NS_HP}run", {"charPrIDRef": str(char_pr_id or "0")})
    run.append(make_equation_element(paragraph, script))
    paragraph.element.append(run)
    paragraph.section.mark_dirty()


def add_segments(paragraph, doc, segments: list[InlineSegment], *, size: int, numbering: EquationNumbering) -> None:
    for seg in segments:
        char_pr = make_char_pr(
            doc,
            size=SIZE_SMALL if seg.code else size,
            bold=seg.bold,
            italic=seg.italic,
            sub=seg.sub,
            sup=seg.sup,
            color="#555555" if seg.code else None,
        )
        if seg.equation_script:
            add_equation_run(paragraph, seg.equation_script, char_pr)
            if seg.numbered_equation:
                paragraph.add_run(f" ({numbering.take()})", char_pr_id_ref=char_pr)
        else:
            paragraph.add_run(seg.text, char_pr_id_ref=char_pr)


def add_rich_paragraph(
    doc,
    text: str,
    *,
    size: int = SIZE_BODY,
    bold: bool = False,
    italic: bool = False,
    indent_left: int = 0,
    align: str = "LEFT",
    space_before: int = 0,
    space_after: int = 0,
    numbering: EquationNumbering,
):
    para_pr = make_para_pr(
        doc,
        align=align,
        indent_left=indent_left,
        space_before=space_before,
        space_after=space_after,
    )
    if len(doc.paragraphs) == 1 and not doc.paragraphs[0].text.strip():
        paragraph = doc.paragraphs[0]
        paragraph.clear_text()
        if para_pr is not None:
            paragraph.element.set("paraPrIDRef", str(para_pr))
    else:
        paragraph = doc.add_paragraph("", para_pr_id_ref=para_pr, include_run=False)
    add_segments(paragraph, doc, parse_inline(text, bold=bold, italic=italic), size=size, numbering=numbering)
    return paragraph


def set_cell_rich_text(doc, cell, text: str, *, header: bool, numbering: EquationNumbering) -> None:
    paragraphs = cell.paragraphs
    paragraph = paragraphs[0] if paragraphs else cell.add_paragraph("")
    paragraph.clear_text()
    add_segments(paragraph, doc, parse_inline(text, bold=header), size=SIZE_SMALL, numbering=numbering)


def render_blocks(doc, blocks: list[Block], title: str) -> None:
    numbering = EquationNumbering()
    has_h1 = bool(blocks and blocks[0].kind == "heading" and blocks[0].level == 1)
    if title and not has_h1:
        add_rich_paragraph(doc, title, size=SIZE_TITLE, bold=True, align="CENTER", space_after=400, numbering=numbering)
        doc.add_paragraph("")

    for block in blocks:
        if block.kind == "heading":
            level = max(1, min(block.level, 6))
            size = {1: SIZE_H1, 2: SIZE_H2, 3: SIZE_H3}.get(level, SIZE_BODY)
            add_rich_paragraph(
                doc,
                block.text,
                size=size,
                bold=True,
                space_before=250 if level <= 2 else 120,
                space_after=120,
                numbering=numbering,
            )
        elif block.kind == "paragraph":
            add_rich_paragraph(doc, block.text, space_after=80, numbering=numbering)
        elif block.kind == "quote":
            add_rich_paragraph(
                doc,
                "“" + block.text + "”",
                italic=True,
                indent_left=INDENT_UNIT,
                space_after=80,
                numbering=numbering,
            )
        elif block.kind == "code":
            for line in block.text.split("\n") or [""]:
                add_rich_paragraph(
                    doc,
                    line or " ",
                    size=SIZE_SMALL,
                    indent_left=INDENT_UNIT,
                    space_after=20,
                    numbering=numbering,
                )
        elif block.kind == "list" and block.items:
            counter = 1
            for depth, item_text in block.items:
                prefix = f"{counter}. " if block.ordered else "- "
                if block.ordered:
                    counter += 1
                add_rich_paragraph(
                    doc,
                    prefix + item_text,
                    indent_left=depth * INDENT_UNIT,
                    space_after=50,
                    numbering=numbering,
                )
        elif block.kind == "table" and block.rows:
            row_count = len(block.rows)
            col_count = max(1, max(len(row) for row in block.rows))
            table = doc.add_table(row_count, col_count, width=TABLE_WIDTH)
            for r, row in enumerate(block.rows):
                for c in range(col_count):
                    set_cell_rich_text(
                        doc,
                        table.cell(r, c),
                        row[c] if c < len(row) else "",
                        header=r == 0,
                        numbering=numbering,
                    )
            doc.add_paragraph("")
        elif block.kind == "hr":
            add_rich_paragraph(doc, "-" * 24, align="CENTER", space_after=100, numbering=numbering)


def validate_hwpx(path: Path) -> list[str]:
    issues: list[str] = []
    try:
        with zipfile.ZipFile(path, "r") as zf:
            bad = zf.testzip()
            if bad:
                issues.append(f"ZIP CRC 오류: {bad}")
            names = zf.namelist()
            if not names or names[0] != "mimetype":
                issues.append("mimetype 항목이 ZIP 첫 항목이 아닙니다.")
            if "mimetype" not in names:
                issues.append("mimetype 항목이 없습니다.")
            elif zf.read("mimetype") != b"application/hwp+zip":
                issues.append("mimetype 값이 application/hwp+zip이 아닙니다.")
            sections = [name for name in names if name.startswith("Contents/section") and name.endswith(".xml")]
            if not sections:
                issues.append("본문 Contents/section*.xml 파일이 없습니다.")
            for name in names:
                if name.endswith(".xml"):
                    try:
                        root = etree.fromstring(zf.read(name))
                    except etree.XMLSyntaxError as exc:
                        issues.append(f"{name}: XML 파싱 오류: {exc}")
                        continue
                    if name.startswith("Contents/section"):
                        if b"{{EQ" in zf.read(name):
                            issues.append(f"{name}: 해결되지 않은 수식 마커가 있습니다.")
                        for script in root.findall(f".//{{{HP_NS}}}script"):
                            if not (script.text or "").strip():
                                issues.append(f"{name}: 빈 수식 스크립트가 있습니다.")
    except zipfile.BadZipFile:
        return ["HWPX ZIP 패키지가 아닙니다."]
    return issues


def render_hwpx(markdown: str, output: Path, *, title: str = "", font_face: str = DEFAULT_FONT_FACE) -> Path:
    markdown = clean_text(markdown)
    blocks = parse_markdown(markdown)
    if not title:
        for block in blocks:
            if block.kind == "heading":
                title = block.text
                break
    title = title or "Markdown 문서"

    doc = HwpxDocument.new()
    apply_default_font(doc, normalize_font_face(font_face))
    apply_page_layout(doc)
    render_blocks(doc, blocks, title)

    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="md_hwpx_") as tmp_dir:
        tmp_path = Path(tmp_dir) / "out.hwpx"
        doc.save_to_path(tmp_path)
        issues = validate_hwpx(tmp_path)
        if issues:
            raise RuntimeError("HWPX 검증 실패:\n" + "\n".join(f"- {issue}" for issue in issues))
        output.write_bytes(tmp_path.read_bytes())
    return output


def render_hwpx_bytes(markdown: str, *, title: str = "", font_face: str = DEFAULT_FONT_FACE) -> bytes:
    with tempfile.TemporaryDirectory(prefix="md_hwpx_bytes_") as tmp_dir:
        path = render_hwpx(markdown, Path(tmp_dir) / "out.hwpx", title=title, font_face=font_face)
        return path.read_bytes()
