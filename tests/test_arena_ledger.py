import tempfile
import threading
import unittest
from decimal import Decimal
from pathlib import Path

from arena_ledger import Ledger, BudgetBlocked, money, parse_api_json


class ArenaLedgerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / 'private' / 'usage.sqlite'
        self.ledger = Ledger(self.path)
    def tearDown(self): self.tmp.cleanup()

    def test_real_usage_persist_and_no_duplicate(self):
        usage = parse_api_json('{"prompt_tokens":37,"completion_tokens":32,"total_tokens":69,"completion_tokens_details":{"reasoning_tokens":32},"cost":0.000591}')
        self.assertIsInstance(usage['cost'], Decimal)
        ident = self.ledger.begin('chat','turn','arena-auto','0.001', {'total':'1'})
        self.ledger.finish(ident, 'arena-router', usage, 'length')
        self.assertEqual(Ledger(self.path).totals()['known_cost'], '0.000591')
        with self.assertRaises(ValueError): self.ledger.finish(ident, 'arena-router', usage, 'length')
        with self.assertRaises(ValueError): money(0.000591)

    def test_unknown_is_not_zero_and_blocks(self):
        ident = self.ledger.begin('c','t','m','0.1', {'total':'1'})
        self.assertEqual(self.ledger.finish(ident, 'm', {}, 'stop'), 'unknown')
        self.assertEqual(self.ledger.totals()['unknown_requests'], 1)
        with self.assertRaises(BudgetBlocked): self.ledger.begin('c','t2','m','0.1', {'total':'1'})

    def test_concurrent_reservations_are_atomic(self):
        barrier = threading.Barrier(2)
        outcomes = []
        def work():
            barrier.wait()
            try:
                Ledger(self.path).begin('c','t','m','0.6', {'total':'1'})
                outcomes.append('ok')
            except BudgetBlocked: outcomes.append('blocked')
        threads = [threading.Thread(target=work) for _ in range(2)]
        for thread in threads: thread.start()
        for thread in threads: thread.join()
        self.assertCountEqual(outcomes, ['ok', 'blocked'])

    def test_missing_usage_is_not_assumed_free(self):
        i = self.ledger.begin('chat','turn','m','0.1', {})
        self.ledger.finish(i, 'm', None, None)
        self.assertEqual(self.ledger.totals(), {'known_cost':'0','unknown_requests':1,'pending_requests':0})


if __name__ == '__main__': unittest.main()
