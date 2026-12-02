from dataclasses import dataclass
from ..domain import InputError, TermSlot, integer, object_value, rows, terms, wording
from .contracts import Expansion, Window


@dataclass(frozen=True)
class Alias:
    source: tuple[str, ...]
    canonical: tuple[str, ...]
    region: str
    slot: Window
    priority: int
    rank: int = 0

    @classmethod
    def from_row(cls, raw, rank=0):
        row = object_value(raw, 'alias')
        original = terms(wording(row.get('from', ''), 'alias from', 120))
        replacement = terms(wording(row.get('to', ''), 'alias to', 120))
        if not original or not replacement:
            raise InputError('alias requires nonempty terms')
        return cls(original, replacement, wording(row.get('zone', ''), 'alias zone', 64),
                   Window.parse([row.get('begin', 0), row.get('until', 2**52)], 'alias effective'),
                   integer(row.get('priority', 0), 'priority', 0, 100), rank)


def _version(alias):
    return (alias.rank, alias.slot.stop, alias.slot.start)


def _disputed(rules):
    """Same-region, same-priority entries with divergent translations hold each other stale.

    Two live rules fold one spoken title into different standard titles. If neither is a
    strictly newer revision of the other (identical carry-over start), no translation is
    trustworthy, so both are set aside instead of silently letting the next one win.
    """
    keyed = {}
    for rule in rules:
        keyed.setdefault((rule.source, rule.region, rule.priority), []).append(rule)
    stale = set()
    for group in keyed.values():
        ordered = sorted(group, key=_version, reverse=True)
        for newer, older in zip(ordered, ordered[1:]):
            if newer.canonical != older.canonical and newer.slot.start == older.slot.start:
                stale.add(older.rank)
    return stale


def active_table(frame, at, region):
    live = []
    errors = []
    for rank, raw in enumerate(rows(frame.data.get('rules', []), 'dictionary rules', 300)):
        try:
            alias = Alias.from_row(raw, rank)
        except InputError:
            errors.append('alias-row-quarantined')
            continue
        if alias.slot.start <= at < alias.slot.stop and (not alias.region or alias.region == region):
            live.append(alias)
    stale = _disputed(live)
    if stale:
        errors.append('alias-disputed')
    live = [rule for rule in live if rule.rank not in stale]
    live.sort(key=lambda rule: (-len(rule.source), -bool(rule.region), -rule.priority, rule.canonical, -rule.rank))
    return live, errors


def partition(original, rules):
    """Split the spoken token sequence into (source positions, search forms) units.

    A matched rule claims a whole span of spoken words as one unit carrying both its
    original form and its standard translation; its inner positions are not re-scanned,
    so a spoken title is transcribed once instead of matching piecemeal.
    """
    owners = [None] * len(original)
    claimed = []
    for start, width, rule in sorted(_spans(original, rules), key=lambda item: (-item[1], item[0], -item[2].priority)):
        if owners[start] is not None or any(owners[position] is not None for position in range(start, start+width)):
            continue
        for position in range(start, start+width):
            owners[position] = rule.rank
        claimed.append((start, width, rule))
    units = []
    position = 0
    for start, width, rule in sorted(claimed):
        while position < start:
            units.append(((position,), (original[position],)))
            position += 1
        units.append((tuple(range(start, start+width)), rule.canonical))
        position = start + width
    while position < len(original):
        units.append(((position,), (original[position],)))
        position += 1
    return units


def _spans(original, rules):
    for rule in rules:
        width = len(rule.source)
        for start in range(max(0, len(original) - width + 1)):
            if original[start:start+width] == rule.source:
                yield start, width, rule


def interpret(query, frame, hint):
    region = wording(query.screening_constraints.get('zone', ''), 'zone', 64)
    rules, diagnostics = active_table(frame, query.at, region)
    original = query.program_terms
    slots = []
    rewritten = False
    for source, canonical in partition(original, rules):
        spoken = tuple(original[position] for position in source)
        forms = (spoken,) if spoken == canonical else (spoken, tuple(canonical))
        slots.append(TermSlot(forms, source))
        rewritten = rewritten or spoken != canonical
    if rewritten:
        diagnostics.append('dictionary-rewrite')
    if not slots:
        diagnostics.append('empty-search')
    screening_constraints = query.screening_constraints | {'zone':region}
    return Expansion.for_slots(tuple(slots), *tuple(sorted(set(diagnostics)))), screening_constraints
