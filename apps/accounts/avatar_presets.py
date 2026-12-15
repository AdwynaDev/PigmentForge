"""Small, self-contained gallery of PigmentForge profile icons."""

from functools import lru_cache
from io import BytesIO

from PIL import Image, ImageDraw


# Outer ground, inner ground, rim and highlight for each enamel badge.
_COLOURS = {
    "copper-drop": ("#21151B", "#422026", "#A55534", "#FFD68E"),
    "emerald-gem": ("#0C1C23", "#113539", "#20746D", "#B3FFE3"),
    "crimson-brush": ("#22121F", "#421C30", "#9E3650", "#FFD5BA"),
    "amethyst-palette": ("#19142B", "#32234E", "#75509E", "#F8D4FF"),
}
PRESET_KEYS = tuple(_COLOURS)


def preset_png(key):
    if not isinstance(key, str) or key not in _COLOURS:
        raise ValueError("Unknown avatar preset.")
    return _render(key)


@lru_cache(maxsize=len(PRESET_KEYS))
def _render(key):
    outer, inner, rim, light = _COLOURS[key]
    scale = 3
    image = Image.new("RGB", (256 * scale, 256 * scale), outer)
    draw = ImageDraw.Draw(image)

    def shape(colour, *coords):
        draw.polygon([n * scale for n in coords], fill=colour)

    def disk(colour, x, y, radius):
        box = (x - radius, y - radius, x + radius, y + radius)
        draw.ellipse([n * scale for n in box], fill=colour)

    def glint(x, y, r):
        shape(
            light, x, y - r, x + 3, y - 3, x + r, y, x + 3, y + 3,
            x, y + r, x - 3, y + 3, x - r, y, x - 3, y - 3,
        )

    disk(rim, 128, 128, 115)
    disk(outer, 128, 128, 113)
    disk(inner, 128, 128, 107)

    if key == "copper-drop":
        shape("#B0381E", 128, 38, 179, 108, 191, 136, 186, 166,
              164, 193, 128, 205, 92, 193, 70, 166, 65, 136, 77, 108)
        shape("#FC782F", 128, 38, 173, 100, 146, 170, 95, 188, 70, 166,
              65, 136, 77, 108)
        shape("#FFAD51", 128, 38, 99, 123, 81, 159, 65, 136, 77, 108)
        shape("#E4501E", 128, 38, 179, 108, 191, 136, 149, 161)
        shape(light, 128, 94, 160, 143, 162, 162, 149, 182,
              128, 190, 107, 182, 94, 162, 96, 143)
        shape("#FFF5CF", 128, 94, 128, 190, 107, 182, 94, 162, 96, 143)
        shape("#FF8C36", 128, 141, 142, 163, 128, 190, 114, 163)
        glint(75, 75, 13)
        glint(181, 81, 9)

    elif key == "emerald-gem":
        shape("#18AE8A", 43, 107, 80, 68, 176, 68, 213, 107, 128, 204)
        shape("#A2FFD9", 43, 107, 80, 68, 87, 107)
        shape("#4FE4AF", 80, 68, 128, 68, 87, 107)
        shape("#E2FFED", 87, 107, 128, 68, 169, 107)
        shape("#A2FFD9", 128, 68, 176, 68, 169, 107)
        shape("#2EDCA6", 176, 68, 213, 107, 169, 107)
        shape("#1BCFA2", 87, 107, 128, 107, 128, 204)
        shape("#00796C", 169, 107, 213, 107, 128, 204)
        shape("#0C665F", 43, 107, 87, 107, 128, 204)
        shape("#6AF5C4", 43, 107, 213, 107, 128, 115)
        glint(184, 169, 14)
        glint(76, 182, 8)

    elif key == "crimson-brush":
        # Lacquered handle, brass ferrule and paint-loaded bristles.
        shape("#BC2448", 105, 121, 177, 52, 189, 48, 200, 59, 196, 72, 131, 147)
        shape("#FF6274", 105, 121, 177, 52, 189, 48, 195, 54, 117, 132)
        shape("#88173C", 53, 200, 68, 175, 74, 144, 99, 127,
              123, 148, 117, 175, 100, 192, 78, 201)
        shape("#FF3955", 53, 200, 68, 175, 74, 144, 99, 127,
              114, 148, 98, 177, 74, 193)
        shape("#FF91A0", 59, 192, 74, 144, 99, 127, 89, 154)
        shape("#EB9E50", 90, 127, 117, 104, 144, 131, 121, 158)
        shape(light, 90, 127, 117, 104, 128, 115, 103, 140)
        shape("#AE5B44", 99, 119, 103, 116, 132, 145, 129, 149)
        shape("#FF6A74", 134, 194, 146, 172, 156, 193, 152, 202, 141, 203)
        glint(76, 89, 15)
        glint(102, 69, 8)

    else:  # amethyst-palette
        shape("#8758C9", 52, 116, 67, 83, 98, 61, 138, 55, 174, 66,
              201, 93, 208, 123, 199, 144, 182, 150, 158, 148,
              147, 158, 151, 185, 140, 200, 113, 204, 79, 190, 56, 160)
        shape("#B88BED", 52, 116, 67, 83, 98, 61, 138, 55, 174, 66,
              201, 93, 208, 123, 179, 137, 141, 133, 100, 188, 56, 160)
        shape(light, 52, 116, 67, 83, 98, 61, 138, 55, 105, 69, 76, 90)
        disk(inner, 121, 159, 15)
        for x, y, colour in (
            (83, 141, "#52F2DB"), (94, 100, "#FFE482"),
            (135, 85, "#FF795D"), (174, 110, "#D73574"),
        ):
            disk("#683D9F", x, y + 3, 15)
            disk(colour, x, y, 14)
            disk("#FFF6E2", x - 4, y - 5, 3)
        glint(181, 177, 13)

    output = BytesIO()
    image.resize((256, 256), Image.Resampling.LANCZOS).save(output, "PNG")
    return output.getvalue()
