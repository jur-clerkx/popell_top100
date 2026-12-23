import re
import unicodedata

_TRAILING_SUFFIX_RE = re.compile(
    r"(?:\s*\(([^()]*)\)|\s*\[([^\[\]]*)\]|\s+[-–—]\s+([^-–—]+))\s*$"
)

_EDITION_KEYWORDS_RE = re.compile(
    r"\b(?:"
    r"remaster(?:ed)?|deluxe|edition|version|single|album|"
    r"radio\s+edit|edit|mono|stereo|anniversary|bonus|"
    r"explicit|clean|original(?:\s+mix)?|extended|"
    r"re-?recorded|reissue|digital|featuring|"
    r"(?:19|20)\d{2}"
    r")\b|\b(?:feat|ft)(?:\.|\b)",
    re.IGNORECASE,
)

_VARIANT_KEYWORDS_RE = re.compile(
    r"\b(?:"
    r"live|acoustic|remix|unplugged|cover|karaoke|"
    r"instrumental|demo|medley|mashup|uptempo|dub|"
    r"club\s+mix|vip"
    r")\b",
    re.IGNORECASE,
)


def normalize_text(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    ascii_folded = "".join(
        ch for ch in decomposed if not unicodedata.combining(ch)
    )
    lowered = ascii_folded.lower()
    lowered = lowered.replace("\u2018", "'").replace("\u2019", "'")
    lowered = lowered.replace("`", "'")
    lowered = lowered.replace("\u2013", "-").replace("\u2014", "-")
    lowered = lowered.replace("'", "").replace("/", "")
    lowered = lowered.replace("&", " and ")
    lowered = re.sub(r"[^a-z0-9\s]", " ", lowered)
    return re.sub(r"\s+", " ", lowered).strip()


def parse_title_variants(
    title: str,
) -> tuple[str, str, str, frozenset[str]]:
    raw_title = normalize_text(title)
    remaining = title.strip()
    kept_variant_segments: list[str] = []
    variant_tags: set[str] = set()

    while True:
        match = _TRAILING_SUFFIX_RE.search(remaining)
        if not match:
            break
        segment = (
            match.group(1) or match.group(2) or match.group(3) or ""
        ).strip()
        prefix = remaining[: match.start()].strip()
        if not normalize_text(prefix):
            break

        found_variants = [
            re.sub(r"\s+", " ", tag.lower()).strip()
            for tag in _VARIANT_KEYWORDS_RE.findall(segment)
        ]
        if found_variants:
            variant_tags.update(found_variants)
            kept_variant_segments.append(segment)
            remaining = prefix
            continue

        if _EDITION_KEYWORDS_RE.search(segment):
            remaining = prefix
            continue

        break

    base_title = normalize_text(remaining)
    if kept_variant_segments:
        kept_variant_segments.reverse()
        clean_title = normalize_text(
            remaining + " " + " ".join(kept_variant_segments)
        )
    else:
        clean_title = base_title

    return raw_title, clean_title, base_title, frozenset(variant_tags)
