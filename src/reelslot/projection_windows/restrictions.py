from ..domain import InputError, integer, rows, string_set, wording
from .contracts import Admission


def _schedulable(grid, start, end):
    longest = 0
    for raw in rows(grid, 'operating hours', 30):
        pair = rows(raw, 'operating interval', 2)
        if len(pair) != 2:
            raise InputError('operating interval needs endpoints')
        opening, closing = (integer(t, 'operating time') for t in pair)
        if opening >= closing:
            raise InputError('operating hours reversed')
        if opening <= start < closing:
            longest = max(longest, min(closing, end)-start)
    return longest


def allowed(record, query, config):
    needs = integer(query.screening_constraints.get('duration', 1), 'service duration', 1, 100000)
    hours = record.license_data.get('opening_hours', [[record.begin, record.until]])
    available = _schedulable(hours, query.at, record.until)
    if available < needs:
        return Admission.deny(record.key, 'outside-operating-window')
    devices = string_set(record.license_data.get('devices', []), 'supported device profiles')
    device = wording(query.screening_constraints.get('device', ''), 'required device', 80)
    if device and devices and device not in devices:
        return Admission.deny(record.key, 'device-unavailable')
    text_cutoff = integer(record.license_data.get('cutoff', record.until), 'booking cutoff')
    if query.at >= text_cutoff:
        return Admission.deny(record.key, 'distribution-deadline')
    return Admission.permit(record.key, open_seconds=available)


def explain_constraints(query, records):
    duration = integer(query.screening_constraints.get('duration',1),'required runtime',1,100000)
    capacities = []
    deadline_soon = 0
    for work in records:
        available = work.license_data.get('open_seconds')
        if type(available) is int:
            capacities.append(available)
        if work.until <= query.at + 2*duration:
            deadline_soon += 1
    gaps = [width-duration for width in capacities]
    minimum_slack = min(gaps,default=None)
    return {'available_window_count':len(capacities),'at_risk_on_delay':deadline_soon,
            'minimum_slack':minimum_slack,'max_open_seconds':max(capacities,default=None)}




def extra_gate(brief, copy):
    expected = brief.get('audience_size')
    licensed = copy.get('venue_limit')
    if expected and licensed and licensed < expected:
        return 'venue-license-capacity-exceeded'
    if copy.get('license_fee',0) > brief.get('max_license_fee',10000000):
        return 'showing-license-out-of-budget'
    return ''
