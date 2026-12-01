from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from reelslot.domain import Projectionist, LoanWindow, LoanRelease, canonical
from reelslot.engine import ProjectionDesk, fixture_at, sample_actor
from reelslot.screening_terms.service import prepare
from reelslot.print_licenses.service import resolve
from reelslot.genre_postings.service import retrieve
from reelslot.projection_windows.service import filter_records
from reelslot.marquee_mix.service import rank


class CaseData(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixture = Path(__file__).resolve().parents[1] / 'sample_data' / 'loan_prints.json'
        cls.demo = fixture_at(fixture)

    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.path = Path(scratch.name) / 'ops.sqlite'
        self.desk = ProjectionDesk(self.path, lambda:self.demo['clock'])
        self.desk.seed(self.demo)
        self.actor = sample_actor(self.demo)
        self.request = deepcopy(self.demo['request'])
        self.frame, _ = self.desk.store.frame(self.demo['clock'])
        self.query = prepare(self.request,self.actor,self.frame,self.demo['clock'])
        self.source = resolve(self.frame,self.query)
        self.admitted, self.denials = filter_records(self.query,self.source,self.frame)
        self.offers = retrieve(self.query,self.source,self.admitted,self.frame)
        self.choice = rank(self.query,self.offers,self.source,self.frame)

    def with_state(self, **settings):
        original = self.frame
        state = deepcopy(original.data)
        state.update(settings)
        return LoanWindow(LoanRelease(original.rights_revision.cursor,original.rights_revision.generation,original.rights_revision.digest),state)

    def public_json(self, value):
        return canonical(value)
