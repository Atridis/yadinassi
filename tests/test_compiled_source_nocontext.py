"""Exact source NoContext authority and scalar calls under observed strict execution."""
import unittest
from yadinassi.execution.execution_policy import execution_backend_policy


class CompiledSourceNoContextTests(unittest.TestCase):
    def test_source_form_scalar_and_formless_calls_execute_strict_without_legacy(self):
        from test_compiled_contexts import StrictContextTests
        case=StrictContextTests()
        case.run_existing([
            'test_source_forms.SourceNoContextTests.test_nocontext_scalar_form_attribute_argument',
            'test_source_forms.SourceNoContextTests.test_same_server_call_uses_formless_activation',
            'test_source_forms.SourceNoContextTests.test_nocontext_cannot_read_form_state_or_parameters',
            'test_source_forms.SourceNoContextTests.test_same_server_does_not_inherit_bound_form_services',
            'test_source_forms.SourceNoContextTests.test_nocontext_cannot_activate_database_transaction',
        ],('_SourceNoContextInterpreter',))

    def test_inline_nocontext_node_budget_precedes_literal_execution(self):
        from test_source_forms import SourceNoContextTests
        fixture = SourceNoContextTests()
        # Meter the actual detached routine, not its inactive prototype.
        # The literal is only returned if the loop completes.
        for same_server in (False, True):
            for iterations, expected_error in ((99_990, None), (100_001, 'event_failed')):
                with self.subTest(same_server=same_server, iterations=iterations), execution_backend_policy('python-direct'):
                    controller = fixture.controller(
                        f'For I=1 To {iterations} Do EndDo; Return "completed";',
                        server_call=same_server,
                    )
                    self.addCleanup(controller.application.close)
                    result = fixture.run_command(controller)
                    self.assertEqual(result['error'], expected_error)
                    attributes = dict(controller.client.session.snapshot().attributes)
                    self.assertEqual(attributes['Greeting'], 'completed' if expected_error is None else 'initial')
