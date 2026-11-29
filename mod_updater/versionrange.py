"""Rangos de versiones como los entienden los cargadores, para comprobar la carpeta de mods sin
abrir el juego (Diagnóstico, «Estado actual").

- NeoForge y Forge usan los rangos de Maven (`[1.21.1,1.22)`, `[21.0.0-beta,)`, `[1.21.1]`) y la
  comparación de versiones de Maven (`ComparableVersion`): aquí se reproduce la de Maven 3.
- Fabric y Quilt usan rangos tipo npm (`>=0.15`, `~1.2`, `1.21.x`, `*`).

Si un rango o una versión no se pueden leer, `parse` devuelve None: quien lo usa no debe avisar de
nada (mejor callar que dar un falso positivo).
"""

from __future__ import annotations

import re
from itertools import zip_longest

# ----------------------------------------------------------------------------- versiones (Maven)

_QUALIFIERS = ["alpha", "beta", "milestone", "rc", "snapshot", "", "sp"]
_ALIASES = {"ga": "", "final": "", "release": "", "cr": "rc"}
_SHORT = {"a": "alpha", "b": "beta", "m": "milestone"}


def _qual(q: str) -> tuple:
    q = _ALIASES.get(q, q)
    return (_QUALIFIERS.index(q), "") if q in _QUALIFIERS else (len(_QUALIFIERS), q)


class _Str:
    __slots__ = ("v",)

    def __init__(self, v: str, followed_by_digit: bool = False):
        if followed_by_digit and len(v) == 1:
            v = _SHORT.get(v, v)
        self.v = _ALIASES.get(v, v)

    def is_null(self) -> bool:
        return self.v == ""


class _List(list):
    def is_null(self) -> bool:
        return len(self) == 0

    def normalize(self) -> None:
        for i in range(len(self) - 1, -1, -1):
            item = self[i]
            if _is_null(item):
                del self[i]
            elif not isinstance(item, _List):
                break


def _is_null(item) -> bool:
    return item == 0 if isinstance(item, int) else item.is_null()


def _cmp(a, b) -> int:
    """Compara dos elementos de versión de Maven (int, _Str, _List o None)."""
    if isinstance(a, int):
        if b is None:
            return 0 if a == 0 else 1
        if isinstance(b, int):
            return (a > b) - (a < b)
        return 1  # un número va después de un texto o una sublista
    if isinstance(a, _Str):
        if b is None:
            x, y = _qual(a.v), _qual("")
            return (x > y) - (x < y)
        if isinstance(b, int):
            return -1
        if isinstance(b, _Str):
            x, y = _qual(a.v), _qual(b.v)
            return (x > y) - (x < y)
        return -1
    # _List
    if b is None:
        return 0 if not a else _cmp(a[0], None)
    if isinstance(b, int):
        return -1
    if isinstance(b, _Str):
        return 1
    for x, y in zip_longest(a, b):
        r = (0 if y is None else -_cmp(y, None)) if x is None else _cmp(x, y)
        if r:
            return r
    return 0


def _item(is_digit: bool, text: str):
    return int(text) if is_digit else _Str(text)


def _parse_version(version: str) -> _List:
    """Como `ComparableVersion.parseVersion` de Maven 3."""
    version = version.lower()
    root = cur = _List()
    stack = [root]
    is_digit = False
    start = 0
    for i, c in enumerate(version):
        if c == ".":
            cur.append(0 if i == start else _item(is_digit, version[start:i]))
            start = i + 1
        elif c == "-":
            cur.append(0 if i == start else _item(is_digit, version[start:i]))
            start = i + 1
            new = _List()
            cur.append(new)
            cur = new
            stack.append(cur)
        elif c.isdigit():
            if not is_digit and i > start:  # "alpha1": texto seguido de número
                cur.append(_Str(version[start:i], True))
                start = i
                new = _List()
                cur.append(new)
                cur = new
                stack.append(cur)
            is_digit = True
        else:
            if is_digit and i > start:  # "1alpha": número seguido de texto
                cur.append(int(version[start:i]))
                start = i
                new = _List()
                cur.append(new)
                cur = new
                stack.append(cur)
            is_digit = False
    if len(version) > start:
        cur.append(_item(is_digit, version[start:]))
    while stack:
        stack.pop().normalize()
    return root


# Números con puntos, y si acaso "-calificador" y "+compilación" ("21.0.0-beta", "1.21.1-6.0.4", "0.12+1.21").
# Lo demás ("1.21z", "${mc_version}", "mc1.21") no se compara: NeoForge no siempre lo trata como Maven
# (Clean Swing pide Minecraft "[1.21,1.21z)" y carga en la 1.21.1), y un aviso falso es peor que ninguno.
_CLEAN = re.compile(r"^\d+(\.\d+)*(-[0-9A-Za-z.\-_]+)?(\+[0-9A-Za-z.\-_]+)?$")


def compare(a: str, b: str) -> int:
    """-1, 0 o 1, como Maven (y por tanto como NeoForge): 1.10 > 1.9, 1.0-beta < 1.0, 1.0 == 1."""
    return _cmp(_parse_version(a), _parse_version(b))


def readable(version: str | None) -> bool:
    """¿Se puede comparar esta versión? (no vacía, sin `${...}` sin resolver, empieza por un número)."""
    return bool(version) and bool(_CLEAN.match(version))


# ----------------------------------------------------------------------------- rangos

class Range:
    """Unión de intervalos: cada uno (mínimo, incluido, máximo, incluido); None = sin límite."""

    def __init__(self, parts: list[tuple[str | None, bool, str | None, bool]] | None):
        self.parts = parts  # None: cualquier versión

    def contains(self, version: str) -> bool:
        if self.parts is None:
            return True
        for low, low_in, high, high_in in self.parts:
            if low is not None:
                c = compare(version, low)
                if c < 0 or (c == 0 and not low_in):
                    continue
            if high is not None:
                c = compare(version, high)
                if c > 0 or (c == 0 and not high_in):
                    continue
            return True
        return False


ANY = Range(None)


def _maven(spec: str) -> Range | None:
    parts = []
    rest = spec
    while rest.startswith(("[", "(")):
        end = min((i for i in (rest.find("]"), rest.find(")")) if i >= 0), default=-1)
        if end < 0:
            return None
        body, low_in, high_in = rest[1:end].strip(), rest[0] == "[", rest[end] == "]"
        if "," in body:
            low, high = (x.strip() or None for x in body.split(",", 1))
            if "," in (high or ""):
                return None
            for v in (low, high):
                if v is not None and not readable(v):
                    return None
            if low is not None and high is not None and compare(low, high) > 0:
                return None
            parts.append((low, low_in, high, high_in))
        else:
            if not (low_in and high_in) or not readable(body):
                return None
            parts.append((body, True, body, True))
        rest = rest[end + 1:].strip()
        if rest.startswith(","):
            rest = rest[1:].strip()
    if rest:
        # Una versión suelta ("1.21.1") es solo la recomendada: Maven y NeoForge aceptan cualquiera.
        return ANY if not parts and readable(rest) else None
    return Range(parts) if parts else None


_FABRIC_TOKEN = re.compile(r"^(>=|<=|>|<|=|~|\^)?\s*([0-9][0-9A-Za-z.\-+_]*)$")


def _fabric_one(spec: str) -> list | None:
    """Un rango de Fabric sin «||»: varios requisitos separados por espacios (todos deben cumplirse)."""
    low: tuple[str, bool] | None = None
    high: tuple[str, bool] | None = None
    for token in spec.split():
        m = _FABRIC_TOKEN.match(token)
        if not m:
            return None
        op, v = m.group(1) or "", m.group(2)
        nums = v.split(".")
        if any(x.lower() in ("x", "*") for x in nums):  # 1.21.x
            fixed = [x for x in nums if x.lower() not in ("x", "*")]
            if op or not fixed or not all(x.isdigit() for x in fixed):
                return None
            low, high = (".".join(fixed), True), (".".join(fixed[:-1] + [str(int(fixed[-1]) + 1)]), False)
            continue
        if not readable(v):
            return None
        if op in ("", "="):
            low, high = (v, True), (v, True)
        elif op == ">=":
            low = (v, True)
        elif op == ">":
            low = (v, False)
        elif op == "<=":
            high = (v, True)
        elif op == "<":
            high = (v, False)
        else:  # ~1.2.3 → <1.3 ; ^1.2.3 → <2
            base = [x for x in re.split(r"[.\-+]", v)]
            if not base or not base[0].isdigit():
                return None
            if op == "~" and len(base) > 1 and base[1].isdigit():
                top = f"{base[0]}.{int(base[1]) + 1}"
            else:
                top = str(int(base[0]) + 1)
            low, high = (v, True), (top, False)
    if low is None and high is None:
        return None
    return [(low[0] if low else None, low[1] if low else True, high[0] if high else None, high[1] if high else True)]


def _fabric(spec: str) -> Range | None:
    parts = []
    for alt in spec.split("||"):
        alt = alt.strip()
        if alt == "*":
            return ANY
        one = _fabric_one(alt)
        if one is None:
            return None
        parts += one
    return Range(parts) if parts else None


def parse(spec: str | None, *, fabric: bool = False) -> Range | None:
    """El rango leído, o None si no se entiende. Vacío o «*» = cualquier versión."""
    if spec is None:
        return None
    spec = spec.strip()
    if spec in ("", "*"):
        return ANY
    return _fabric(spec) if fabric else _maven(spec)
