"""Invalidated writer authority aborts generated loops atomically."""
import unittest
from unittest.mock import patch
from yadinassi.execution.codegen.direct_boundaries import BoundaryViolation
from yadinassi.execution.direct.python_direct_posting import PostingBoundary
from yadinassi.db.database_transactions import current,_registered
import test_document_posting_runtime as fixture

class DirectPostingBudgetTests(unittest.TestCase):
    def test_revoked_checkpoint_uncatchable_atomic_and_no_vm(self):
        owner=fixture.PostingRuntimeTests();owner.setUp();self.addCleanup(owner.doCleanups)
        owner.make('Procedure Posting(Cancel,Mode) Try For I=1 To 3 Do EndDo; Except EndTry; EndProcedure')
        obj=owner.new(3)
        checkpoint=PostingBoundary.checkpoint
        def revoked(boundary):
            boundary.revoke()
            checkpoint(boundary)
        with patch.object(PostingBoundary, 'checkpoint', revoked):
            with self.assertRaises(BoundaryViolation):owner.post()
        self.assertTrue(obj.is_new())
        self.assertEqual(owner.rows(obj),())
        self.assertIsNone(obj._posting_active)
        self.assertIsNone(obj._pending_write)
        self.assertIsNone(current(owner.backend))
        self.assertIsNone(_registered(owner.backend))
