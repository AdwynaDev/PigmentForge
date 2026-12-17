from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _


def validate_barcode(value):
    """Check the GS1 check digit without dropping leading zeroes."""
    if len(value) not in (8, 12, 13) or not value.isascii() or not value.isdecimal():
        raise ValidationError(_("Enter an EAN-8, EAN-13 or UPC-A code."))
    total = sum(
        int(digit) * (3 if index % 2 else 1)
        for index, digit in enumerate(reversed(value))
    )
    if total % 10:
        raise ValidationError(_("Check the last digit of the barcode."))
