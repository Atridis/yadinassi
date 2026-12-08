"""Explicit source host information without legacy execution or native claims."""
import unittest
import test_source_system_info as system
import test_source_host_session as sessions


class NoVM:
    def setUp(self):
        super().setUp()


class SourceSystemInfoNoVM(NoVM,system.SourceSystemInfoTests):
    def test_russian_constructor_alias(self):
        app,out=self.app('S=New СистемнаяИнформация; Message(S.ВерсияПриложения);','8.3.27.1508')
        app.start();self.assertEqual(out,['8.3.27.1508'])

    def test_static_classes_receive_the_source_owner_without_construction_dispatch(self):
        from collections import Counter
        from sys import setprofile, getprofile
        from yadinassi.application.source_system_info import SourceSystemInfo
        from yadinassi.execution.direct.source import (
            python_direct_source_host_info as info,
            python_direct_source_xdto_local as xdto,
        )
        from yadinassi.formats.xml.xdto_io import BSLXDTOFactory

        app, out = self.app(
            'S=Новый СистемнаяИнформация; F=Новый ФабрикаXDTO; '
            'T=F.Type("http://www.w3.org/2001/XMLSchema","string"); '
            'Message(S.ВерсияПриложения); Message(F.Create(T,"ok").Value);',
            '8.3.27.1508')
        code = {
            SourceSystemInfo.__init__.__code__: 'system-info',
            BSLXDTOFactory.__init__.__code__: 'xdto',
            info.resolve_constructor.__code__: 'resolve-system-info',
            xdto.resolve_constructor.__code__: 'resolve-xdto',
        }
        calls = Counter()
        previous = getprofile()

        def record(frame, event, arg):
            if event == 'call' and frame.f_code in code:
                calls[code[frame.f_code]] += 1
        setprofile(record)
        try:
            app.start()
        finally:
            setprofile(previous)

        self.assertEqual(out, ['8.3.27.1508', 'ok'])
        self.assertEqual(calls, {'system-info': 1, 'xdto': 1})


class SourceHostSessionNoVM(NoVM,sessions.SourceHostSessionTests):
    def test_saved_background_method(self):
        app,out=self.app('S=GetCurrentInfoBaseSession(); F=S.GetBackgroundJob; Message(F()=Undefined);')
        app.start();self.assertEqual(out,['Да'])


if __name__=='__main__':unittest.main()
