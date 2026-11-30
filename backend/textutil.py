"""Text helpers: input normalisation, code/command protection, output cleanup."""
from __future__ import annotations

import html
import re
import unicodedata

_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f\u200b-\u200f\u2028\u2029\u202a-\u202e\u2066-\u2069\ufeff]")
_WS = re.compile(r"\s+")
# Only strip known HTML / WebVTT tags so C++ generics like vector<int> survive.
_TAG = re.compile(
    r"</?(?:c|i|b|u|v|lang|ruby|rt|br|span|font|div|p|a|em|strong|small|sub|sup|script|"
    r"style|img|iframe|svg|object|embed|link|meta|base|form|input|button|video|audio|"
    r"source|track|math|template|noscript|html|head|body|title|textarea|select|option|"
    r"details|summary|marquee)(?:[\s.][^<>]{0,300})?/?>"
    r"|<\d{2}:\d{2}(?::\d{2})?\.\d{3}>",
    re.I,
)
_LETTER = re.compile(r"[^\W\d_]", re.UNICODE)


def normalize_text(text: str) -> str:
    """Canonical form used for caching and prompting.

    Removes control / bidi-override characters, VTT/HTML markup, decodes HTML
    entities and collapses whitespace. Case is preserved because it matters
    for code identifiers.
    """
    if not text:
        return ""
    t = unicodedata.normalize("NFC", text)
    t = _TAG.sub(" ", t)
    t = html.unescape(t)
    t = _CONTROL.sub(" ", t)
    t = _WS.sub(" ", t).strip()
    return t


def has_letters(text: str) -> bool:
    return bool(_LETTER.search(text))


# --------------------------------------------------------------------------
# Protected tokens: things that must appear verbatim in the translation.
# --------------------------------------------------------------------------
_FILE_EXT = (
    r"py|pyc|ipynb|cpp|cc|cxx|hpp|hh|h|c|js|ts|json|ya?ml|xml|launch|urdf|xacro|sdf|"
    r"txt|md|sh|bash|zsh|cmake|toml|ini|cfg|conf|msg|srv|action|csv|rviz|world|stl|dae|"
    r"so|deb|whl|onnx|pt|pth|h5|png|jpe?g|mp4|ino|rs|go|java|html|css|lock|env"
)
_PROTECT_PATTERNS = [
    re.compile(r"`[^`]{1,120}`"),                                   # `code`
    re.compile(r"https?://[^\s<>\"']+[^\s<>\"'.,;:!?)]"),           # URLs
    re.compile(r"\bros2\s+(?:run|launch)\s+[a-z][\w\-]*(?:\s+[\w\-]*[_.][\w.\-]*)?"),  # ros2 run pkg exe
    re.compile(r"(?<![\w/<‹])(?:~|\.{1,2})?/(?:[\w.\-~]+/)*[\w.\-~]+/?"),  # /abs, ~/home, ./rel paths
    re.compile(r"\b[\w\-]+(?:\.[\w\-]+)*(?:/[\w.\-]+)+/?"),             # relative paths src/pkg
    re.compile(r"(?<![\w])[A-Za-z]:\\[\w.\\\-]+"),                    # windows paths
    re.compile(r"(?<![\w.\-])\.?[\w\-]+\.(?:" + _FILE_EXT + r")\b"),   # file names
    re.compile(r"\b\w+(?:::\w+)+\b"),                                  # C++ scopes std::vector
    re.compile(r"\b[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)+(?:\(\))?"),        # obj.method / obj.method()
    re.compile(r"\b[A-Za-z_]\w*\(\)"),                                 # func()
    re.compile(r"\b[A-Za-z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)+\b"),       # snake_case / UPPER_SNAKE
    re.compile(r"\b_+[A-Za-z]\w*\b"),                                  # _private / __init__
    re.compile(r"\b[a-z]+[0-9]*[A-Z][A-Za-z0-9]*\b"),                # camelCase / rclcpp-like mixed
    re.compile(r"\b[A-Z][a-z0-9]+[A-Z][A-Za-z0-9]*\b"),              # PascalCase w/ 2+ humps
    re.compile(r"(?<![\w-])--?[A-Za-z][\w-]*(?:=[\w./-]+)?"),         # CLI flags
    re.compile(
        r"\b(?:ros2|colcon|rosdep|catkin_make|catkin|roslaunch|rosrun|git|pip3?|apt(?:-get)?|"
        r"docker|npm|cmake|sudo|chmod|chown|mkdir|ls|cd|cat|nano|vim|ssh|scp|conda)"
        r"(?:\s+(?:run|launch|topic|node|service|param|pkg|interface|bag|action|doctor|"
        r"daemon|echo|list|info|pub|call|hz|build|test|install|update|upgrade|clone|commit|"
        r"push|pull|checkout|init|create|exec|ps|images|remove|show|-[\w-]+|"
        r"[\w./~-]*[_/.~-][\w./~-]*))+"
    ),                                                                 # shell commands
]
_ABBREVIATIONS = {"e.g", "i.e", "etc", "vs", "a.m", "p.m", "U.S", "U.K"}
_PATH_NOISE = re.compile(r"^/?[A-Za-z]{1,12}/[A-Za-z]{1,12}$")  # "and/or", "input/output"


def protected_tokens(text: str, limit: int = 20) -> list[str]:
    """Return code-like substrings that must survive translation verbatim."""
    found: list[tuple[int, int, str]] = []
    for pat in _PROTECT_PATTERNS:
        for m in pat.finditer(text):
            raw = m.group(0)
            tok = raw.strip().rstrip(".,;:!?")
            if len(tok) < 2 or tok in _ABBREVIATIONS:
                continue
            if _PATH_NOISE.match(tok) and not tok.startswith("/"):
                continue  # natural-language slashes like "and/or"
            found.append((m.start(), m.start() + len(tok), tok))
    # Drop tokens contained in a longer token (keep the longest spans).
    found.sort(key=lambda x: (x[0], -(x[1] - x[0])))
    result: list[str] = []
    last_end = -1
    for start, end, tok in found:
        if start >= last_end:
            result.append(tok)
            last_end = end
        elif end > last_end:  # partial overlap: extend nothing, skip
            continue
    seen: set[str] = set()
    uniq = [t for t in result if not (t in seen or seen.add(t))]
    return uniq[:limit]


def missing_tokens(tokens: list[str], output: str) -> list[str]:
    return [t for t in tokens if t.strip("`") not in output]


# --------------------------------------------------------------------------
# Output cleanup
# --------------------------------------------------------------------------
_THINK = re.compile(r"<think>.*?</think>", re.S | re.I)
_THINK_OPEN = re.compile(r"</?think>", re.I)
_NO_THINK = re.compile(r"\s*/(?:no_)?think\b", re.I)
_ENVELOPE = re.compile(r"</?(?:subtitle|context|following|glossary|keep|items|note)\b[^>]*>", re.I)
_PREFIX = re.compile(r"^\s*(?:Türkçe(?: çeviri)?|Çeviri|Translation|Turkish(?: translation)?|TR)\s*[:：-]\s*", re.I)
_NOTE_LINE = re.compile(r"^\s*(?:\(|\[|\*|Not:|Note:|Açıklama:|Explanation:)", re.I)
_QUOTES = [('"', '"'), ("“", "”"), ("«", "»"), ("'", "'"), ("„", "“")]


def neutralize_envelope(text: str) -> str:
    """Stop data from closing/opening the prompt's XML-ish envelope tags."""
    return re.sub(r"<(/?)(subtitle|context|following|glossary|keep|items|note)", r"‹\1\2", text, flags=re.I)


def clean_output(out: str, source: str) -> str:
    t = _THINK.sub(" ", out)
    t = _THINK_OPEN.sub(" ", t)
    t = _ENVELOPE.sub(" ", t)
    t = _NO_THINK.sub("", t)
    lines = [ln.strip() for ln in t.splitlines() if ln.strip()]
    if "\n" not in source and len(lines) > 1:
        # Drop trailing notes the model sometimes appends on new lines.
        kept = [lines[0]] + [ln for ln in lines[1:] if not _NOTE_LINE.match(ln)]
        t = " ".join(kept)
    else:
        t = " ".join(lines)
    t = _PREFIX.sub("", t)
    t = _WS.sub(" ", t).strip()
    for left, right in _QUOTES:
        if len(t) >= 2 and t.startswith(left) and t.endswith(right) and not (
            source.startswith(left) and source.endswith(right)
        ):
            t = t[len(left):-len(right)].strip()
            break
    return t


_EN_COMMON = re.compile(
    r"\b(?:the|and|is|are|we|you|this|that|to|of|in|it|what|with|for|going|let's|will|can|have)\b",
    re.I,
)


def looks_untranslated(source: str, output: str) -> bool:
    """True when the output is (almost) the English source unchanged."""
    if len(source) < 12:
        return False
    if output.strip().lower() == source.strip().lower():
        return len(_EN_COMMON.findall(source)) >= 2
    hits = len(_EN_COMMON.findall(output))
    words = max(1, len(output.split()))
    return hits >= 3 and hits / words > 0.25


def suspicious_length(source: str, output: str) -> bool:
    return len(output) > 3 * len(source) + 60


_TR_CHARS = re.compile(r"[çğışöüÇĞİŞÖÜ]")
_TR_WORDS = re.compile(
    r"(?:^|\s)(?:ve|bir|bu|için|ile|da|de|çok|şimdi|olarak|gibi|daha|ama|değil|nasıl|burada|şu|yani|kadar|sonra|önce|olan|var|yok)(?=\s|[.,!?]|$)",
    re.I,
)


def detect_language(text: str) -> str:
    """Cheap source-language guess: 'tr', 'en' or 'other'.

    Mirrors the extension's heuristic. Only 'tr' changes behaviour (a Turkish
    caption track must not be "translated" into Turkish again).
    """
    if not text or len(text) < 8:
        return "en"
    tr_words = len(_TR_WORDS.findall(text))
    tr_chars = len(_TR_CHARS.findall(text))
    en_words = len(_EN_COMMON.findall(text))
    if tr_words + min(tr_chars, 3) >= 3 and tr_words + tr_chars > en_words * 2:
        return "tr"
    letters = [w for w in text.split() if any(ch.isalpha() for ch in w)]
    ascii_words = [w for w in letters if w.isascii()]
    if letters and len(ascii_words) / len(letters) < 0.7:
        return "other"
    return "en"
