from concurrent.futures import Future
from unittest.mock import Mock, patch

import pytest

from omerofrontend.middle_ware import MiddleWare


def test_connection_is_opened_only_when_worker_starts():
    middleware = MiddleWare(Mock())
    middleware._executor.shutdown(wait=True)
    middleware._executor = Mock()
    future = Future()
    middleware._executor.submit.return_value = future
    middleware._store_and_handle_temp_files = Mock(return_value=Mock())
    middleware._handle_image_imports = Mock(return_value=([1], "path"))
    file = Mock(filename="image.czi")
    file.filename = "image.czi"

    with patch("omerofrontend.middle_ware.OmeroConnection") as connection, \
         patch("omerofrontend.middle_ware.ServerEventManager.send_staging_event"):
        assert middleware.import_files([file], {}, "user", "group", "token") == (True, "")
        connection.assert_not_called()
        func, *args = middleware._executor.submit.call_args.args
        assert func(*args) == ([1], "path")
        connection.assert_called_once()
        assert middleware._handle_image_imports.call_args.args[-1] is connection.return_value


def test_connection_failure_propagates_from_worker():
    middleware = MiddleWare(Mock())
    middleware._executor.shutdown(wait=True)
    middleware._handle_image_imports = Mock()
    with patch("omerofrontend.middle_ware.OmeroConnection", side_effect=ConnectionError("offline")):
        with pytest.raises(ConnectionError, match="offline"):
            middleware._timed_handle_image_imports("attempt", 0, Mock(), {}, "user", "group", "token")
    middleware._handle_image_imports.assert_not_called()


def test_completion_callbacks_are_bound_to_their_own_jobs():
    middleware = MiddleWare(Mock())
    middleware._executor.shutdown(wait=True)
    middleware._remove_temp_files = Mock()
    first, second = Future(), Future()
    first.set_result(([1], "first"))
    second.set_result(([2], "second"))
    first_file, second_file = Mock(), Mock()
    middleware._safe_add_future_filedata_context(first, first_file)
    middleware._safe_add_future_filedata_context(second, second_file)
    first_done, second_done = Mock(), Mock()
    with patch("omerofrontend.middle_ware.ServerEventManager.send_success_event"):
        middleware._future_complete_callback(second, done_callback=second_done)
        middleware._future_complete_callback(first, done_callback=first_done)
    first_done.assert_called_once_with([1], True)
    second_done.assert_called_once_with([2], True)
    assert middleware._remove_temp_files.call_count == 2
