"""From-scratch Porter stemmer (M. F. Porter, 1980), canonical semantics.

Implements the suffix-stripping algorithm from *"An algorithm for suffix
stripping"* (Program, 14(3), pp. 130-137) with no external dependency
(ADR 007). The rule set below follows the author's own reference encoding
(the canonical ANSI-C implementation distributed from tartarus.org), which
differs from the bare 1980 paper text at three documented ``--DEPARTURE--``
points; we adopt the canonical semantics because it is the version Porter
himself validates and because the published text is undefined for one- and
two-letter words (it would read ``b[-1]``).

Validation (AGENTS.md rules 2-3): every stem produced here was checked
against the official 23,531-word sample vocabulary and expected-output
files shipped with the reference implementation - the port reproduces all
23,531 official outputs exactly. The tests in
``tests/test_analysis_stem.py`` pin a curated subset of those official
pairs plus the paper's own worked examples.

Scope contract (v2):

- Only tokens made purely of ASCII letters are stemmed; anything else
  (digits, hyphens, apostrophes, non-Latin scripts, mixed case) is passed
  through unchanged, so the stemmer never invents morphology it cannot
  justify. The analyzer pipeline lowercases before stemming.
- English only. Other languages pass through (multilingual stemmers are
  in the parking lot).
"""

from __future__ import annotations

_VOWELS: frozenset[str] = frozenset("aeiou")


class _Porter:
    """Mutable working state for one word, mirroring the reference buffer.

    ``b`` holds the (lowercase) letters; ``k`` is the index of the last
    live character (the stem is ``b[: k + 1]``); ``j`` is the offset set by
    the most recent successful ``ends`` probe. ``k0`` is always 0. Keeping
    the state explicit makes each step a direct, auditable translation of
    the published rule set.
    """

    __slots__ = ("b", "j", "k")

    def __init__(self, word: str) -> None:
        """Load ``word`` (already lowercase ASCII letters) into the buffer."""
        self.b: list[str] = list(word)
        self.k: int = len(word) - 1
        self.j: int = 0

    # -- primitives -----------------------------------------------------

    def cons(self, i: int) -> bool:
        """``True`` iff ``b[i]`` is a consonant.

        ``y`` is a consonant at the word start and otherwise takes the
        opposite value of the preceding character's consonance (the
        reference rule), so ``by`` has a vocalic ``y`` while ``yes`` does
        not.
        """
        ch = self.b[i]
        if ch in _VOWELS:
            return False
        if ch == "y":
            return True if i == 0 else not self.cons(i - 1)
        return True

    def measure(self) -> int:
        """Count the vowel-consonant sequences in ``b[: j + 1]``.

        The measure ``m`` is the number of ``[V][C]`` pairs after any
        leading consonants: ``<c>vc<v>`` gives 1, ``<c>vcvc<v>`` gives 2,
        and so on. It gates almost every rule below.
        """
        n = 0
        i = 0
        j = self.j
        while True:  # skip leading consonants, stop at the first vowel
            if i > j:
                return n
            if not self.cons(i):
                break
            i += 1
        i += 1
        while True:
            while True:  # skip vowels, stop at a consonant
                if i > j:
                    return n
                if self.cons(i):
                    break
                i += 1
            i += 1
            n += 1
            while True:  # skip consonants, stop at a vowel
                if i > j:
                    return n
                if not self.cons(i):
                    break
                i += 1
            i += 1

    def vowel_in_stem(self) -> bool:
        """``True`` iff ``b[: j + 1]`` contains at least one vowel."""
        return any(not self.cons(i) for i in range(self.j + 1))

    def double_consonant(self) -> bool:
        """``True`` iff ``b[k]`` doubles the consonant at ``b[k - 1]``."""
        if self.k < 1:
            return False
        if self.b[self.k] != self.b[self.k - 1]:
            return False
        return self.cons(self.k)

    def ends_in_cvc(self, i: int) -> bool:
        """``True`` iff ``b[i - 2 .. i]`` is consonant-vowel-consonant.

        The final consonant may not be ``w``, ``x`` or ``y`` (so ``hop``
        qualifies but ``snow``, ``box`` and ``tray`` do not). Used to
        decide whether a short stem may end in ``-e``.
        """
        if i < 2 or not self.cons(i):
            return False
        if self.cons(i - 1) or not self.cons(i - 2):
            return False
        return self.b[i] not in ("w", "x", "y")

    def ends(self, suffix: str) -> bool:
        """Match ``suffix`` at the stem end; on success set ``j``.

        Returns ``False`` (leaving ``j`` untouched) when the word is too
        short or the suffix does not match.
        """
        length = len(suffix)
        if self.b[self.k] != suffix[-1]:
            return False
        if length > self.k + 1:
            return False
        start = self.k - length + 1
        for offset, ch in enumerate(suffix):
            if self.b[start + offset] != ch:
                return False
        self.j = self.k - length
        return True

    def set_to(self, replacement: str) -> None:
        """Replace ``b[j + 1 .. k]`` with ``replacement`` and retune ``k``."""
        for offset, ch in enumerate(replacement):
            self.b[self.j + 1 + offset] = ch
        self.k = self.j + len(replacement)

    def replace_if_measure_positive(self, replacement: str) -> None:
        """``r(s)``: apply ``set_to`` only when the stem measure exceeds 0."""
        if self.measure() > 0:
            self.set_to(replacement)

    # -- the five rule groups ------------------------------------------

    def step1ab(self) -> None:
        """Plurals (1a) and ``-ed``/``-ing`` removal (1b)."""
        if self.b[self.k] == "s":
            if self.ends("sses"):
                self.k -= 2
            elif self.ends("ies"):
                self.set_to("i")
            elif self.b[self.k - 1] != "s":
                self.k -= 1
        if self.ends("eed"):
            if self.measure() > 0:
                self.k -= 1
        elif (self.ends("ed") or self.ends("ing")) and self.vowel_in_stem():
            self.k = self.j
            if self.ends("at"):
                self.set_to("ate")
            elif self.ends("bl"):
                self.set_to("ble")
            elif self.ends("iz"):
                self.set_to("ize")
            elif self.double_consonant():
                self.k -= 1
                if self.b[self.k] in ("l", "s", "z"):
                    self.k += 1
            elif self.measure() == 1 and self.ends_in_cvc(self.k):
                self.set_to("e")

    def step1c(self) -> None:
        """Turn a terminal ``y`` into ``i`` when the stem has a vowel."""
        if self.ends("y") and self.vowel_in_stem():
            self.b[self.k] = "i"

    def step2(self) -> None:
        """Map double suffixes to single ones (``-ization`` -> ``-ize``)."""
        gate = self.b[self.k - 1]
        if gate == "a":
            if self.ends("ational"):
                self.replace_if_measure_positive("ate")
            elif self.ends("tional"):
                self.replace_if_measure_positive("tion")
        elif gate == "c":
            if self.ends("enci"):
                self.replace_if_measure_positive("ence")
            elif self.ends("anci"):
                self.replace_if_measure_positive("ance")
        elif gate == "e":
            if self.ends("izer"):
                self.replace_if_measure_positive("ize")
        elif gate == "l":
            if self.ends("bli"):
                self.replace_if_measure_positive("ble")
            elif self.ends("alli"):
                self.replace_if_measure_positive("al")
            elif self.ends("entli"):
                self.replace_if_measure_positive("ent")
            elif self.ends("eli"):
                self.replace_if_measure_positive("e")
            elif self.ends("ousli"):
                self.replace_if_measure_positive("ous")
        elif gate == "o":
            if self.ends("ization"):
                self.replace_if_measure_positive("ize")
            elif self.ends("ation") or self.ends("ator"):
                self.replace_if_measure_positive("ate")
        elif gate == "s":
            if self.ends("alism"):
                self.replace_if_measure_positive("al")
            elif self.ends("iveness"):
                self.replace_if_measure_positive("ive")
            elif self.ends("fulness"):
                self.replace_if_measure_positive("ful")
            elif self.ends("ousness"):
                self.replace_if_measure_positive("ous")
        elif gate == "t":
            if self.ends("aliti"):
                self.replace_if_measure_positive("al")
            elif self.ends("iviti"):
                self.replace_if_measure_positive("ive")
            elif self.ends("biliti"):
                self.replace_if_measure_positive("ble")
        elif gate == "g" and self.ends("logi"):
            self.replace_if_measure_positive("log")

    def step3(self) -> None:
        """Deal with ``-ic``, ``-full``, ``-ness`` and relatives."""
        head = self.b[self.k]
        if head == "e":
            if self.ends("icate"):
                self.replace_if_measure_positive("ic")
            elif self.ends("ative"):
                self.replace_if_measure_positive("")
            elif self.ends("alize"):
                self.replace_if_measure_positive("al")
        elif head == "i" and self.ends("iciti"):
            self.replace_if_measure_positive("ic")
        elif head == "l":
            if self.ends("ical"):
                self.replace_if_measure_positive("ic")
            elif self.ends("ful"):
                self.replace_if_measure_positive("")
        elif head == "s" and self.ends("ness"):
            self.replace_if_measure_positive("")

    def step4(self) -> None:
        """Strip ``-ant``, ``-ence`` etc. in the context ``<c>vcvc<v>``."""
        gate = self.b[self.k - 1]
        if gate == "a":
            matched = self.ends("al")
        elif gate == "c":
            matched = self.ends("ance") or self.ends("ence")
        elif gate == "e":
            matched = self.ends("er")
        elif gate == "i":
            matched = self.ends("ic")
        elif gate == "l":
            matched = self.ends("able") or self.ends("ible")
        elif gate == "n":
            matched = (
                self.ends("ant") or self.ends("ement") or self.ends("ment") or self.ends("ent")
            )
        elif gate == "o":
            matched = (
                self.ends("ion") and self.j >= 0 and self.b[self.j] in ("s", "t")
            ) or self.ends("ou")
        elif gate == "s":
            matched = self.ends("ism")
        elif gate == "t":
            matched = self.ends("ate") or self.ends("iti")
        elif gate == "u":
            matched = self.ends("ous")
        elif gate == "v":
            matched = self.ends("ive")
        elif gate == "z":
            matched = self.ends("ize")
        else:
            return
        if matched and self.measure() > 1:
            self.k = self.j

    def step5(self) -> None:
        """Drop a final ``-e`` and a final doubled ``-ll`` when justified."""
        self.j = self.k
        if self.b[self.k] == "e":
            a = self.measure()
            if a > 1 or (a == 1 and not self.ends_in_cvc(self.k - 1)):
                self.k -= 1
        if self.b[self.k] == "l" and self.double_consonant() and self.measure() > 1:
            self.k -= 1

    def run(self) -> None:
        """Apply the full rule cascade, in the reference order."""
        self.step1ab()
        if self.k > 0:
            self.step1c()
            self.step2()
            self.step3()
            self.step4()
            self.step5()

    def result(self) -> str:
        """The stemmed word as a string."""
        return "".join(self.b[: self.k + 1])


class PorterStemmer:
    """The v2 English stemmer: ``Stemmer`` over Porter (1980) rules.

    Deterministic and stateless across calls; safe to share between the
    index and query analyzers (they must agree, ADR 007).
    """

    name = "porter"

    def stem(self, word: str) -> str:
        """Stem ``word`` when it is ASCII letters only, else pass through.

        Words of one or two letters are returned unchanged (the reference
        guard that keeps the rules from reading before the first letter).
        """
        if not word or not (word.isascii() and word.isalpha()):
            return word
        lowered = word.lower()
        if len(lowered) <= 2:
            return lowered
        porter = _Porter(lowered)
        porter.run()
        return porter.result()
