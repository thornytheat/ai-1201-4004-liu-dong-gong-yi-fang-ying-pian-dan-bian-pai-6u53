from dataclasses import replace
from ..domain import InputError, make_query, tokens
from .contracts import QueryBudget, operating_context
from .interpretation import diagnostics, interpret


def prepare(raw, actor, frame, now, hint=''):
    original = make_query(raw,actor,now,context_transform=operating_context)
    expansion, profile = interpret(original,frame,hint)
    offsets = tuple((part.start,part.end) for part in tokens(original.text))
    limits = QueryBudget.for_search(frame)
    limits.enforce(original,expansion,len(offsets))
    return replace(original,screening_constraints={**profile,'_source_spans':[list(offset) for offset in offsets]},
                   program_terms=expansion.words,screening_notes=expansion.screening_notes)


def inspect(raw, actor, frame, now):
    packet = prepare(raw,actor,frame,now)
    detail = diagnostics(packet,frame)
    return dict({'notes':packet.screening_notes},search_terms=packet.program_terms,source_spans=packet.screening_constraints['_source_spans'],
                requested_at=packet.at,edition_digest=frame.rights_revision.digest,interpretation=detail)


def preflight(raw, actor, frame, now, hint=''):
    normalized = prepare(raw,actor,frame,now,hint)
    constraints = diagnostics(normalized,frame)
    if constraints.get('fits_question_budget') is False:
        raise InputError('too many topic groups')
    return normalized
