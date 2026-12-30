"""Held-out distribution sources; never use these labels to tune entry selection."""

PACKAGES = {
    "starlette": ("starlette", "1.11.2", "compile_path"),
    "h11": ("h11", "0.16.0", "get_comma_header"),
    "anyio": ("anyio", "4.16.0", "current_time"),
}

QUESTIONS = {
    "starlette": [
        (
            "How is a synchronous request endpoint dispatched to a worker thread?",
            "routing.request_response concurrency.run_in_threadpool",
        ),
        (
            "How does a websocket session delegate exception handling?",
            "routing.websocket_session _exception_handler.wrap_app_handling_exceptions",
        ),
        (
            "How are synchronous exception handlers executed in a thread pool?",
            "_exception_handler.wrap_app_handling_exceptions concurrency.run_in_threadpool",
        ),
        (
            "How is an async callable detected when wrapping a request handler?",
            "routing.request_response _utils.is_async_callable",
        ),
    ],
    "h11": [
        (
            "How are raw header lines checked against the header field pattern?",
            "_readers._decode_header_lines _util.validate",
        ),
        (
            "How are request lines checked while reading from an idle client?",
            "_readers.maybe_read_from_IDLE_client _util.validate",
        ),
        (
            "How is a status line checked while reading a server response?",
            "_readers.maybe_read_from_SEND_RESPONSE_server _util.validate",
        ),
        (
            "How are unparsed header names converted to bytes during normalization?",
            "_headers.normalize_and_validate _util.bytesify",
        ),
    ],
    "anyio": [
        (
            "How does the default worker thread capacity limiter locate the active backend?",
            "to_thread.current_default_thread_limiter _core/_eventloop.get_async_backend",
        ),
        (
            "Where does the operating system signal receiver obtain the event loop backend?",
            "_core/_signals.open_signal_receiver _core/_eventloop.get_async_backend",
        ),
        (
            "How is a task group used to drain output when running a subprocess?",
            "_core/_subprocesses.run_process _core/_tasks.create_task_group",
        ),
        (
            "How does the timeout context manager obtain its cancellation scope from the backend?",
            "_core/_tasks.fail_after _core/_eventloop.get_async_backend",
        ),
    ],
}
