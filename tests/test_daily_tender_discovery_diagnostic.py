import importlib.util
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
if __name__=='__main__': unittest.main()
