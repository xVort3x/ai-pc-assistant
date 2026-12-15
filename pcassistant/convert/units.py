"""Unit conversion. Pure; no network."""
from __future__ import annotations

import math
import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Unit:
    key: str
    dim: str
    factor: float          # to the dimension's base unit (temperature is special-cased)
    label: str


_DEFS: list[tuple[str, list[tuple[str, float, str, list[str]]]]] = [
    ("length", [("mm", 0.001, "mm", ["mm", "millimeter", "millimeters", "millimetre", "millimetres"]),
                ("cm", 0.01, "cm", ["cm", "centimeter", "centimeters", "centimetre", "centimetres"]),
                ("m", 1, "m", ["m", "meter", "meters", "metre", "metres"]),
                ("km", 1000, "km", ["km", "kms", "kilometer", "kilometers", "kilometre", "kilometres"]),
                ("in", 0.0254, "in", ["in", "inch", "inches"]),
                ("ft", 0.3048, "ft", ["ft", "foot", "feet"]),
                ("yd", 0.9144, "yd", ["yd", "yds", "yard", "yards"]),
                ("mi", 1609.344, "mi", ["mi", "mile", "miles"]),
                ("nmi", 1852, "nmi", ["nmi", "nautical mile", "nautical miles"])]),
    ("mass", [("mg", 1e-6, "mg", ["mg", "milligram", "milligrams"]),
              ("g", 0.001, "g", ["g", "gram", "grams", "gramme", "grammes"]),
              ("kg", 1, "kg", ["kg", "kgs", "kilo", "kilos", "kilogram", "kilograms"]),
              ("t", 1000, "t", ["t", "tonne", "tonnes", "metric ton", "metric tons"]),
              ("oz", 0.028349523125, "oz", ["oz", "ounce", "ounces"]),
              ("lb", 0.45359237, "lb", ["lb", "lbs", "pound", "pounds"]),
              ("st", 6.35029318, "st", ["st", "stone", "stones"])]),
    ("volume", [("ml", 0.001, "ml", ["ml", "milliliter", "milliliters", "millilitre", "millilitres"]),
                ("l", 1, "L", ["l", "liter", "liters", "litre", "litres"]),
                ("tsp", 0.00492892159375, "tsp", ["tsp", "teaspoon", "teaspoons"]),
                ("tbsp", 0.01478676478125, "tbsp", ["tbsp", "tablespoon", "tablespoons"]),
                ("floz", 0.0295735295625, "fl oz", ["floz", "fl oz", "fluid ounce", "fluid ounces"]),
                ("cup", 0.2365882365, "cup", ["cup", "cups"]),
                ("pt", 0.473176473, "pt", ["pt", "pint", "pints"]),
                ("qt", 0.946352946, "qt", ["qt", "quart", "quarts"]),
                ("gal", 3.785411784, "gal (US)", ["gal", "gallon", "gallons"])]),
    ("area", [("cm2", 1e-4, "cm²", ["cm2", "cm²", "sq cm", "square centimeter", "square centimeters"]),
              ("in2", 0.00064516, "in²", ["in2", "in²", "sqin", "sq in", "square inch", "square inches"]),
              ("m2", 1, "m²", ["m2", "m²", "sqm", "sq m", "square meter", "square meters", "square metre", "square metres"]),
              ("km2", 1e6, "km²", ["km2", "km²", "sq km", "square kilometer", "square kilometers", "square kilometre", "square kilometres"]),
              ("ha", 10000, "ha", ["ha", "hectare", "hectares"]),
              ("ft2", 0.09290304, "ft²", ["ft2", "ft²", "sqft", "sq ft", "square foot", "square feet"]),
              ("mi2", 2589988.110336, "mi²", ["mi2", "mi²", "sq mi", "square mile", "square miles"]),
              ("acre", 4046.8564224, "acre", ["acre", "acres"])]),
    ("speed", [("m/s", 1, "m/s", ["m/s", "mps", "meters per second"]),
               ("km/h", 1 / 3.6, "km/h", ["km/h", "kmh", "kph", "kmph", "kilometers per hour", "kilometres per hour"]),
               ("mph", 0.44704, "mph", ["mph", "miles per hour"]),
               ("kn", 1852 / 3600, "kn", ["kn", "kt", "knot", "knots"]),
               ("ft/s", 0.3048, "ft/s", ["ft/s", "fps", "feet per second"])]),
    ("time", [("ms", 0.001, "ms", ["ms", "millisecond", "milliseconds"]),
              ("s", 1, "s", ["s", "sec", "secs", "second", "seconds"]),
              ("min", 60, "min", ["min", "mins", "minute", "minutes"]),
              ("h", 3600, "h", ["h", "hr", "hrs", "hour", "hours"]),
              ("d", 86400, "days", ["d", "day", "days"]),
              ("wk", 604800, "weeks", ["wk", "wks", "week", "weeks"]),
              ("mo", 2629746, "months", ["month", "months"]),
              ("yr", 31556952, "years", ["yr", "yrs", "year", "years"])]),
    ("data", [("B", 1, "B", ["b", "byte", "bytes"]),
              ("KB", 1e3, "KB", ["kb", "kilobyte", "kilobytes"]), ("MB", 1e6, "MB", ["mb", "megabyte", "megabytes"]),
              ("GB", 1e9, "GB", ["gb", "gigabyte", "gigabytes"]), ("TB", 1e12, "TB", ["tb", "terabyte", "terabytes"]),
              ("KiB", 1024, "KiB", ["kib", "kibibyte", "kibibytes"]), ("MiB", 1024 ** 2, "MiB", ["mib", "mebibyte", "mebibytes"]),
              ("GiB", 1024 ** 3, "GiB", ["gib", "gibibyte", "gibibytes"]), ("TiB", 1024 ** 4, "TiB", ["tib", "tebibyte", "tebibytes"]),
              ("bit", 0.125, "bit", ["bit", "bits"]), ("kbit", 125, "kbit", ["kbit", "kilobit", "kilobits"]),
              ("Mbit", 125000, "Mbit", ["mbit", "megabit", "megabits"]), ("Gbit", 125e6, "Gbit", ["gbit", "gigabit", "gigabits"])]),
    ("temperature", [("C", 1, "°C", ["c", "celsius", "centigrade", "degc"]),
                     ("F", 1, "°F", ["f", "fahrenheit", "degf"]),
                     ("K", 1, "K", ["k", "kelvin", "kelvins"])]),
]

UNITS: dict[str, Unit] = {}
for _dim, _rows in _DEFS:
    for _key, _factor, _label, _names in _rows:
        u = Unit(_key, _dim, _factor, _label)
        for _n in _names:
            UNITS.setdefault(_n, u)


# Automatic counterpart for a bare amount ("5 mi" -> km, "5 km" -> mi, "72 f" -> °C, "22 c" -> °F).
# Every unit has an entry, so typing a value plus a unit always converts without a target.
DEFAULT_TARGET = {
    # length (imperial <-> metric)
    "mm": "in", "cm": "in", "m": "ft", "km": "mi", "in": "cm", "ft": "m", "yd": "m", "mi": "km", "nmi": "km",
    # mass
    "mg": "oz", "g": "oz", "kg": "lb", "t": "lb", "oz": "g", "lb": "kg", "st": "kg",
    # volume
    "ml": "floz", "l": "gal", "tsp": "ml", "tbsp": "ml", "floz": "ml", "cup": "ml", "pt": "l", "qt": "l", "gal": "l",
    # area
    "cm2": "in2", "in2": "cm2", "m2": "ft2", "km2": "mi2", "ha": "acre", "ft2": "m2", "mi2": "km2", "acre": "ha",
    # speed
    "m/s": "mph", "km/h": "mph", "mph": "km/h", "kn": "km/h", "ft/s": "m/s",
    # time (each unit converts to its natural neighbour)
    "ms": "s", "s": "ms", "min": "s", "h": "min", "d": "h", "wk": "d", "mo": "d", "yr": "d",
    # data (larger -> smaller within a family, bits -> bytes)
    "B": "bit", "KB": "B", "MB": "KB", "GB": "MB", "TB": "GB",
    "KiB": "B", "MiB": "KiB", "GiB": "MiB", "TiB": "GiB",
    "bit": "B", "kbit": "B", "Mbit": "KB", "Gbit": "MB",
    # temperature
    "C": "F", "F": "C", "K": "C",
}
_AMBIGUOUS_BARE = {"st", "pt"}          # too easily plain words to convert without a target


def default_target(text: str, attached: bool = False) -> "tuple[Unit, Unit] | None":
    """The automatic counterpart of a bare amount ("5 mi" -> km, "2in" -> cm).

    `attached` says the unit was written straight after the number ("2st"), which makes even
    an ambiguous unit safe to convert.
    """
    u = lookup(text)
    if not u or u.key not in DEFAULT_TARGET:
        return None
    if text.lower().strip(". ") in _AMBIGUOUS_BARE and not attached:
        return None
    dst = lookup(DEFAULT_TARGET[u.key])
    return (u, dst) if dst else None


def lookup(text: str) -> Unit | None:
    t = text.lower().strip().rstrip(".").replace("°", "").replace("degrees ", "").replace("degree ", "")
    t = re.sub(r"\s+", " ", t)
    return UNITS.get(t)


def _to_celsius(v: float, k: str) -> float:
    return v if k == "C" else (v - 32) * 5 / 9 if k == "F" else v - 273.15


def _from_celsius(c: float, k: str) -> float:
    return c if k == "C" else c * 9 / 5 + 32 if k == "F" else c + 273.15


class ConversionError(ValueError):
    pass


def convert(value: float, src: Unit, dst: Unit) -> float:
    if src.dim != dst.dim:
        raise ConversionError(f"Can't convert {src.dim} to {dst.dim}")
    if src.dim == "temperature":
        return _from_celsius(_to_celsius(value, src.key), dst.key)
    return value * src.factor / dst.factor


def fmt(v: float) -> str:
    """Compact, copy-friendly number: no thousands separators, no float noise."""
    if v == 0:
        return "0"
    if not math.isfinite(v):
        raise ConversionError("not a finite number")
    a = abs(v)
    if a >= 1e15 or a < 1e-3:
        return f"{v:.6g}"
    return f"{v:.6f}".rstrip("0").rstrip(".")
