"""Exercise HTTP handling and the macOS trust fallback without external calls."""
import io
import ssl
import subprocess
import sys
import tempfile
import unittest
import urllib.error
import urllib.request
from email.message import Message
from pathlib import Path
from unittest.mock import patch
from urllib.response import addinfourl

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import common
import doctor

URL = "https://example.test/jobs"
PEM = b"-----BEGIN CERTIFICATE-----\nexample\n-----END CERTIFICATE-----\n"


class TestHttpGet(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.data = Path(temp.name)
        self.start(patch.dict("os.environ", {"JOB_DATA_DIR": temp.name}))
        self.start(patch.object(common.sys, "platform", "darwin"))
        self.start(patch.object(urllib.request, "_opener", None))
        self.export = self.start(patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0, PEM, b"")))
        self.ssl = self.start(patch.object(ssl, "create_default_context"))
        self.transport = self.start(patch.object(urllib.request.HTTPSHandler, "https_open", autospec=True))
        self.transport.side_effect = self.respond
        self.requests = []
        self.redirect = ""
        self.always_fail = False

    def start(self, mock):
        self.addCleanup(mock.stop)
        return mock.start()

    def respond(self, handler, request):
        context = handler._context
        self.requests.append((request, context))
        if context is not self.ssl.return_value or self.always_fail:
            raise urllib.error.URLError(ssl.SSLCertVerificationError(1, "certificate verify failed"))
        headers = Message()
        if self.redirect and request.full_url == URL:
            headers["Set-Cookie"] = "session=test; Path=/"
            headers["Location"] = self.redirect
            response = addinfourl(io.BytesIO(), headers, request.full_url, 302)
        else:
            response = addinfourl(io.BytesIO(b"vacancy"), headers, request.full_url, 200)
        response.msg = "test"
        return response

    def test_cached_bundle_and_doctor_hint(self):
        self.assertIsNone(doctor.macos_tls_hint())
        for _ in range(2):
            self.assertEqual(common.http_get(URL), (200, "vacancy"))
        self.assertEqual([ctx is self.ssl.return_value for _, ctx in self.requests], [False, True] * 2)
        self.assertEqual([call.args[0] for call in self.export.call_args_list], [
            ["/usr/bin/security", "find-certificate", "-a", "-p", keychain] for keychain in (
                "/System/Library/Keychains/SystemRootCertificates.keychain",
                "/Library/Keychains/System.keychain")])
        bundle = self.data / ".cache" / "macos-ca-bundle.pem"
        self.assertEqual(bundle.read_bytes(), PEM * 2)
        self.assertEqual(self.ssl.return_value.load_verify_locations.call_args.kwargs, {"cafile": str(bundle)})
        self.assertIn("macOS keychain", doctor.macos_tls_hint())

    def test_default_trust_failure_is_retried_at_most_once(self):
        self.always_fail = True
        self.assertEqual(common.http_get(URL)[0], 0)
        self.assertEqual(len(self.requests), 2)

    def test_no_export_for_non_macos_or_other_errors(self):
        with patch.object(common.sys, "platform", "linux"):
            self.assertEqual(common.http_get(URL)[0], 0)
        self.transport.side_effect = urllib.error.URLError("timeout")
        self.assertEqual(common.http_get(URL), (0, "<urlopen error timeout>"))
        self.export.assert_not_called()
        self.ssl.assert_not_called()

    def test_failed_keychain_exports_leave_no_cached_bundle(self):
        self.export.return_value = subprocess.CompletedProcess([], 1, b"", b"test failure")
        status, error = common.http_get(URL)
        self.assertEqual(status, 0)
        self.assertIn("macOS system keychains", error)
        self.assertEqual(len(self.requests), 1)
        self.assertFalse(common.macos_ca_bundle().exists())
        self.ssl.assert_not_called()

    def test_retry_preserves_redirect_policies(self):
        self.redirect = "https://other.test/jobs"
        for options in ({"follow_redirects": False}, {"redirect_ok": lambda url: url == URL}):
            with self.subTest(options=options):
                self.requests.clear()
                self.assertEqual(common.http_get(URL, **options), (302, ""))
                self.assertEqual([req.full_url for req, _ in self.requests], [URL, URL])
        self.requests.clear()
        self.assertEqual(common.http_get(URL, redirect_ok=lambda url: url == self.redirect), (200, "vacancy"))
        self.assertEqual([req.full_url for req, _ in self.requests], [URL, URL, self.redirect])

    def test_retry_preserves_custom_opener_handlers_and_cookie_jar(self):
        seen = []

        class Pacing(urllib.request.BaseHandler):
            def https_request(self, req):
                seen.append(req.full_url)
                return req

        self.redirect = "https://example.test/next"
        pacing = Pacing()
        cookies = urllib.request.HTTPCookieProcessor()
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), pacing, cookies)
        self.assertEqual(common.http_get(URL, opener=opener), (200, "vacancy"))
        self.assertEqual(seen, [URL, URL, self.redirect])
        self.assertEqual(self.requests[-1][0].get_header("Cookie"), "session=test")
        self.assertIs(pacing.parent, opener)
        self.assertIs(cookies.parent, opener)
        self.assertEqual([cookie.value for cookie in cookies.cookiejar], ["test"])

    def test_challenge_status_preserves_error_body_without_retry(self):
        for status in (403, 429):
            self.transport.side_effect = urllib.error.HTTPError(URL, status, "test", {}, io.BytesIO(b"Access denied"))
            self.assertEqual(common.http_get(URL), (status, "Access denied"))
        self.export.assert_not_called()
