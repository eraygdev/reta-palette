from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any

from reta_palette.constants import (
    DEFAULT_CATEGORY,
    DEFAULT_GPL_NAME,
    DEFAULT_MATERIAL_HINT,
    GPL_COLUMNS,
    GPL_HEADER,
    MATERIAL_NATURAL,
    MATERIAL_VIBRANT,
    TONE_DEFS,
)

HEX_PATTERN = re.compile(r"^#?(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")

HUE_CIRCLE = 360.0
HALF_HUE_CIRCLE = HUE_CIRCLE * 0.5
GAMUT_SEARCH_STEPS = 14
GAMUT_EPSILON = 1e-6
RGB_MAX = 255.0

AUTO_NATURAL_CHROMA_LIMIT = 0.115
ACHROMATIC_CHROMA_LIMIT = 0.015

NATURAL_CHROMA_MIN = 0.035
NATURAL_CHROMA_MAX = 0.135
NATURAL_LIGHT_MIN = 0.38
NATURAL_LIGHT_MAX = 0.78

VIBRANT_CHROMA_MIN = 0.115
VIBRANT_CHROMA_MAX = 0.270
VIBRANT_LIGHT_MIN = 0.42
VIBRANT_LIGHT_MAX = 0.84

HIGHLIGHT_LIGHT_CEIL = 0.945
NATURAL_HL_MIN_STEP = 0.075
NATURAL_HL_MAX_STEP = 0.115
NATURAL_HL_HEADROOM_RATIO = 0.26
VIBRANT_HL_MIN_STEP = 0.085
VIBRANT_HL_MAX_STEP = 0.145
VIBRANT_HL_HEADROOM_RATIO = 0.36
NATURAL_HL_CHROMA_SCALE = 0.90
VIBRANT_HL_CHROMA_SCALE = 0.90

DARK3_NATURAL_RATIO = 0.50
DARK3_VIBRANT_RATIO = 0.46
DARK3_LIGHT_MIN = 0.245
DARK3_LIGHT_MAX = 0.340
DARK1_INTERP_T = 0.34
DARK2_INTERP_T = 0.67

DARK1_CHROMA_BOOST = 1.04
DARK2_CHROMA_BOOST = 1.04
NATURAL_DARK3_CHROMA_SCALE = 0.78
VIBRANT_DARK3_CHROMA_SCALE = 0.88

WARM_SUN_HUE = 96.0
COOL_SKY_HUE = 215.0
WARM_ROSE_HUE = 25.0
COOL_HIGHLIGHT_START = 220.0
COOL_HIGHLIGHT_END = 325.0
HIGHLIGHT_HUE_STEP = 6.5

WARM_AMBER_START = 42.0
WARM_AMBER_END = 108.0
WARM_SHADOW_TARGET = 48.0
WARM_SHADOW_STEP = 6.0
COOL_SHADOW_TARGET = 266.0
COOL_SHADOW_STEP = 6.5

ACHROMATIC_HL_CHROMA = 0.008
ACHROMATIC_HL_HUE = 95.0
ACHROMATIC_D1_CHROMA = 0.010
ACHROMATIC_D2_CHROMA = 0.013
ACHROMATIC_D3_CHROMA = 0.015
ACHROMATIC_COOL_HUE = 255.0

BG_BASE_LIGHT_SCALE = 0.74
BG_BASE_LIGHT_MIN = 0.39
BG_BASE_LIGHT_MAX = 0.57
BG_HL_STEP = 0.068
BG_D1_STEP = 0.065
BG_D2_STEP = 0.125
BG_D3_STEP = 0.185
BG_LIGHT_FLOOR = 0.205
BG_VIBRANT_CHROMA_SCALE = 0.62
BG_NATURAL_CHROMA_SCALE = 0.58
BG_COOL_DRIFT_HUE = 250.0
BG_COOL_DRIFT_STEP = 4.0

# Keep [Category] headers and natural/vibrant tags
COMMENT_CLEAN_PATTERN = re.compile(
    r"/\*(?!\s*(?:natural|vibrant)\s*\*/)(?![^*/]*\[[^\[\]\r\n]+\]).*?\*/",
    re.DOTALL | re.IGNORECASE,
)

# Match /* [Category] */ or --name: #hex; /* tag */
TOKEN_PATTERN = re.compile(
    r"/\*(?:(?!\*/).)*?\[(?P<category>[^\[\]\r\n]+)\](?:(?!\*/).)*?\*/"
    r"|--(?P<name>[a-zA-Z0-9_-]+)\s*:\s*"
    r"(?P<hex>#[0-9a-fA-F]{3}(?:[0-9a-fA-F]{3})?)\s*;"
    r"(?:[ \t]*/\*\s*(?P<tag>natural|vibrant)\s*\*/)?",
    re.DOTALL | re.IGNORECASE,
)


@dataclass(frozen=True)
class OklchColor:
    lightness: float
    chroma: float
    hue: float


@dataclass(frozen=True)
class ColorEntry:
    name: str
    hex_code: str
    material: str | None = None
    category: str = DEFAULT_CATEGORY


@dataclass(frozen=True)
class PaletteRamp:
    highlight: OklchColor
    base: OklchColor
    dark1: OklchColor
    dark2: OklchColor
    dark3: OklchColor


@dataclass(frozen=True)
class GeneratedPalette:
    name: str
    source_hex: str
    material: str
    category: str
    foreground: PaletteRamp
    background: PaletteRamp


def _clamp(value: float, min_val: float, max_val: float) -> float:
    return max(min_val, min(max_val, value))


def _lerp(start: float, end: float, t: float) -> float:
    return start + (end - start) * t


def _cbrt(value: float) -> float:
    return math.copysign(abs(value) ** (1.0 / 3.0), value)


def _srgb_to_linear(channel: float) -> float:
    if channel <= 0.04045:
        return channel / 12.92
    return ((channel + 0.055) / 1.055) ** 2.4


def _linear_to_srgb(channel: float) -> float:
    if channel <= 0.0031308:
        return 12.92 * channel
    return 1.055 * (channel ** (1.0 / 2.4)) - 0.055


def validate_hex_color(hex_code: str) -> str:
    """Normalize hex color to #RRGGBB."""
    trimmed = hex_code.strip()
    if not HEX_PATTERN.match(trimmed):
        raise ValueError(f"Invalid hex color: '{hex_code}'")
    raw = trimmed.lstrip("#")
    if len(raw) == 3:
        raw = "".join(ch * 2 for ch in raw)
    return f"#{raw.upper()}"


def _hex_to_oklch(hex_code: str) -> OklchColor:
    raw = validate_hex_color(hex_code).lstrip("#")
    red = _srgb_to_linear(int(raw[0:2], 16) / RGB_MAX)
    green = _srgb_to_linear(int(raw[2:4], 16) / RGB_MAX)
    blue = _srgb_to_linear(int(raw[4:6], 16) / RGB_MAX)

    lms_l = _cbrt(0.4122214708 * red + 0.5363325363 * green + 0.0514459929 * blue)
    lms_m = _cbrt(0.2119034982 * red + 0.6806995451 * green + 0.1073969566 * blue)
    lms_s = _cbrt(0.0883024619 * red + 0.2817188376 * green + 0.6299787005 * blue)

    lab_l = 0.2104542553 * lms_l + 0.7936177850 * lms_m - 0.0040720468 * lms_s
    lab_a = 1.9779984951 * lms_l - 2.4285922050 * lms_m + 0.4505937099 * lms_s
    lab_b = 0.0259040371 * lms_l + 0.7827717662 * lms_m - 0.8086757660 * lms_s

    chroma = math.hypot(lab_a, lab_b)
    hue = math.degrees(math.atan2(lab_b, lab_a)) % HUE_CIRCLE
    return OklchColor(lab_l, chroma, hue)


def _oklch_to_linear_rgb(lightness: float, chroma: float, hue: float) -> tuple[float, float, float]:
    rad = math.radians(hue)
    lab_a = chroma * math.cos(rad)
    lab_b = chroma * math.sin(rad)

    lms_l = (lightness + 0.3963377774 * lab_a + 0.2158037573 * lab_b) ** 3
    lms_m = (lightness - 0.1055613458 * lab_a - 0.0638541728 * lab_b) ** 3
    lms_s = (lightness - 0.0894841775 * lab_a - 1.2914855480 * lab_b) ** 3

    red = 4.0767416621 * lms_l - 3.3077115913 * lms_m + 0.2309699292 * lms_s
    green = -1.2684380046 * lms_l + 2.6097574011 * lms_m - 0.3413193965 * lms_s
    blue = -0.0041960863 * lms_l - 0.7034186147 * lms_m + 1.7076147010 * lms_s
    return red, green, blue


def _oklch_to_hex(color: OklchColor) -> str:
    light = _clamp(color.lightness, 0.0, 1.0)
    target_chroma = max(0.0, color.chroma)
    hue = color.hue % HUE_CIRCLE

    rgb = _oklch_to_linear_rgb(light, target_chroma, hue)
    r, g, b = rgb
    in_gamut = (
        -GAMUT_EPSILON <= r <= 1.0 + GAMUT_EPSILON
        and -GAMUT_EPSILON <= g <= 1.0 + GAMUT_EPSILON
        and -GAMUT_EPSILON <= b <= 1.0 + GAMUT_EPSILON
    )
    if not in_gamut and target_chroma > 0.0:
        # Preserve perceptual lightness and hue inside sRGB gamut
        rad = math.radians(hue)
        cos_h = math.cos(rad)
        sin_h = math.sin(rad)
        low = 0.0
        high = target_chroma
        for _ in range(GAMUT_SEARCH_STEPS):
            mid = (low + high) * 0.5
            lab_a = mid * cos_h
            lab_b = mid * sin_h
            lms_l = (light + 0.3963377774 * lab_a + 0.2158037573 * lab_b) ** 3
            lms_m = (light - 0.1055613458 * lab_a - 0.0638541728 * lab_b) ** 3
            lms_s = (light - 0.0894841775 * lab_a - 1.2914855480 * lab_b) ** 3
            cr = 4.0767416621 * lms_l - 3.3077115913 * lms_m + 0.2309699292 * lms_s
            cg = -1.2684380046 * lms_l + 2.6097574011 * lms_m - 0.3413193965 * lms_s
            cb = -0.0041960863 * lms_l - 0.7034186147 * lms_m + 1.7076147010 * lms_s
            if (
                -GAMUT_EPSILON <= cr <= 1.0 + GAMUT_EPSILON
                and -GAMUT_EPSILON <= cg <= 1.0 + GAMUT_EPSILON
                and -GAMUT_EPSILON <= cb <= 1.0 + GAMUT_EPSILON
            ):
                low = mid
                rgb = (cr, cg, cb)
            else:
                high = mid

    r_int = int(_clamp(round(_linear_to_srgb(_clamp(rgb[0], 0.0, 1.0)) * RGB_MAX), 0, RGB_MAX))
    g_int = int(_clamp(round(_linear_to_srgb(_clamp(rgb[1], 0.0, 1.0)) * RGB_MAX), 0, RGB_MAX))
    b_int = int(_clamp(round(_linear_to_srgb(_clamp(rgb[2], 0.0, 1.0)) * RGB_MAX), 0, RGB_MAX))
    return f"#{r_int:02X}{g_int:02X}{b_int:02X}"


def _shift_hue_toward(hue: float, target: float, step: float) -> float:
    norm = hue % HUE_CIRCLE
    diff = ((target - norm + HALF_HUE_CIRCLE) % HUE_CIRCLE) - HALF_HUE_CIRCLE
    if abs(diff) <= step:
        return target % HUE_CIRCLE
    return (norm + math.copysign(step, diff)) % HUE_CIRCLE


def _detect_is_natural(color: OklchColor, material_hint: str | None) -> bool:
    if material_hint == MATERIAL_NATURAL:
        return True
    if material_hint == MATERIAL_VIBRANT:
        return False
    return color.chroma <= AUTO_NATURAL_CHROMA_LIMIT


def _normalize_base(raw_color: OklchColor, is_natural: bool) -> OklchColor:
    is_achromatic = raw_color.chroma < ACHROMATIC_CHROMA_LIMIT
    hue = ACHROMATIC_COOL_HUE if is_achromatic else raw_color.hue % HUE_CIRCLE

    if is_natural:
        chroma = (
            raw_color.chroma
            if is_achromatic
            else _clamp(raw_color.chroma, NATURAL_CHROMA_MIN, NATURAL_CHROMA_MAX)
        )
        light = _clamp(raw_color.lightness, NATURAL_LIGHT_MIN, NATURAL_LIGHT_MAX)
        return OklchColor(light, chroma, hue)

    chroma = (
        raw_color.chroma
        if is_achromatic
        else _clamp(raw_color.chroma, VIBRANT_CHROMA_MIN, VIBRANT_CHROMA_MAX)
    )
    light = _clamp(raw_color.lightness, VIBRANT_LIGHT_MIN, VIBRANT_LIGHT_MAX)
    return OklchColor(light, chroma, hue)


def _shift_highlight_hue(hue: float) -> float:
    norm = hue % HUE_CIRCLE
    if COOL_HIGHLIGHT_START <= norm <= COOL_HIGHLIGHT_END:
        return _shift_hue_toward(norm, COOL_SKY_HUE, HIGHLIGHT_HUE_STEP)
    if norm > COOL_HIGHLIGHT_END:
        return _shift_hue_toward(norm, WARM_ROSE_HUE, HIGHLIGHT_HUE_STEP)
    return _shift_hue_toward(norm, WARM_SUN_HUE, HIGHLIGHT_HUE_STEP)


def _shift_shadow_hue(hue: float, step_count: int) -> float:
    norm = hue % HUE_CIRCLE
    if WARM_AMBER_START <= norm <= WARM_AMBER_END:
        return _shift_hue_toward(norm, WARM_SHADOW_TARGET, WARM_SHADOW_STEP * step_count)
    return _shift_hue_toward(norm, COOL_SHADOW_TARGET, COOL_SHADOW_STEP * step_count)


def _build_foreground_ramp(base: OklchColor, is_natural: bool) -> PaletteRamp:
    is_achromatic = base.chroma < ACHROMATIC_CHROMA_LIMIT

    hl_min = NATURAL_HL_MIN_STEP if is_natural else VIBRANT_HL_MIN_STEP
    hl_max = NATURAL_HL_MAX_STEP if is_natural else VIBRANT_HL_MAX_STEP
    hl_ratio = NATURAL_HL_HEADROOM_RATIO if is_natural else VIBRANT_HL_HEADROOM_RATIO
    hl_delta = _clamp((HIGHLIGHT_LIGHT_CEIL - base.lightness) * hl_ratio, hl_min, hl_max)
    hl_light = _clamp(base.lightness + hl_delta, 0.0, HIGHLIGHT_LIGHT_CEIL)

    d3_ratio = DARK3_NATURAL_RATIO if is_natural else DARK3_VIBRANT_RATIO
    d3_light = _clamp(base.lightness * d3_ratio, DARK3_LIGHT_MIN, DARK3_LIGHT_MAX)
    d1_light = _lerp(base.lightness, d3_light, DARK1_INTERP_T)
    d2_light = _lerp(base.lightness, d3_light, DARK2_INTERP_T)

    if is_achromatic:
        return PaletteRamp(
            highlight=OklchColor(hl_light, ACHROMATIC_HL_CHROMA, ACHROMATIC_HL_HUE),
            base=base,
            dark1=OklchColor(d1_light, ACHROMATIC_D1_CHROMA, ACHROMATIC_COOL_HUE),
            dark2=OklchColor(d2_light, ACHROMATIC_D2_CHROMA, ACHROMATIC_COOL_HUE),
            dark3=OklchColor(d3_light, ACHROMATIC_D3_CHROMA, ACHROMATIC_COOL_HUE),
        )

    hl_chroma_scale = NATURAL_HL_CHROMA_SCALE if is_natural else VIBRANT_HL_CHROMA_SCALE
    d3_chroma_scale = NATURAL_DARK3_CHROMA_SCALE if is_natural else VIBRANT_DARK3_CHROMA_SCALE

    return PaletteRamp(
        highlight=OklchColor(
            hl_light, base.chroma * hl_chroma_scale, _shift_highlight_hue(base.hue)
        ),
        base=base,
        dark1=OklchColor(
            d1_light, base.chroma * DARK1_CHROMA_BOOST, _shift_shadow_hue(base.hue, 1)
        ),
        dark2=OklchColor(
            d2_light, base.chroma * DARK2_CHROMA_BOOST, _shift_shadow_hue(base.hue, 2)
        ),
        dark3=OklchColor(d3_light, base.chroma * d3_chroma_scale, _shift_shadow_hue(base.hue, 3)),
    )


def _build_background_ramp(fg_ramp: PaletteRamp, is_natural: bool) -> PaletteRamp:
    bg_base_light = _clamp(
        fg_ramp.base.lightness * BG_BASE_LIGHT_SCALE,
        BG_BASE_LIGHT_MIN,
        BG_BASE_LIGHT_MAX,
    )
    chroma_scale = BG_NATURAL_CHROMA_SCALE if is_natural else BG_VIBRANT_CHROMA_SCALE
    is_achromatic = fg_ramp.base.chroma < ACHROMATIC_CHROMA_LIMIT

    def _to_bg_tone(fg_tone: OklchColor, light_offset: float) -> OklchColor:
        bg_light = _clamp(bg_base_light + light_offset, BG_LIGHT_FLOOR, HIGHLIGHT_LIGHT_CEIL)
        if is_achromatic:
            return OklchColor(bg_light, fg_tone.chroma * chroma_scale, fg_tone.hue)
        bg_hue = _shift_hue_toward(fg_tone.hue, BG_COOL_DRIFT_HUE, BG_COOL_DRIFT_STEP)
        return OklchColor(bg_light, fg_tone.chroma * chroma_scale, bg_hue)

    return PaletteRamp(
        highlight=_to_bg_tone(fg_ramp.highlight, BG_HL_STEP),
        base=_to_bg_tone(fg_ramp.base, 0.0),
        dark1=_to_bg_tone(fg_ramp.dark1, -BG_D1_STEP),
        dark2=_to_bg_tone(fg_ramp.dark2, -BG_D2_STEP),
        dark3=_to_bg_tone(fg_ramp.dark3, -BG_D3_STEP),
    )


def parse_css_colors(css_text: str) -> list[ColorEntry]:
    """Parse custom properties and categories."""
    if not css_text.strip():
        raise ValueError("Input CSS content is empty.")

    cleaned_css = COMMENT_CLEAN_PATTERN.sub("", css_text)
    entries: list[ColorEntry] = []
    current_category = DEFAULT_CATEGORY

    for match in TOKEN_PATTERN.finditer(cleaned_css):
        if match.group("category") is not None:
            current_category = match.group("category").strip() or DEFAULT_CATEGORY
            continue

        name = match.group("name").strip()
        hex_code = match.group("hex").upper()
        tag = match.group("tag").lower() if match.group("tag") else None
        entries.append(
            ColorEntry(
                name=name,
                hex_code=hex_code,
                material=tag,
                category=current_category,
            )
        )

    if not entries:
        raise ValueError("No valid '--name: #HEX;' color entries found.")

    return entries


def generate_palette(entry: ColorEntry) -> GeneratedPalette:
    """Build foreground and background ramps."""
    try:
        normalized_hex = validate_hex_color(entry.hex_code)
        raw_oklch = _hex_to_oklch(normalized_hex)
    except ValueError as err:
        raise ValueError(f"Invalid color '{entry.hex_code}' for '--{entry.name}'") from err

    is_natural = _detect_is_natural(raw_oklch, entry.material)
    material_label = MATERIAL_NATURAL if is_natural else MATERIAL_VIBRANT

    base_oklch = _normalize_base(raw_oklch, is_natural)
    foreground = _build_foreground_ramp(base_oklch, is_natural)
    background = _build_background_ramp(foreground, is_natural)

    return GeneratedPalette(
        name=entry.name,
        source_hex=normalized_hex,
        material=material_label,
        category=entry.category,
        foreground=foreground,
        background=background,
    )


def format_palette_css(palettes: list[GeneratedPalette]) -> str:
    """Render generated ramps as CSS."""
    if not palettes:
        raise ValueError("Cannot format an empty palette list.")

    lines = [":root {"]
    for palette in palettes:
        lines.append(
            f"  /* {palette.name} (category: {palette.category}, source: {palette.source_hex}, mode: {palette.material}) */"
        )
        fg = palette.foreground
        bg = palette.background
        for tone in TONE_DEFS:
            fg_hex = _oklch_to_hex(getattr(fg, tone["key"]))
            lines.append(f"  --{palette.name}-{tone['cssSuffix']}: {fg_hex};")
        for tone in TONE_DEFS:
            bg_hex = _oklch_to_hex(getattr(bg, tone["key"]))
            lines.append(f"  --{palette.name}-bg-{tone['cssSuffix']}: {bg_hex};")
        lines.append("")

    if lines[-1] == "":
        lines.pop()
    lines.append("}")
    return "\n".join(lines) + "\n"


def format_palette_gpl(
    palettes: list[GeneratedPalette],
    palette_name: str = DEFAULT_GPL_NAME,
) -> str:
    """Render generated ramps as GIMP Palette (.gpl)."""
    if not palettes:
        raise ValueError("Cannot format an empty palette list.")

    lines = [GPL_HEADER, f"Name: {palette_name}", f"Columns: {GPL_COLUMNS}", "#"]
    for palette in palettes:
        for ramp, prefix in ((palette.foreground, ""), (palette.background, "-bg")):
            for tone in TONE_DEFS:
                hex_str = _oklch_to_hex(getattr(ramp, tone["key"])).lstrip("#")
                r = int(hex_str[0:2], 16)
                g = int(hex_str[2:4], 16)
                b = int(hex_str[4:6], 16)
                lines.append(f"{r:>3} {g:>3} {b:>3}\t{palette.name}{prefix}-{tone['cssSuffix']}")
    return "\n".join(lines) + "\n"


def _ramp_to_dict(ramp: PaletteRamp) -> dict[str, str]:
    return {tone["key"]: _oklch_to_hex(getattr(ramp, tone["key"])) for tone in TONE_DEFS}


def palette_to_dict(palette: GeneratedPalette, material_hint: str | None = None) -> dict[str, Any]:
    """Serialize generated palette to dictionary."""
    hint = (
        material_hint
        if material_hint in (MATERIAL_NATURAL, MATERIAL_VIBRANT)
        else DEFAULT_MATERIAL_HINT
    )
    return {
        "name": palette.name,
        "sourceHex": palette.source_hex,
        "material": palette.material,
        "materialHint": hint,
        "category": palette.category,
        "foreground": _ramp_to_dict(palette.foreground),
        "background": _ramp_to_dict(palette.background),
    }
