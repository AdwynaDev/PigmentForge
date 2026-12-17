"""Find review candidates. A match, even an exact one, never authorizes a merge."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from itertools import combinations
from unicodedata import normalize

from django.utils.translation import gettext as _

from .models import Paint


def _text(value):
    """Fold accents, case, punctuation and spacing without changing stored values."""
    return "".join(c for c in normalize("NFKD", value.casefold()) if c.isalnum())


def _keys(paint):
    keys = []
    # UPC-A and its zero-prefixed EAN-13 representation identify the same GTIN.
    barcode = paint.barcode.strip()
    if barcode:
        keys.append(("gtin", barcode.zfill(14)))
    brand = _text(paint.brand.name)
    reference = _text(paint.reference)
    name = _text(paint.name)
    if brand and reference:
        keys.append(("reference", brand, reference))
    if brand and name:
        keys.append(("name", brand, name))
    return keys


@dataclass(frozen=True)
class Pair:
    keep: Paint
    other: Paint
    exact: bool
    reasons: tuple


def compare(keep, other):
    if keep.pk == other.pk:
        return None
    common = {key[0] for key in set(_keys(keep)).intersection(_keys(other))}
    if not common:
        return None
    reasons = []
    if "gtin" in common:
        reasons.append(_("Same barcode after GTIN normalization"))
    if "reference" in common:
        reasons.append(_("Same brand and manufacturer reference after normalization"))
    if "name" in common:
        reasons.append(_("Same brand and paint name after normalization"))
    conflict = keep.barcode and other.barcode and "gtin" not in common
    if conflict:
        reasons.append(_("The two barcodes differ. Check the product and volume."))
    exact = "gtin" in common or ("reference" in common and not conflict)
    return Pair(keep, other, exact, tuple(reasons))


def candidates():
    paints = (
        Paint.objects.published()
        .select_related("brand", "paint_range")
        .only("pk", "brand__name", "paint_range__name", "name", "reference", "barcode", "volume_ml")
        .order_by("brand__name", "name", "pk")
    )
    return CandidatePairs(paints.iterator(chunk_size=1000))


class CandidatePairs:
    """A sliceable index for Paginator, without materializing every pair of a popular name."""

    def __init__(self, paints):
        self.paints = []
        self.groups = []
        self.positions = defaultdict(list)
        self.total = 0
        counts = Counter()
        for index, paint in enumerate(paints):
            self.paints.append(paint)
            keys = _keys(paint)
            # Count earlier paints matching ANY key once, by inclusion-exclusion.
            # At most three keys per paint, so at most seven counter lookups.
            count = 0
            for n in range(1, len(keys) + 1):
                for subset in combinations(keys, n):
                    count += counts[subset] if n % 2 else -counts[subset]
                    counts[subset] += 1
            if count:
                self.total += count
                self.groups.append((self.total, index, keys))
            for key in keys:
                self.positions[key].append(index)

    def __len__(self):
        return self.total

    def __getitem__(self, page):
        """Expand only the matching groups touched by this page, in stable order."""
        start, stop, step = page.indices(self.total)
        if step != 1:
            raise ValueError("Only contiguous pages are supported")
        pairs = []
        offset = 0
        for end, index, keys in self.groups:
            if offset >= stop:
                break
            if end > start:
                matches = {i for key in keys for i in self.positions[key] if i < index}
                for i in sorted(matches)[max(0, start - offset) : stop - offset]:
                    pairs.append(compare(self.paints[i], self.paints[index]))
            offset = end
        return pairs
