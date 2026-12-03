import os
import errno
import tempfile
import uuid
from pathlib import PurePosixPath
import shutil
from typing import Callable, Optional
from werkzeug.datastructures import FileStorage
from common import logger
from common import conf
from common.file_data import FileData
from common import czi_pyramidizer
from common import image_funcs
from omerofrontend.exceptions import GeneralError, ImageNotSupported, OutOfDiskError, StagingError

TempProgressCallback = Optional[Callable[[str, int], None]]  # Define a type for the progress callback

class TempFileHandler:

    @staticmethod
    def _get_file_size(file: FileStorage) -> int:
        if file.content_length is not None and file.content_length > 0:
            return int(file.content_length)

        stream = file.stream
        if not stream.seekable():
            return 0

        current_pos = stream.tell()
        stream.seek(0, os.SEEK_END)
        size = stream.tell()
        stream.seek(current_pos)
        return int(size)
    
    def check_and_store_tempfiles(self, files: list[FileStorage], username: str, temp_cb: TempProgressCallback) -> FileData:
        filePaths = []
        fileSizes = []
        fileNames = []
        logger.info("in startImport")
        jobs_root = os.path.join(conf.UPLOAD_FOLDER, ".jobs")
        try:
            os.makedirs(jobs_root, exist_ok=True)
            job_dir = tempfile.mkdtemp(prefix="upload-", dir=jobs_root)
        except OSError as error:
            if error.errno in (errno.ENOSPC, getattr(errno, "EDQUOT", -1)):
                raise OutOfDiskError(message="Temporary storage is full or over quota") from error
            raise StagingError(message="Unable to create staging directory; check server logs") from error
        try:
            for file in files:
                if file.filename is None:
                    raise GeneralError(None,f"Got file without filename! {file}")
                relative = PurePosixPath(file.filename.replace("\\", "/"))
                if relative.is_absolute() or not relative.parts or any(part in ("..", ".") or ":" in part for part in relative.parts):
                    raise GeneralError(file.filename, "Invalid upload path")
                if not image_funcs.is_supported_format(file.filename):
                    raise ImageNotSupported(file.filename)
                target = os.path.normcase(os.path.join(job_dir, *relative.parts))
                if target in {os.path.normcase(path) for path in filePaths}:
                    raise GeneralError(file.filename, "Duplicate path in fileset")
                result, filepath, filesize = self._store_temp_file(file, file.filename, username, temp_cb, job_dir)
                if not result:
                    raise GeneralError(None, "Unable to store temporary file")
                fileNames.append(relative.as_posix())
                filePaths.append(filepath)
                fileSizes.append(filesize)
        except Exception:
            shutil.rmtree(job_dir, ignore_errors=True)
            raise

        fileData = FileData(fileNames)
        fileData.setUserName(username)
        fileData.setFileSizes(fileSizes)
        fileData.setTempFilePaths(filePaths)
        fileData.staging_directory = job_dir
        first_name = fileNames[0].replace("\\", "/") if fileNames else ""
        fileData.upload_folder = os.path.basename(os.path.dirname(first_name)) or username
        
        return fileData
    
    
    def _store_temp_file(self, file: FileStorage, filename: str, username: str, temp_cb: TempProgressCallback, job_dir: Optional[str] = None):
        
        def call_if_not_none(cb, fname, data):
            return cb(fname, data) if cb is not None else None
        
        file_path = ""
        partial_path = ""
        try:
            if job_dir is None:
                file_path = self._create_user_temp_dir(filename, username)
            else:
                relative = PurePosixPath(filename.replace("\\", "/"))
                file_path = os.path.join(job_dir, *relative.parts)
                os.makedirs(os.path.dirname(file_path), exist_ok=True)
            partial_path = file_path + ".partial-" + uuid.uuid4().hex
            stream = file.stream
            if stream.seekable():
                stream.seek(0)
            file_size = self._get_file_size(file)
            if stream.seekable():
                stream.seek(0)
            call_if_not_none(temp_cb,filename,0)
            # Save file to temporary directory
            if file_size <= conf.MAX_SIZE_FULL_UPLOAD or not conf.USE_CHUNK_READ_ON_LARGE_FILES:
                logger.debug(f"File {filename} is smaller than {conf.MAX_SIZE_FULL_UPLOAD / (1024 * 1024)} MB. Full upload will be used.")
                file.save(partial_path)
                call_if_not_none(temp_cb, filename, 100)

            else:        
                logger.debug(f"File {filename} is larger than {conf.MAX_SIZE_FULL_UPLOAD / (1024 * 1024)} MB. Chunked upload will be used.")
                tot = 0
                with open(partial_path, 'wb') as f:
                    while chunk := file.stream.read(conf.CHUNK_SIZE):
                        tot += len(chunk)
                        f.write(chunk)
                        if file_size > 0:
                            call_if_not_none(temp_cb, filename, (tot / file_size) * 100)
                        #logger.debug(f"storing {tot} of {file_size} ")
                if file_size <= 0:
                    call_if_not_none(temp_cb, filename, 100)

            # Some request streams do not expose a reliable content length.
            # Always trust on-disk size after save to avoid zero-size metadata.
            file_size = os.path.getsize(partial_path)
            os.replace(partial_path, file_path)
            partial_path = ""
        except Exception as e:
            logger.error(f"Error in _store_temp_file: {type(e).__name__}: {e}")
            if isinstance(e, OSError) and e.errno in (errno.ENOSPC, getattr(errno, "EDQUOT", -1)):
                raise OutOfDiskError(filename, partial_path, "Temporary storage is full or over quota") from e
            raise StagingError(filename, partial_path, "Unable to stage file; check server logs") from e
    
        return True, file_path, file_size

    def _remove_temp_files(self,fileData : FileData):
        if fileData.staging_directory:
            job_dir = os.path.realpath(fileData.staging_directory)
            jobs_root = os.path.realpath(os.path.join(conf.UPLOAD_FOLDER, ".jobs"))
            if os.path.dirname(job_dir) != jobs_root or not os.path.basename(job_dir).startswith("upload-"):
                raise ValueError("Invalid upload staging directory")
            shutil.rmtree(job_dir, ignore_errors=False)
            return
        for f in fileData.getTempFilePaths():
            self.remove_temp_file_by_path(f)
        #     if os.path.exists(f):
        #         logger.info(f"Deleting temporary file: {f}")
        #         os.remove(f)
        #     else:
        #         logger.info(f"Temporary file {f} does not exist, unable to remove")

        if not fileData.hasConvertedFileName():
            return
        
        cf = fileData.getConvertedFileName()
        basePath = fileData.getBasePath()
        cfile = os.path.join(basePath,cf)
        if os.path.exists(cfile):
            logger.info(f"Deleting converted files file: {cfile}")
            os.remove(cfile)
        else:
            logger.info(f"Unable to remove converted temp file: {cfile} since it did not exist (perhaps not converted at all?)")

        main_temp_path = fileData.getMainFileTempPath()
        if main_temp_path and fileData.getMainFileExtension().lower() == "czi":
            pyramidized_path = czi_pyramidizer.default_pyramidized_path(main_temp_path)
            if os.path.normpath(pyramidized_path) != os.path.normpath(main_temp_path):
                self.remove_temp_file_by_path(pyramidized_path)
            
    def remove_temp_file_by_path(self, filepath: str):
        if os.path.exists(filepath):
            logger.info(f"Deleting temporary file: {filepath}")
            os.remove(filepath)
        else:
            logger.info(f"Temporary file {filepath} does not exist, unable to remove")

       
    def _create_user_temp_dir(self, filename: str, username: str) -> str:
          # Create subdirectories if needed
        user_ul_folder = conf.UPLOAD_FOLDER + "/" + username
        file_path = os.path.join(user_ul_folder, *os.path.split(filename))
        os.makedirs(os.path.dirname(file_path), exist_ok=True)
        return file_path
    
    def _delete_user_upload_dir(self, username: str):
        user_ul_folder = conf.UPLOAD_FOLDER + "/" + username
        if os.path.exists(user_ul_folder):
            shutil.rmtree(user_ul_folder)
