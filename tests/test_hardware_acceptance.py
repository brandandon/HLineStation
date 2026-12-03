import json
import zipfile
from pathlib import Path
import pytest
from acceptance.hardware_common import hardware_allowed, validate_groups, create_run, validate_run, write_json, make_report


def test_hardware_gate():
    assert hardware_allowed('win32',{},True)
    assert not hardware_allowed('win32',{},False)
    assert not hardware_allowed('linux',{},True)
    assert not hardware_allowed('win32',{'CI':'true'},True)
    assert not hardware_allowed('win32',{'GITHUB_ACTIONS':'true'},True)


def test_case_validation():
    assert validate_groups(['acquisition','reconnect'])==['acquisition','reconnect']
    for bad in ([],['unknown'],['acquisition','acquisition']):
        with pytest.raises(ValueError): validate_groups(bad)


def test_report_isolation(tmp_path):
    root=create_run(tmp_path)
    assert validate_run(root)==root.resolve()
    obs=root/'observations'; obs.mkdir()
    (obs/'observation_test.npz').write_bytes(b'test')
    private=root/'private'/'HLineStation'; private.mkdir(parents=True)
    (private/'settings.json').write_text('private settings')
    (private/'calibrations').mkdir(); (private/'calibrations'/'test.npz').write_bytes(b'cal')
    (root/'cancel').touch(); (root/'worker.log').write_text('test log')
    write_json(root/'parent_status.json',{'outcome':'Canceled'})
    archive=make_report(root)
    with zipfile.ZipFile(archive) as z:
        assert z.testzip() is None
        assert set(z.namelist())=={'parent_status.json','worker.log','observations/observation_test.npz','private/HLineStation/calibrations/test.npz'}
        assert json.loads(z.read('parent_status.json'))['outcome']=='Canceled'
    with pytest.raises(FileExistsError): make_report(root)
    with pytest.raises(ValueError): validate_run(tmp_path)
