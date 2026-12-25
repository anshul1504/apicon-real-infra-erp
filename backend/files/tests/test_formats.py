"""Supporting documents in every common office format; macro / unknown content refused."""
import io
import zipfile

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from core.services import DomainError
from files.api import validate_file, DOC_TYPES


def ooxml(part, extra=()):
    b = io.BytesIO()
    with zipfile.ZipFile(b, 'w') as z:
        z.writestr('[Content_Types].xml', '<Types/>'); z.writestr(f'{part}document.xml', '<x/>')
        for n in extra: z.writestr(n, 'x')
    return b.getvalue()


@pytest.mark.parametrize('name,data,mime', [
    ('boq.xlsx', ooxml('xl/'), 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'),
    ('letter.docx', ooxml('word/'), 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'),
    ('gad.dwg', b'AC1032' + b'\0' * 64, 'image/vnd.dwg'),
    ('pour.mp4', b'\0\0\0\x18ftypmp42' + b'\0' * 64, 'video/mp4'),
    ('levels.csv', 'Chainage,RL\n0+100,101.25\n'.encode(), 'text/csv'),
], ids=['xlsx', 'docx', 'dwg', 'mp4', 'csv'])  # stable ids: zip bytes carry a timestamp, so byte-based ids differ between xdist workers
def test_office_cad_video_csv_accepted(name, data, mime):
    assert validate_file(SimpleUploadedFile(name, data))[0] == mime


def test_macro_office_and_unknown_files_refused():
    with pytest.raises(DomainError):
        validate_file(SimpleUploadedFile('boq.xlsx', ooxml('xl/', ['xl/vbaProject.bin'])))
    with pytest.raises(DomainError):
        validate_file(SimpleUploadedFile('run.exe', b'MZ' + b'\0' * 64))
    with pytest.raises(DomainError):
        validate_file(SimpleUploadedFile('fake.docx', b'PK\x03\x04garbage'))
    assert {'measurement', 'payment_proof', 'drawing', 'site_video', 'mom'} <= set(DOC_TYPES)
