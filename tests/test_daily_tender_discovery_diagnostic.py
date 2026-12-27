import importlib.util
import json
import pathlib
import unittest
p=pathlib.Path(__file__).parents[1]/'src/modules/daily_tender_run/error_codes.py'
spec=importlib.util.spec_from_file_location('err',p); m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
class DiagnosticTest(unittest.TestCase):
    def test_aggregate(self):
        self.assertIsNone(m.discovery_category_summary([]))
        x=m.discovery_category_summary(['source_unavailable','source_unavailable','source_error'])
        self.assertEqual(x,'discovery_incomplete:v1:source_error=1,source_unavailable=2')
        self.assertEqual(m.public_discovery_error_summary(x),x)
    def test_exception(self):
        for exc,category in [(TimeoutError('private'),'search_timeout'),(ConnectionError('private'),'search_connection_unavailable'),(ValueError('private'),'search_failure')]:
            self.assertEqual(m.discovery_exception_category(exc),category)
    def test_legacy_and_malformed(self):
        for bad in ('original query: secret','eis_discovery_access_hold_v1:{"requires_review":true}','discovery_incomplete:v1:source_error=0','discovery_incomplete:v1:source_error=01','discovery_incomplete:v1:source_error=1,source_error=2','discovery_incomplete:v1:source_error=1,secret=2','discovery_incomplete:v1:source_error=-1','discovery_incomplete:v1:source_error=1234567890'):
            self.assertEqual(m.public_discovery_error_summary(bad),'discovery_incomplete:details_redacted')
    def test_canonical_search_hold_projects_only_bounded_codes(self):
        validate = lambda obs: obs
        for channel, reason in (
            ("public_http", "http_429"),
            ("public_http", "anubis_challenge"),
            ("browser", "captcha_challenge"),
            ("public_http", "tls_error"),
        ):
            observation = {"channel": channel, "reason": reason, "private": "DO_NOT_ECHO"}
            raw = m.DISCOVERY_ACCESS_HOLD_PREFIX + json.dumps(
                {"observation": observation, "requires_review": True},
                sort_keys=True, separators=(",", ":"),
            )
            with self.subTest(channel=channel, reason=reason):
                self.assertEqual(
                    m.public_discovery_error_summary(raw, validate_access_observation=validate),
                    f"discovery_incomplete:access_hold:v1:{channel}:{reason}",
                )
                self.assertEqual(
                    m.public_discovery_error_summary(raw), "discovery_incomplete:details_redacted"
                )

    def test_search_hold_rejects_ambiguous_and_invalid_observations(self):
        bad = "discovery_incomplete:details_redacted"
        for raw in (
            '{"observation":{"channel":"public_http","reason":"http_429"},"requires_review":1}',
            '{"observation":{"channel":"public_http","reason":"http_429"},"requires_review":false}',
            '{"observation":{"channel":"public_http","reason":"http_429"},"requires_review":true,"requires_review":true}',
            '{"observation":{"channel":"soap","reason":"http_429"},"requires_review":true}',
            '{"observation":{"channel":"public_http","reason":"PRIVATE_URI"},"requires_review":true}',
            '{"observation":{"channel":[],"reason":"http_429"},"requires_review":true}',
            '[' * 1003 + ']' * 1003,
            'x' * 2049,
        ):
            with self.subTest(raw=raw[:60]):
                self.assertEqual(
                    m.public_discovery_error_summary(
                        m.DISCOVERY_ACCESS_HOLD_PREFIX + raw,
                        validate_access_observation=lambda obs: obs,
                    ), bad,
                )
        valid = '{"observation":{"channel":"public_http","reason":"http_429"},"requires_review":true}'
        self.assertEqual(
            m.public_discovery_error_summary(
                m.DISCOVERY_ACCESS_HOLD_PREFIX + valid,
                validate_access_observation=lambda obs: None,
            ), bad,
        )

if __name__=='__main__': unittest.main()
