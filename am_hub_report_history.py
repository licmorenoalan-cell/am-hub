"""Historical calendar evidence, separate from verified publication counts."""
from collections import Counter
from datetime import date

VISIBLE_STATES = {'aprobado', 'programado', 'publicado', 'correcciones'}


def historical_summary(rows, pieces, period, *, client=False):
    adopted = {str(p['legacy_id']) for p in pieces if p.get('legacy_id')}
    seen, counts = set(), Counter()
    invalid = 0
    for row in rows:
        ident = str(row.get('id') or '')
        if not ident or ident in seen or ident in adopted:
            continue
        seen.add(ident)
        state = str(row.get('estado') or 'Sin dato').strip()
        if client and state.casefold() not in VISIBLE_STATES:
            continue
        try:
            day = date.fromisoformat(str(row.get('fecha') or '')[:10])
        except ValueError:
            invalid += 1
            continue
        if day.strftime('%Y-%m') != period:
            continue
        counts[(str(row.get('canal') or 'Sin canal').strip(), state)] += 1
    return dict(rows=[dict(channel=c, state=s, count=n) for (c,s),n in sorted(counts.items())],
                undated=invalid, source='Calendario anterior', date_basis='Fecha de agenda histórica; publicación real no verificada')


def history_lines(auto):
    evidence = auto.get('historical_calendar', {})
    return [f"{r['channel']} · Estado histórico {r['state']}: {r['count']} · "
            "Fuente: Calendario anterior · Fecha de agenda histórica; publicación real no verificada."
            for r in evidence.get('rows', [])]
