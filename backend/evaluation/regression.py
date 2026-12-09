"""Isolated full-suite timings, branch coverage and route/test inventory."""
from __future__ import annotations

import argparse
import ast
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',required=True)
    args=parser.parse_args()
    out=Path(args.output).resolve();out.mkdir(parents=True,exist_ok=True)
    records=[]
    class Measured(unittest.TextTestResult):
        def startTest(self,test):
            self.started=time.perf_counter();self.entry={'id':test.id(),'status':'running'}
            super().startTest(test)
        def addSuccess(self,test):self.entry['status']='passed';super().addSuccess(test)
        def addFailure(self,test,err):self.entry['status']='failed';super().addFailure(test,err)
        def addError(self,test,err):self.entry['status']='error';super().addError(test,err)
        def addSkip(self,test,reason):self.entry.update(status='skipped',reason=reason);super().addSkip(test,reason)
        def stopTest(self,test):
            self.entry['duration_ms']=(time.perf_counter()-self.started)*1000
            records.append(self.entry)
            (out/'progress.json').write_text(json.dumps(records,ensure_ascii=False,indent=2),encoding='utf-8')
            super().stopTest(test)
    import coverage
    with tempfile.TemporaryDirectory(prefix='pm-system-regression-') as temp:
        os.environ['PM_DATA_DIR']=temp
        os.environ['PM_SKILLS_DIR']=str(Path(temp)/'skills')
        cov=coverage.Coverage(data_file=str(out/'.coverage'),source=['backend'],branch=True,
            omit=['*/tests/*','*/evaluation/*','*/pptqa/*'])
        cov.start()
        start=time.perf_counter()
        suite=unittest.defaultTestLoader.discover('backend/tests',top_level_dir='.')
        result=unittest.TextTestRunner(verbosity=2,resultclass=Measured).run(suite)
        duration=time.perf_counter()-start
        from backend.main import app
        routes=[{'path':r.path,'methods':sorted(getattr(r,'methods',[])),
                 'handler_module':getattr(getattr(r,'endpoint',None),'__module__',''),
                 'handler':getattr(getattr(r,'endpoint',None),'__name__','')} for r in app.routes]
        cov.stop();cov.save();cov.json_report(outfile=str(out/'coverage.json'))
        report={'tests':result.testsRun,'passed':sum(r['status']=='passed' for r in records),
                'failed':len(result.failures),'errors':len(result.errors),'skipped':len(result.skipped),
                'duration_seconds':duration,'records':records,'routes':routes,
                'coverage_scope':'Own backend code; excludes tests, evaluation, vendored pptqa; child processes not measured',
                'external_models':'Existing regression mocks; not real AI quality tests'}
        (out/'results.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps({k:v for k,v in report.items() if k not in ('records','routes')},ensure_ascii=False))
        return 0 if result.wasSuccessful() else 1


if __name__=='__main__':sys.exit(main())
