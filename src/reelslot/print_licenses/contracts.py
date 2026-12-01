from dataclasses import dataclass
from ..domain import InputError, LoanPrint, integer, object_value, rows, wording


@dataclass(frozen=True)
class Mutation:
    key: str
    action: str
    recorded: int
    raw: dict

    @classmethod
    def decode(cls, entry):
        item = object_value(entry, 'delta event')
        kind = wording(item.get('action', ''), 'action', 16)
        body = object_value(item.get('record', {}), 'delta record')
        key = wording(item.get('id', body.get('id', '')), 'id', 80)
        if kind not in ('upsert', 'withdraw') or not key:
            raise InputError('delta requires id and upsert or withdraw')
        when = integer(item.get('at', body.get('updated', 0)), 'event time')
        if kind == 'upsert':
            if body.get('id', key) != key:
                raise InputError('event id does not match record id')
            body = body | {'id':key,'updated':when}
            body = validated_record(body)
        return cls(key, kind, when, body)


def catalogue(raw):
    display = []
    errors = []
    for position, item in enumerate(rows(raw, 'source records')):
        try:
            normalized = validated_record(item)
        except InputError as issue:
            errors.append(f'row {position + 1}: {issue}')
        else:
            display.append(normalized)
    return display, errors


def patch_options(current, payload):
    config = object_value(payload.get('config', current.get('config', {})), 'config')
    settings = {'config':config}
    for key in ('rules', 'holds','signals','exposures','campaigns'):
        settings[key] = rows(payload.get(key, current.get(key, [])), key)
    return settings


from ..domain import bounded_range, classified_labels, number, working_window


def catalogue_metadata(submitted):
    checked = {key:value for key,value in submitted.items() if not key.startswith('_')}
    if 'runtime_minutes' in submitted:
        runtime_minutes = submitted['runtime_minutes']
        checked['runtime_minutes'] = integer(runtime_minutes, 'runtime minutes', 1, 420)
    if 'classification' in submitted:
        classification = submitted['classification']
        checked['classification'] = wording(classification, 'classification', 80)
    if 'license_ref' in submitted:
        license_ref = submitted['license_ref']
        checked['license_ref'] = wording(license_ref, 'license ref', 120)
    if 'reel' in submitted:
        reel = submitted['reel']
        checked['reel'] = wording(reel, 'reel', 120)
    if 'devices' in submitted:
        devices = submitted['devices']
        checked['devices'] = classified_labels(devices, 'devices', 32)
    if 'cutoff' in submitted:
        cutoff = submitted['cutoff']
        checked['cutoff'] = integer(cutoff, 'cutoff', 0, 4503599627370496)
    if 'license_fee' in submitted:
        license_fee = submitted['license_fee']
        checked['license_fee'] = integer(license_fee, 'license fee', 0, 10000000)
    if 'venue_limit' in submitted:
        venue_limit = submitted['venue_limit']
        checked['venue_limit'] = integer(venue_limit, 'venue limit', 1, 20000)
    if 'audio_tracks' in submitted:
        audio_tracks = submitted['audio_tracks']
        checked['audio_tracks'] = classified_labels(audio_tracks, 'audio tracks', 20)
    return checked


def validated_record(raw):
    parsed = LoanPrint.parse(raw)
    return dict(raw, **{'meta':catalogue_metadata(parsed.license_data)})
