"""Test reporting and cancellation without a GUI dependency."""
import json
from pathlib import Path
from unittest.mock import patch
import zipfile
from acceptance import run_acceptance as runner


def test_junit_requires_one_unskipped_case(tmp_path):
    p=tmp_path/'result.xml'
    for body,expected in [('<testcase/>','passed'),('<testcase><skipped/></testcase>','failed'),('', 'failed'),('<testcase/><testcase/>','failed')]:
        p.write_text('<testsuite>'+body+'</testsuite>',encoding='utf-8')
        assert runner.junit_status(p,0)==expected
    assert runner.junit_status(p,1)=='failed'


def test_cancel_reports_every_selected_case(tmp_path):
    with patch.object(runner,'fingerprint',return_value={'git':{'commit':'test'},'normalized_sha256':{}}), patch.object(runner.subprocess,'run') as child:
        code,archive=runner.run_suite(['gain','fft'],tmp_path,canceled=lambda:True)
        child.assert_not_called()
    assert code==130
    with zipfile.ZipFile(archive) as z:
        assert z.testzip() is None
        data=json.loads(z.read('summary.json'))
        assert [r['status'] for r in data['results']]==['canceled','canceled']
        assert data['source_unchanged_during_run']


def test_fingerprint_normalizes_text_not_binary(tmp_path):
    (tmp_path/'hline').mkdir(); p=tmp_path/'hline'/'a.py'
    p.write_bytes(b'a\r\nb\r\n'); a=runner.fingerprint(tmp_path)
    p.write_bytes(b'a\nb\n'); b=runner.fingerprint(tmp_path)
    assert a['source_sha256']!=b['source_sha256']
    assert a['normalized_sha256']==b['normalized_sha256']
