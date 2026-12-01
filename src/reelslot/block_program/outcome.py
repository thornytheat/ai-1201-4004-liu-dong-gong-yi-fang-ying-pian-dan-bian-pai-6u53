from dataclasses import dataclass
from ..domain import InputError, integer, string_set
from .contracts import Instruction, identifier, integral


@dataclass(frozen=True)
class PrintBooking:
    reel: str
    rights: str
    length: int
    inspection: str

    @classmethod
    def inspected(cls, work):
        minutes = integral(work, 'runtime_minutes', 0, largest=420)
        permit = identifier(work, 'license_ref')
        print_code = identifier(work, 'reel')
        rating = identifier(work, 'classification')
        if not (minutes and permit and print_code and rating):
            raise InputError('copy lacks clearance or inspection')
        return cls(print_code, permit, minutes, rating)


def issue(query, selection):
    budget = integer(query.screening_constraints.get('block_minutes', 120),'scheduled block',1,720)
    transition = integer(query.screening_constraints.get('turnover_minutes', 5),'projector changeover',0,45)
    permitted = string_set(query.screening_constraints.get('classifications', []), 'screening classifications')
    used = 0
    program = []
    group_count = {}
    for candidate in selection.chosen_prints:
        try:
            copy = PrintBooking.inspected(candidate.record)
        except InputError:
            continue
        if permitted and copy.inspection not in permitted:
            continue
        start = used + (transition if program else 0)
        stop = start + copy.length
        if stop > budget or query.at + stop*60 > candidate.record.until:
            continue
        group = candidate.record.group
        group_count[group] = group_count.get(group,0)+1
        program.append({'id':candidate.record.key, 'reel':copy.reel, 'permit':copy.rights,
                        'start_minute':start,'end_minute':stop, 'classification':copy.inspection})
        used = stop
    if not program:
        return Instruction.manual('review-screening-rights', block_minutes=budget)
    return Instruction('schedule-mobile-screening', tuple(program), ('confirm-projector-setup',),
                       details={'spare_minutes':budget-used,'programme_groups':group_count})


def checks_for(instruction):
    copied = set()
    conflicts = []
    first = None
    last = 0
    total = 0
    for booking in instruction.items:
        key = booking['reel']
        if key in copied or booking['start_minute'] < last:
            conflicts.append(key)
        copied.add(key)
        first = booking['start_minute'] if first is None else first
        last = booking['end_minute']
        total += last - booking['start_minute']
    return {'first_projection':first,'end_minute':last if first is not None else None,
            'minutes_of_content':total,'projection_time_conflicts':conflicts}




def ops_check(brief, items):
    elapsed = 0
    supplied = 0
    changes = []
    credentials = set()
    for device in items:
        begins = device['start_minute']
        ends = device['end_minute']
        if begins > elapsed:
            changes.append({'prior_end':elapsed,'reel_start':begins,'minutes':begins-elapsed})
        elapsed = ends
        supplied += ends-begins
        credentials.add(device['permit'])
    total = brief.get('block_minutes',120)
    return {'projection_changeovers':changes,'content_minutes':supplied,'reserved_permits':sorted(credentials),
            'minutes_available_for_questions':total-elapsed}
