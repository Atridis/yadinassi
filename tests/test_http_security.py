"""Explicit security-object and transport policy tests; no outside endpoints."""
from decimal import Decimal
import io
import ssl
import tempfile
from pathlib import Path
import unittest
from unittest import mock

from yadinassi import Interpreter, BSLError
from yadinassi.http import http_client as http
from yadinassi.http import http_security as api
from yadinassi.collections.maps import BSLMap
from yadinassi.types.type_values import type_of
from yadinassi.types.values import BSLType
from yadinassi.execution.codegen.direct_boundaries import BoundaryViolation


class SecurityObjectTests(unittest.TestCase):
    def test_os_trust_enforces_peer_hostname_and_minimum_tls(self):
        context = api.BSLOSCertificationAuthorityCertificates()._context()
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(context.check_hostname)
        self.assertEqual(context.minimum_version, ssl.TLSVersion.TLSv1_2)

    def test_os_trust_uses_compiled_paths_and_windows_server_auth_roots(self):
        paths = ssl.DefaultVerifyPaths('/env/ca.pem', '/env/certs', 'SSL_CERT_FILE', '/compiled/ca.pem', 'SSL_CERT_DIR', '/compiled/certs')
        entries = [(b'root', 'x509_asn', True), (b'server', 'x509_asn', {ssl.Purpose.SERVER_AUTH.oid}),
                   (b'client', 'x509_asn', {ssl.Purpose.CLIENT_AUTH.oid}), (b'pkcs7', 'pkcs_7_asn', True)]
        with mock.patch.object(api.sys, 'platform', 'win32'), mock.patch.object(api.ssl, 'SSLContext') as factory, \
                mock.patch.object(api.ssl, 'enum_certificates', return_value=entries, create=True), \
                mock.patch.object(api.ssl, 'get_default_verify_paths', return_value=paths), \
                mock.patch.object(api.os.path, 'isfile', return_value=True), mock.patch.object(api.os.path, 'isdir', return_value=True):
            context = api.BSLOSCertificationAuthorityCertificates()._context()
        self.assertEqual(context.load_verify_locations.call_args_list, [
            mock.call(cadata=b'root'), mock.call(cadata=b'server'),
            mock.call(cadata=b'root'), mock.call(cadata=b'server'),
            mock.call(cafile='/compiled/ca.pem', capath='/compiled/certs')])
        context.load_default_certs.assert_not_called()

    def test_no_implicit_tls_key_log(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'must-not-log'
            with mock.patch.dict('os.environ', {'SSLKEYLOGFILE': str(path)}):
                context = api.BSLOSCertificationAuthorityCertificates()._context()
                self.assertIsNone(context.keylog_filename)
            self.assertFalse(path.exists())

    def test_explicit_trust_is_required_and_client_certificates_rejected(self):
        for args in [(), (None,), (None, None), (None, True), (object(), api.BSLOSCertificationAuthorityCertificates())]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                api.BSLOpenSSLSecureConnection(*args)

    def test_tls_readonly_properties_and_type_identity(self):
        ca = api.BSLOSCertificationAuthorityCertificates()
        tls = api.BSLOpenSSLSecureConnection(None, ca)
        self.assertIs(tls.get_member('CertificationAuthorityCertificates'), ca)
        self.assertIsNone(tls.get_member('СертификатКлиента'))
        self.assertIs(type_of(tls), BSLType.OPENSSL_SECURE_CONNECTION)
        self.assertIs(type_of(ca), BSLType.OS_CA_CERTIFICATES)
        with self.assertRaises(ValueError): tls.set_member('ClientCertificate', None)
        with self.assertRaises(ValueError): tls.get_member('_context')

    def test_https_default_port_properties_and_explicit_override(self):
        tls = api.BSLOpenSSLSecureConnection(None, api.BSLOSCertificationAuthorityCertificates())
        c = http.BSLHTTPConnection('example.invalid', secure_connection=tls, user='demo', password='test')
        self.assertEqual(c.get_member('Port'), 443)
        self.assertIs(c.get_member('SecureConnection'), tls)
        self.assertTrue(c.get_member('Защищенное'))
        self.assertEqual(c.get_member('User'), 'demo')
        self.assertEqual(c.get_member('Password'), 'test')
        self.assertEqual(http.BSLHTTPConnection('example.invalid', 8443, secure_connection=tls)._port, 8443)

    def test_file_ca_rejects_absent_empty_nonpem_and_private_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'ca.pem'
            for body in [b'', b'not a certificate', b'-----BEGIN PRIVATE KEY-----\nAAAA\n-----END PRIVATE KEY-----', b'\xff']:
                path.write_bytes(body)
                with self.subTest(body=body), self.assertRaises((ValueError, UnicodeError)):
                    api.BSLFileCertificationAuthorityCertificates(str(path))
            with self.assertRaises(ValueError): api.BSLFileCertificationAuthorityCertificates(str(path.parent))
            with self.assertRaises(ValueError): api.BSLFileCertificationAuthorityCertificates(str(path / 'absent'))

    def test_ca_encryption_and_size_refused_before_parsing(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'ca.pem'; path.write_bytes(b'12345')
            with mock.patch.object(api, '_open_regular') as opened:
                with self.assertRaises(ValueError): api.BSLFileCertificationAuthorityCertificates(str(path), 'password')
                opened.assert_not_called()
            with mock.patch.object(api, 'MAX_CERTIFICATE_BYTES', 4):
                with self.assertRaises(ValueError): api.BSLFileCertificationAuthorityCertificates(str(path))

    def test_explicit_proxy_and_protocol_getters(self):
        proxy = api.BSLInternetProxy(False)
        self.assertEqual(proxy.server('http'), '')
        self.assertEqual(proxy.port('https'), 0)
        proxy.set('HTTPS', '127.0.0.1', Decimal(3128), 'proxy-user', 'proxy-pass', False)
        self.assertEqual(proxy.server('https'), '127.0.0.1')
        self.assertEqual(proxy.port('https'), 3128)
        self.assertEqual(proxy.user('https'), 'proxy-user')
        self.assertEqual(proxy.password('https'), 'proxy-pass')
        self.assertFalse(proxy.use_os_authentication('https'))
        self.assertIs(type_of(proxy), BSLType.INTERNET_PROXY)
        self.assertIs(http.BSLHTTPConnection('example.invalid', proxy=proxy).get_member('Proxy'), proxy)

    def test_proxy_atomic_set_and_protocol_isolation(self):
        proxy = api.BSLInternetProxy(); proxy.set('http', 'localhost', 8080)
        before = proxy._settings('http')
        for kwargs in [dict(port=0), dict(server='http://wrong'), dict(user='a:b'), dict(use_os_authentication=True)]:
            args = dict(protocol='http', server='localhost', port=3128); args.update(kwargs)
            with self.assertRaises(ValueError): proxy.set(**args)
            self.assertIs(proxy._settings('http'), before)
        self.assertIsNone(proxy._settings('https'))
        proxy.set('http', 'localhost')
        self.assertEqual(proxy.port('http'), 80)

    def test_proxy_environment_automatic_and_other_protocols_refused(self):
        for value in (True, 1, 'false'):
            with self.assertRaises(ValueError): api.BSLInternetProxy(value)
        proxy = api.BSLInternetProxy()
        for protocol in ('ftp', 'socks5', None, 'http://'):
            with self.assertRaises(ValueError): proxy.set(protocol, 'localhost')
        with self.assertRaises(ValueError): proxy.set_member('BypassProxyOnLocal', True)

    def test_credentials_use_explicit_valid_text_and_basic_is_utf8(self):
        self.assertEqual(api.credentials(), ('', ''))
        self.assertIsNone(api.basic_authorization('', ''))
        self.assertEqual(api.basic_authorization('demo', 'test'), 'Basic ZGVtbzp0ZXN0')
        self.assertEqual(api.basic_authorization('ю', 'я'), 'Basic 0Y460Y8=')
        self.assertEqual(api.credentials('u', 'x'*4097), ('u','x'*4097))
        for args in [('bad:name', ''), ('', 'password'), ('a\r\nb', 'x'), ('u', '\x00'), (True, '')]:
            with self.subTest(args=args), self.assertRaises(ValueError): api.credentials(*args)

    def test_server_name_idna_ipv6_and_authority(self):
        self.assertEqual(api.server_name('пример.рф'), 'xn--e1afmkfd.xn--p1ai')
        self.assertEqual(api.server_name('[::1]'), '::1')
        self.assertEqual(api.authority('::1', 443), '[::1]:443')
        for name in ('host:80', 'https://host', 'host/path', 'user@host', 'x\t', '[bad]', 'fe80::1%eth0'):
            with self.subTest(name=name), self.assertRaises(ValueError): api.server_name(name)

    def test_conflicting_or_forbidden_auth_headers_precede_connection(self):
        headers = BSLMap(); headers.insert('Authorization', 'Bearer synthetic-token')
        request = http.BSLHTTPRequest('/', headers)
        with mock.patch.object(http, '_Connection') as transport:
            with self.assertRaises(ValueError): http.BSLHTTPConnection('example.invalid', user='demo').get(request)
            headers.delete('Authorization'); headers.insert('Proxy-Authorization', 'Basic synthetic')
            with self.assertRaises(ValueError): http.BSLHTTPConnection('example.invalid').get(request)
            transport.assert_not_called()

    def test_connect_reader_preserves_strict_line_endings(self):
        parse = http.http.client.parse_headers
        fields = parse(http._ConnectHeaderReader(io.BytesIO(b'X-Test: ok\r\n\r\n')))
        self.assertEqual(fields.items(), [('X-Test', 'ok')])
        for wire in (b'X-Test: bad\n\n', b'X-Test: bad\r\n folded\r\n\r\n',
                     b'X-Test: missing end\r\n'):
            with self.subTest(wire=wire), self.assertRaises(ValueError):
                parse(http._ConnectHeaderReader(io.BytesIO(wire)))

    def test_bilingual_bsl_types_properties_and_optional_holes(self):
        output = []
        Interpreter(output.append).execute('''
Ca=New СертификатыУдостоверяющихЦентровОС;
Tls=New OpenSSLSecureConnection(,Ca);
P=New ИнтернетПрокси(Ложь); P.Установить("https","localhost",3128,,,Ложь);
C=New HTTPConnection("example.invalid",,,,P,,Tls);
Message(TypeOf(Tls)=Type("ЗащищенноеСоединениеOpenSSL"));
Message(TypeOf(P)=Type("InternetProxy")); Message(P.Порт("https"));
Message(C.Port); Message(C.IsSecure); Message(Tls.СертификатКлиента=Undefined);
''')
        self.assertEqual(output, ['Да', 'Да', '3\xa0128', '443', 'Да', 'Да'])

    def test_new_objects_do_not_gain_codecs_or_host_reflection(self):
        vm = Interpreter(lambda _: None)
        vm.execute('P=New InternetProxy(False); Ca=New OSCertificationAuthorityCertificates; Tls=New OpenSSLSecureConnection(,Ca);')
        for code in ('ValueToStringInternal(P)', 'ValueToStringInternal(Ca)', 'ValueToStringInternal(Tls)', 'Tls._context()', 'P._protocols', 'Ca._context()'):
            with self.subTest(code=code), self.assertRaises(BSLError): vm.execute(code)

    def test_direct_passive_settings_never_open_trust_stores_files_or_transport(self):
        vm = Interpreter(lambda _: None)
        self.addCleanup(vm.close)
        vm.variables['fileca'] = object.__new__(api.BSLFileCertificationAuthorityCertificates)
        with (mock.patch.object(api.ssl, 'SSLContext') as context,
              mock.patch.object(api, '_open_regular') as open_file,
              mock.patch.object(http, '_Connection') as transport):
            plan = vm.prepare("""
                Ca=New OSCertificationAuthorityCertificates;
                Tls=New ЗащищенноеСоединениеOpenSSL(,Ca);
                P=New InternetProxy; P.Set("https","localhost",3128);
                C=New HTTPConnection("example.invalid",,,,P,,Tls);
                Returned=Tls.CertificationAuthorityCertificates;
                Proxy=C.Proxy; Secure=C.SecureConnection;
            """)
            generated = plan._plan.generated_source
            for cls in ('BSLOSCertificationAuthorityCertificates', 'BSLOpenSSLSecureConnection', 'BSLInternetProxy'):
                self.assertIn('_New_' + cls + '(_direct_settings_context=', generated)
            vm.execute_prepared(plan)
            paths = []
            file_vm = Interpreter(allow_extensions=True)
            self.addCleanup(file_vm.close)
            file_vm.register_function('FilePath', lambda: paths.append('evaluated') or 'unused.pem')
            for constructor in ('FileCertificationAuthorityCertificates',
                                'СертификатыУдостоверяющихЦентровФайл'):
                with self.subTest(constructor=constructor):
                    with self.assertRaisesRegex(BoundaryViolation, 'unregistered host service'):
                        vm.execute(f'New {constructor}("unused.pem")')
                    with self.assertRaisesRegex(BoundaryViolation, 'unregistered host service'):
                        file_vm.execute(f'New {constructor}(FilePath())')
                    self.assertEqual(paths, [])
            for code in ('New OpenSSLSecureConnection(,FileCa)',
                         'New OpenSSLSecureConnection(Undefined,Undefined)'):
                with self.subTest(code=code), self.assertRaises(BSLError):
                    vm.execute(code)
            context.assert_not_called()
            open_file.assert_not_called()
            transport.assert_not_called()
        self.assertIs(vm.variables['ca'], vm.variables['returned'])
        self.assertIs(vm.variables['p'], vm.variables['proxy'])
        self.assertIs(vm.variables['tls'], vm.variables['secure'])

    def test_direct_settings_cannot_be_used_in_another_owner(self):
        first, second = Interpreter(), Interpreter()
        self.addCleanup(first.close)
        self.addCleanup(second.close)
        first.execute('P=New InternetProxy; Ca=New OSCertificationAuthorityCertificates;')
        for name in ('p', 'ca'):
            second.variables[name] = first.variables[name]
        with self.assertRaises(BoundaryViolation):
            second.execute('P.Set("http","localhost");')
        with self.assertRaises(BoundaryViolation):
            second.execute('Tls=New OpenSSLSecureConnection(,Ca);')
        self.assertEqual(first.execute('P.Port("http")'), 0)

    def test_connection_cannot_adopt_settings_from_another_interpreter(self):
        owner, other = Interpreter(), Interpreter()
        self.addCleanup(other.close)
        self.addCleanup(owner.close)
        owner.execute('P=New InternetProxy;')
        other.variables['p'] = owner.variables['p']
        with self.assertRaises(BoundaryViolation):
            other.execute('C=New HTTPConnection("example.invalid",,,,P);')
        self.assertNotIn('c', other.variables)

    def test_proxy_procedure_expression_and_required_holes_guard_side_effects(self):
        vm = Interpreter(lambda _: None, allow_extensions=True); vm.execute('P=New InternetProxy(False);')
        calls = []; vm.register_function('Effect', lambda: calls.append(1) or 'http')
        for code in ('x=P.Set(Effect(),"localhost");', 'P.Set(,"localhost");', 'P.Set("http",,80);'):
            with self.subTest(code=code), self.assertRaises(BSLError): vm.execute(code)
        self.assertEqual(calls, [])


if __name__ == '__main__': unittest.main()
