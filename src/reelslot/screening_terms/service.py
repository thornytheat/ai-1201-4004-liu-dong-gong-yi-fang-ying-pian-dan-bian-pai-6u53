from dataclasses import replace
from ..domain import InputError, make_query, tokens
from .contracts import QueryBudget, operating_context
from .interpretation import diagnostics, interpret


def _source_slots(expansion, offsets):
    """Align each transcribed slot's spoken token positions to the original character spans."""
    located = []
    for slot in expansion.slots:
        positions = slot.source or ()
        start = offsets[min(positions)].start if positions else 0
        stop = offsets[max(positions)].end if positions else 0
        located.append({'forms':[list(form) for form in slot.forms],'tokens':list(positions),
                        'span':[start,stop]})
    return located


def prepare(raw, actor, frame, now, hint=''):
    original = make_query(raw,actor,now,context_transform=operating_context)
    expansion, profile = interpret(original,frame,hint)
    offsets = tuple((part.start,part.end) for part in tokens(original.text))
    limits = QueryBudget.for_search(frame)
    limits.enforce(original,expansion,len(offsets))
    return replace(original,screening_constraints={**profile,'_source_spans':[list(offset) for offset in offsets],
                   '_source_slots':_source_slots(expansion,offsets)},
                   program_terms=expansion.words,screening_notes=expansion.screening_notes,term_slots=expansion.slots)


def inspect(raw, actor, frame, now):
    packet = prepare(raw,actor,frame,now)
    detail = diagnostics(packet,frame)
    return dict({'notes':packet.screening_notes},search_terms=packet.program_terms,source_spans=packet.screening_constraints['_source_spans'],
                source_slots=packet.screening_constraints['_source_slots'],
                requested_at=packet.at,edition_digest=frame.rights_revision.digest,interpretation=detail)


def preflight(raw, actor, frame, now, hint=''):
    normalized = prepare(raw,actor,frame,now,hint)
    constraints = diagnostics(normalized,frame)
    if constraints.get('fits_question_budget') is False:
        raise InputError('too many topic groups')
    return normalized
