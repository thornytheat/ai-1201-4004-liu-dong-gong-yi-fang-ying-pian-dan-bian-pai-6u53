from dataclasses import dataclass
from typing import NamedTuple
from ..domain import InputError, TermSlot, integer, object_value, rows, terms, wording


class Expansion(NamedTuple):
    words: tuple[str, ...]
    screening_notes: tuple[str, ...]
    slots: tuple[TermSlot, ...] = ()

    @classmethod
    def keep(cls, text, *errors):
        return cls(terms(text),errors)

    def extend(self, *additions):
        accepted = list(self.words)
        accepted.extend(additions)
        return self._replace(words=tuple(dict.fromkeys(accepted)))

    @classmethod
    def for_slots(cls, slots, *errors):
        """Build the flattened search words from per-location slots, keeping the slot map.

        A location carries the original spoken form and the standard translated form(s);
        its words are flattened into ``words`` in source order but the bilingual variants
        stay grouped in ``slots`` so a single hit at that location isn't scored twice.
        """
        words = tuple(dict.fromkeys(word for slot in slots for word in slot.alternatives()))
        return cls(words, errors, slots)


@dataclass(frozen=True, order=True)
class Window:
    start: int
    stop: int

    @classmethod
    def parse(cls, submitted, label):
        bounds = rows(submitted,label,2)
        if len(bounds) != 2:
            raise InputError('both times required for '+label)
        mark = cls(*(integer(edge,label) for edge in bounds))
        if mark.stop <= mark.start:
            raise InputError('non-increasing times for '+label)
        return mark

    def overlap(self, counterpart):
        starts = self.start if self.start>counterpart.start else counterpart.start
        ends = counterpart.stop if self.stop>counterpart.stop else self.stop
        return max(ends-starts,0)

    def intersects(self, counterpart):
        return self.overlap(counterpart) != 0


def configured(frame, key):
    policy = frame.data.get('config',{})
    return object_value(policy.get(key,{}),key)



def cleaned_words(values, label):
    submitted = rows(values,label,24)
    return tuple(piece for term in submitted for piece in terms(wording(term,label,100)))


class QueryBudget(NamedTuple):
    raw_terms: int
    rewritten_terms: int
    regional: bool

    @classmethod
    def for_search(cls, release):
        options = configured(release,'query_budget')
        lower = integer(options.get('text_tokens',100),'source word limit',1,200)
        upper = integer(options.get('expanded_tokens',180),'expansion word limit',1,400)
        return cls(lower,upper,options.get('cross_zone',True) is not True)

    def enforce(self, synopsis, rewritten, parsed):
        if parsed > self.raw_terms:
            raise InputError('query has too many source terms')
        if self.rewritten_terms < len(rewritten.words):
            raise InputError('too many terms after applying rules')
        region = synopsis.screening_constraints.get('zone')
        if self.regional and region and ('zone:'+region) not in synopsis.actor.roles:
            raise InputError('search area is outside actor scope')


from ..domain import bounded_range, classified_labels, number, working_window


def operating_context(submitted):
    checked = dict(submitted)
    if 'block_minutes' in submitted:
        block_minutes = submitted['block_minutes']
        checked['block_minutes'] = integer(block_minutes, 'block minutes', 1, 720)
    if 'turnover_minutes' in submitted:
        turnover_minutes = submitted['turnover_minutes']
        checked['turnover_minutes'] = integer(turnover_minutes, 'turnover minutes', 0, 45)
    if 'classifications' in submitted:
        classifications = submitted['classifications']
        checked['classifications'] = classified_labels(classifications, 'classifications', 16)
    if 'device' in submitted:
        device = submitted['device']
        checked['device'] = wording(device, 'device', 80)
    if 'duration' in submitted:
        duration = submitted['duration']
        checked['duration'] = integer(duration, 'duration', 1, 100000)
    if 'zone' in submitted:
        zone = submitted['zone']
        checked['zone'] = wording(zone, 'zone', 64)
    if 'audience_size' in submitted:
        audience_size = submitted['audience_size']
        checked['audience_size'] = integer(audience_size, 'audience size', 1, 20000)
    if 'max_license_fee' in submitted:
        max_license_fee = submitted['max_license_fee']
        checked['max_license_fee'] = integer(max_license_fee, 'max license fee', 0, 10000000)
    return checked
