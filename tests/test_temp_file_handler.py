import os
import errno
import io
from unittest.mock import patch
import pytest
from omerofrontend.temp_file_handler import TempFileHandler
from common.logger import logging
from common import conf
from omerofrontend.exceptions import ImageNotSupported, GeneralError, OutOfDiskError, StagingError
from werkzeug.datastructures import FileStorage
from common.file_data import FileData

class TestTempFileHandler:

    @classmethod
    def setup_class(cls):
        cls.tfh = TempFileHandler()
        logging.getLogger().info(f"Starting {cls.__name__}")
        
    @classmethod
    def teardown_class(cls):
        logging.getLogger().info(f"Stopping {cls.__name__}")
        
    
    def test_store_file_ok(self):
        czi_path = 'tests/data/test_image.czi'
        username: str = "ragnar"
         # Open the file in binary mode
        with open(czi_path, 'rb') as f:
            czi_filestorage = FileStorage(
            stream=f,
            filename=czi_path,           # You can set this to whatever name you want
            content_type='application/octet-stream')  # Generic binary; adjust if you know the specific MIME type

            fd: FileData = self.tfh.check_and_store_tempfiles([czi_filestorage], username, None)

            assert(fd.getUserName() == username)
            fsize = os.path.getsize(czi_path)
            assert(fd.getFileSizes()[0] == fsize)
            assert(fd.getTotalFileSize() == fsize)
            file_path = fd.getMainFileTempPath()
            assert(fd.getBasePath() == os.path.dirname(file_path))
            assert(os.path.exists(file_path))
            self.tfh._remove_temp_files(fd)


    def test_store_file_nok_file_format(self):
        czi_path = 'tests/data/unsupported.jpg'
        username: str = "ragnar"
         # Open the file in binary mode
        with open(czi_path, 'rb') as f:
            czi_filestorage = FileStorage(
            stream=f,
            filename=czi_path,           # You can set this to whatever name you want
            content_type='application/octet-stream')  # Generic binary; adjust if you know the specific MIME type

            with pytest.raises(ImageNotSupported) as excinfo:  
                self.tfh.check_and_store_tempfiles([czi_filestorage], username, None)
            assert str(excinfo.value) == f"File type is not supported: {czi_path}"

    @pytest.mark.parametrize("error, expected", [
        (OSError(errno.ENOSPC, "no space"), OutOfDiskError),
        (OSError(errno.EACCES, "permission denied"), StagingError),
        (RuntimeError("event service failed"), StagingError),
    ])
    def test_staging_error_classification(self, tmp_path, error, expected):
        file = FileStorage(stream=io.BytesIO(b"image"), filename="image.czi")
        path = str(tmp_path / "image.czi")
        with patch.object(self.tfh, "_create_user_temp_dir", return_value=path), \
             patch.object(file, "save", side_effect=error):
            with pytest.raises(expected) as excinfo:
                self.tfh._store_temp_file(file, "image.czi", "user", None)
        assert excinfo.value.__cause__ is error
        assert excinfo.value.filepath.startswith(path + ".partial-")
        assert isinstance(excinfo.value, OutOfDiskError) == (expected is OutOfDiskError)

    def test_directory_creation_failure_is_not_reported_as_disk_full(self):
        file = FileStorage(stream=io.BytesIO(b"image"), filename="image.czi")
        with patch.object(self.tfh, "_create_user_temp_dir", side_effect=PermissionError(errno.EACCES, "denied")):
            with pytest.raises(StagingError) as excinfo:
                self.tfh._store_temp_file(file, "image.czi", "user", None)
        assert not isinstance(excinfo.value, OutOfDiskError)
        assert excinfo.value.filepath == ""


    def test_store_file_nok_file_name(self):
        czi_path = 'tests/data/test_image.czi'
        username: str = "ragnar"
         # Open the file in binary mode
        with open(czi_path, 'rb') as f:
            czi_filestorage = FileStorage(
            stream=f,
            filename=None,           # You can set this to whatever name you want
            content_type='application/octet-stream')  # Generic binary; adjust if you know the specific MIME type

            czi_filestorage.filename = None
            with pytest.raises(GeneralError) as excinfo:  
                self.tfh.check_and_store_tempfiles([czi_filestorage], username, None)
            assert str(excinfo.value) == f"Got file without filename! {czi_filestorage}"
    
            
    def testf_create_user_temp_dir(self):
        czi_path = 'tests/data/test_image.czi'
        username = "ragnar"
        file_path = self.get_temp_ul_path(username,czi_path)
        
        user_ul_folder = conf.UPLOAD_FOLDER + "/" + username
        fp = os.path.join(user_ul_folder, *os.path.split(czi_path))
        
        assert(file_path == fp)
        assert(os.path.isdir(os.path.dirname(file_path)))
 
    def get_temp_ul_path(self,username: str, file: str):
        return os.path.join(conf.UPLOAD_FOLDER + "/" + username, *os.path.split(file))
    
    def test_remove_temp_files(self):
        czi_path = 'tests/data/test_image.czi'
        username: str = "ragnar"
         # Open the file in binary mode
        with open(czi_path, 'rb') as f:
            czi_filestorage = FileStorage(
            stream=f,
            filename=czi_path,           # You can set this to whatever name you want
            content_type='application/octet-stream')
            fd: FileData = self.tfh.check_and_store_tempfiles([czi_filestorage], username, None)
        
            file_path = fd.getMainFileTempPath()
            self.tfh._remove_temp_files(fd)
            assert(not os.path.exists(file_path))

    def test_same_filename_uses_isolated_directories(self, tmp_path, monkeypatch):
        monkeypatch.setattr(conf, "UPLOAD_FOLDER", str(tmp_path))
        first = FileStorage(stream=io.BytesIO(b"one"), filename="same.czi")
        second = FileStorage(stream=io.BytesIO(b"two"), filename="same.czi")
        a = self.tfh.check_and_store_tempfiles([first], "user", None)
        b = self.tfh.check_and_store_tempfiles([second], "user", None)
        assert a.getMainFileTempPath() != b.getMainFileTempPath()
        assert open(a.getMainFileTempPath(), "rb").read() == b"one"
        assert open(b.getMainFileTempPath(), "rb").read() == b"two"
        self.tfh._remove_temp_files(a)
        assert open(b.getMainFileTempPath(), "rb").read() == b"two"
        self.tfh._remove_temp_files(b)

    @pytest.mark.parametrize("name", ["../escape.czi", "/absolute.czi", "folder/../../escape.czi", "C:\\escape.czi"])
    def test_staging_rejects_escaping_paths(self, tmp_path, monkeypatch, name):
        monkeypatch.setattr(conf, "UPLOAD_FOLDER", str(tmp_path))
        file = FileStorage(stream=io.BytesIO(b"image"), filename=name)
        with pytest.raises(GeneralError):
            self.tfh.check_and_store_tempfiles([file], "user", None)
        assert list((tmp_path / ".jobs").iterdir()) == []
