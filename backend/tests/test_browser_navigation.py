"""Navigation recovery must never accept stale or incomplete application state."""
import unittest
from scripts.browser_navigation import navigate


class NavigationTests(unittest.TestCase):
    def test_timeout_still_requires_new_document_application_and_styles(self):
        calls=[]
        def run(*args):
            calls.append(args)
            if args[0]=='open':raise RuntimeError('Operation timed out')
        result=navigate(run,'http://127.0.0.1:1234')
        self.assertTrue(result['navigation_timeout_recovered'])
        target=calls[0][1];condition=calls[1][2]
        self.assertIn(target,condition)
        self.assertIn('pmAccount',condition)
        self.assertIn('e.sheet',condition)
        self.assertEqual(len(calls),2)

    def test_readiness_failure_and_non_timeout_error_still_fail(self):
        for first_error in (None,RuntimeError('Operation timed out'),RuntimeError('Failed to read (os error 10060)')):
            def run(*args):
                if args[0]=='open' and first_error:raise first_error
                if args[0]=='wait':raise RuntimeError('Fresh page did not become ready')
            with self.assertRaisesRegex(RuntimeError,'Fresh page'):navigate(run,'http://127.0.0.1:1234')
        def failed(*args):raise RuntimeError('Browser connection closed')
        with self.assertRaisesRegex(RuntimeError,'connection closed'):navigate(failed,'http://127.0.0.1:1234')

    def test_confirmed_blank_page_retries_only_one_navigation(self):
        calls=[];waits=0
        def run(*args):
            nonlocal waits
            calls.append(args)
            if args[0]=='wait':
                waits+=1
                if waits==1:raise RuntimeError('Fresh page did not become ready')
            if args[0]=='eval':return {'result':{'url':'about:blank'}}
        result=navigate(run,'http://127.0.0.1:1234')
        opens=[args for args in calls if args[0]=='open']
        conditions=[args[2] for args in calls if args[0]=='wait']
        self.assertEqual(len(opens),2)
        self.assertEqual(opens[0],opens[1])
        self.assertEqual(conditions[0],conditions[1])
        self.assertTrue(result['navigation_timeout_recovered'])

    def test_stale_or_missing_diagnostic_never_retries_or_hides_failure(self):
        for diagnostic in (None,{'result':None},{'result':{'url':'http://127.0.0.1:1234/?old'}}):
            calls=[]
            def run(*args):
                calls.append(args)
                if args[0]=='wait':raise RuntimeError('Fresh page did not become ready')
                if args[0]=='eval':return diagnostic
            with self.assertRaisesRegex(RuntimeError,'Fresh page'):navigate(run,'http://127.0.0.1:1234')
            self.assertEqual(sum(args[0]=='open' for args in calls),1)

    def test_blank_page_retry_still_fails_if_application_never_ready(self):
        calls=[]
        def run(*args):
            calls.append(args)
            if args[0]=='wait':raise RuntimeError('Fresh page did not become ready')
            if args[0]=='eval':return {'result':{'url':'about:blank'}}
        with self.assertRaisesRegex(RuntimeError,'Fresh page'):navigate(run,'http://127.0.0.1:1234')
        self.assertEqual(sum(args[0]=='open' for args in calls),2)
