"""Targeted creation-risk check; no access grant, user record or credentials.

The actual app compares assigned client names by Python strip().casefold().
PostgreSQL lower() alone is not equivalent (e.g. sharp s). Match that exact
equivalence in the server using bounded literal regexes, and conservatively
also flag normalized spelling/name hints. No raw users/assignments returned.
"""
from collections import defaultdict
from functools import lru_cache
import unicodedata
from sqlalchemy import text


class AccessCheckUnavailable(ValueError):
    pass


MAX_NAME = 128
MAX_PATTERN = 12000
MAX_ALIASES = 5
# Python's whitespace set; text excludes NUL, these are all valid codepoints.
WHITESPACE = "[" + "".join(chr(i) for i in range(0x110000) if chr(i).isspace()) + "]"


@lru_cache(maxsize=1)
def _fold_variants():
    """Finite inverse of Python Unicode folding; no DB/data read."""
    result = defaultdict(list)
    for cp in range(1, 0x110000):
        if 0xD800 <= cp <= 0xDFFF:
            continue
        c = chr(cp)
        folded = c.casefold()
        if folded != c:
            result[folded].append(c)
    return dict(result), max(map(len, result), default=1)


def _literal(value):
    return "".join("\\" + c if c in r"\.^$*+?{}[]|()" else c for c in value)


def _inverse(target):
    """Regex matching all Unicode strings with exactly this Python fold.

    Build backwards to include expansions, e.g. ss -> s+s/ß. Bound the
    resulting expression; unusually ambiguous labels fail closed.
    """
    variants, longest = _fold_variants()
    suffix = [""] * (len(target) + 1)
    for pos in range(len(target) - 1, -1, -1):
        choices = []
        for count in range(1, min(longest, len(target)-pos) + 1):
            part = target[pos:pos+count]
            chars = list(variants.get(part, ()))
            if count == 1 and part.casefold() == part:
                chars.append(part)
            if not chars:
                continue
            literals = "|".join(_literal(c) for c in chars)
            choices.append((literals if len(chars) == 1 else "(?:" + literals + ")") + suffix[pos+count])
        if not choices:
            raise AccessCheckUnavailable("Nombre no comprobable.")
        if sum(map(len, choices)) > MAX_PATTERN:
            raise AccessCheckUnavailable("Nombre no comprobable.")
        suffix[pos] = choices[0] if len(choices) == 1 else "(?:" + "|".join(choices) + ")"
    return suffix[0]


def _patterns(aliases):
    if (not isinstance(aliases, (tuple, list)) or not 1 <= len(aliases) <= MAX_ALIASES
            or any(not isinstance(n, str) or not n.strip() or len(n) > MAX_NAME
                   or any(not c.isprintable() and not c.isspace() for c in n) for n in aliases)):
        raise AccessCheckUnavailable("Nombre no comprobable.")
    def pattern(labels):
        alternatives = [_inverse(n) for n in sorted(set(labels))]
        combined = r"\A" + WHITESPACE + "*(?:" + "|".join(alternatives) + ")" + WHITESPACE + r"*\Z"
        if len(combined) > MAX_PATTERN:
            raise AccessCheckUnavailable("Nombre no comprobable.")
        return combined
    actual = [n.strip().casefold() for n in aliases]
    hints = [" ".join(unicodedata.normalize("NFKC", n).casefold().split()) for n in aliases]
    if any(not n or len(n) > MAX_NAME for n in actual + hints):
        raise AccessCheckUnavailable("Nombre no comprobable.")
    return {"actual": pattern(actual), "hint": pattern(hints), "ws": WHITESPACE+"+"}


# The only columns examined are identifiers for a relationship/name collision;
# never select a user identity, role, other user fields or password. SQL only
# returns three bounded boolean/count indicators for the selected labels.
# Raw matching uses exact application fold; normalized hints are additional
# review barriers, not authority to infer, merge or grant an alias.
def _match(column):
    # Private constant column identifiers only, no caller-supplied SQL.
    if column not in ('cliente', 'name', 'username'):
        raise ValueError("Invalid column")
    val = f'coalesce("{column}", \'\')'
    return f"""(({val} COLLATE "C" ~ :actual) OR
        (regexp_replace(normalize({val}, NFKC) COLLATE "C", :ws, ' ', 'g') COLLATE "C" ~ :hint))"""


QUERY = text(f"""
SELECT
  (SELECT count(*) FROM public."usuarios" WHERE {_match('cliente')}) AS usuarios_vinculados,
  (SELECT count(*) FROM public."asignaciones_equipo" WHERE {_match('cliente')}) AS asignaciones,
  (SELECT count(*) FROM public."usuarios" WHERE {_match('name')} OR {_match('username')}) AS coincidencias_nombre
""")


def _counts(conn, aliases):
    params = _patterns(aliases)
    try:
        # PostgreSQL row_security=off is fail-closed: it DOES NOT grant bypass
        # rights; it errors if a policy would restrict results. Keep it local
        # to this aggregate, restoring the original on success and rolling
        # back the savepoint on failure. A hidden orphan must not read as zero.
        with conn.begin_nested():
            original = conn.execute(text("SELECT current_setting('row_security')")).scalar_one()
            if original not in ('on', 'off'):
                raise AccessCheckUnavailable("No se pudo comprobar acceso previo.")
            conn.execute(text("SET LOCAL row_security = off"))
            row = conn.execute(QUERY, params).mappings().one()
            conn.execute(text("SELECT set_config('row_security', :previous, true)"), {'previous': original})
            expected = ("usuarios_vinculados", "asignaciones", "coincidencias_nombre")
            if set(row) != set(expected) or any(type(row[k]) is not int or row[k] < 0 for k in expected):
                raise AccessCheckUnavailable("No se pudo comprobar acceso previo.")
            return {k: row[k] for k in expected}
    except Exception:
        # Never expose SQL params, credentials, raw schema errors, or aliases.
        raise AccessCheckUnavailable("No se pudo comprobar acceso previo.") from None


def diagnose_new_client_access(engine, aliases, *, role):
    """Admin-general preview, targeted read-only aggregate, no write."""
    if role != "admin_general":
        raise PermissionError("Diagnóstico reservado a administración general.")
    if engine.dialect.name != "postgresql":
        raise AccessCheckUnavailable("No se pudo comprobar acceso previo.")
    try:
        with engine.connect() as conn:
            conn.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
            conn.execute(text("SET LOCAL statement_timeout = 5000"))
            return _counts(conn, aliases)
    except Exception:
        raise AccessCheckUnavailable("No se pudo comprobar acceso previo.") from None
