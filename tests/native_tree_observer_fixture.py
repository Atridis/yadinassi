"""Test-only actions for the pinned Find, FindRows and UnloadColumn observers."""
from contextlib import contextmanager
import re

from yadinassi import Interpreter


class SearchObserverFixture:
    def install_observer(self, source, aliases, *, secondary=0):
        alternatives = '|'.join(map(re.escape, aliases))
        action = re.compile(r'(S\.(?:Tree|A11|A)(?:\.(?:Rows|Строки))?)\.('
                            + alternatives + r')\((\)?)')
        self._observation = None
        self._fail_setup = False

        def change_action(text):
            observed, count = action.subn(
                lambda m: f'ObserveTreeAction({m[1]}, "{m[2]}"'
                + (')' if m[3] else ', '), text)
            if self._observation is None:
                return text
            if count != 1:
                raise AssertionError('expected one observed Action expression')
            return observed

        def observe(receiver, name, *args):
            if self._observation is None:
                return receiver.get_method(name)(*args)
            return self._observation(receiver, name, args)

        self.vm = Interpreter(self.output.append, allow_extensions=True)
        self.addCleanup(self.vm.close)
        self.vm.register_function('ObserveTreeAction', observe)
        self.vm.register_function('TreeActionExpression', change_action)
        self.vm.register_function('TreeSetupFails', lambda: self._fail_setup)
        source, count = action.subn(
            lambda m: f'ObserveTreeAction({m[1]}, "{m[2]}"'
            + (')' if m[3] else ', '), source)
        if count != secondary:
            raise AssertionError('secondary Action inventory changed')
        original = 'Result = Вычислить(Expression);'
        if original not in source:
            raise AssertionError('Action inventory changed')
        # Only the target helper uses this witness; any borrowed helpers still
        # use their own original evaluated expressions.
        start, tail = source.rsplit(original, 1)
        source = start + 'Result = Вычислить(TreeActionExpression(Expression));' + tail
        setup = 'S = TreeSearchFresh(Kind);'
        start, tail = source.rsplit(setup, 1)
        self.vm.execute(start + 'Если TreeSetupFails() Тогда ВызватьИсключение "PRIVATE-setup"; КонецЕсли;\n        '
                        + setup + tail)

    @contextmanager
    def witness(self, callback):
        self._observation = callback
        try:
            yield
        finally:
            self._observation = None

    @contextmanager
    def failing_setup(self):
        self._fail_setup = True
        try:
            yield
        finally:
            self._fail_setup = False
