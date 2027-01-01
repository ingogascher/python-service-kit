"""Der Anfang eines deutschen Textes in ganzen Sätzen."""

import re
from collections.abc import Iterator

_ELLIPSIS = " …"
# Vom Text zählt höchstens das Zehnfache der Grenze: Ein sehr langer kostet sonst unnötig Zeit.
_READ = 10

# Ein Satzzeichen, danach Anführungszeichen oder Klammern, dann der Abstand zum nächsten Satz.
_POSSIBLE_END = re.compile(r"[.!?][\"“”‘’»«)\]]*(\s+)")
# So beginnt ein Satz; ein kleiner Buchstabe oder eine Klammer führt den laufenden fort.
_BEGINNING = re.compile(r"[\"„“‚‘»«]*[^\W_a-zäöüß]")
# Das letzte Wort vor einem Punkt, ohne was es umgibt.
_LAST_WORD = re.compile(r"[^\s(\[/„“\"‚‘»«]*$")

# Nach diesen endet mit dem Punkt kein Satz: „13. Dezember“, „Heinrich IV.“, „E. T. A.“, „z.B.“,
# niederländisch „Leendertsz.“.
_NO_SENTENCE_BEFORE = re.compile(r"\d{1,2}|[IVXLCDM]+|\w|.*\..*|\w+sz")
_ABBREVIATIONS = re.compile(
    r"abb|abs|allg|altgriech|amerik|arab|aug|bd|bes|bez|brit|bspw|bzgl|bzw|ca|capt|chin|chr|co|col|corp"
    r"|dän|ders|dez|dr|dt|ebd|ehem|eigtl|einschl|engl|ev|evtl|feb|ff|fr|franz|frhr|geb|gegr|gebr|gem|gen"
    r"|gest|ggf|greg|griech|hebr|hl|hll|hrsg|inc|inkl|insb|ital|jan|jap|jh|jhd|jr|jul|jun|kap|kath|kgl|kr|lat"
    r"|lkr|lt|ltd|max|mhd|min|mind|mio|mr|mrd|mrs|ms|mt|nds|niederl|no|norw|nov|nr|okt|op|österr|östl"
    r"|nördl|phil|poln|port|prof|prot|rev|röm|russ|schwed|sen|sept|serb|sgt|sog|span|sr|st|std|str|südl"
    r"|syn|tsd|tschech|türk|ung|urspr|vgl|westl|wiss|zit|zzt",
    re.IGNORECASE,
)
# „Yahoo! Inc.“: So früh im Satz gehören diese Zeichen zu einem Namen.
_FEWEST_WORDS_BEFORE_A_MARK = 3


def beginning(text: str, longest: int, longest_first_sentence: int | None = None) -> str:
    """So viele ganze Sätze, wie in `longest` Zeichen passen, ohne Zeilenumbrüche, mindestens der erste.

    Ist schon der erste länger als `longest_first_sentence` (Vorgabe: `longest`), endet er nach einem
    ganzen Wort mit „…“.
    """
    limit = longest if longest_first_sentence is None else longest_first_sentence
    sentences = _sentences(text.strip()[: _READ * max(longest, limit)])
    begun = next(sentences, "")
    if len(begun) > limit:
        return _whole_words(begun, limit - len(_ELLIPSIS)) + _ELLIPSIS
    for sentence in sentences:
        longer = f"{begun} {sentence}"
        if len(longer) > longest:
            break
        begun = longer
    return begun


def _sentences(text: str) -> Iterator[str]:
    """Die Sätze ohne Zeilenumbrüche. Im Zweifel bleiben zwei zusammen."""
    begin = 0
    for possible in _POSSIBLE_END.finditer(text):
        if _is_end(text, begin, possible):
            yield _on_one_line(text[begin : possible.end()])
            begin = possible.end()
    if begin < len(text):
        yield _on_one_line(text[begin:])


def _is_end(text: str, begin: int, possible: re.Match[str]) -> bool:
    if "\n" in possible[1]:
        return True
    sentence = text[begin : possible.end()]
    if _BEGINNING.match(text, possible.end()) is None or sentence.count("(") > sentence.count(")"):
        return False
    before = text[begin : possible.start()]
    if possible[0][0] == ".":
        return not _is_abbreviated(before)
    return len(before.split()) >= _FEWEST_WORDS_BEFORE_A_MARK


def _is_abbreviated(before: str) -> bool:
    """Ob der Punkt danach zum letzten Wort gehört."""
    word = _LAST_WORD.search(before)
    last = word[0] if word else ""
    return any(known.fullmatch(last) for known in (_ABBREVIATIONS, _NO_SENTENCE_BEFORE))


def _on_one_line(text: str) -> str:
    return " ".join(text.split())


def _whole_words(text: str, longest: int) -> str:
    """Der Anfang bis zum letzten Wort, das passt, ohne Komma oder Strich am Ende.

    Ohne Leerzeichen endet er mitten im Wort.
    """
    words = text[: longest + 1].rpartition(" ")[0].rstrip(" ,;:–-(")
    return words or text[:longest]
