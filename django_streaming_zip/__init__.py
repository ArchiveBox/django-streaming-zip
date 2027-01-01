"""Stream ZIP downloads from a Django view."""

import asyncio
import os
import queue
import re
import stat
import threading
import time
import zipfile
from collections.abc import Callable, Iterable
from contextlib import suppress
from contextvars import copy_context
from pathlib import Path

from django.core.handlers.asgi import ASGIRequest
from django.http import Http404, HttpRequest, StreamingHttpResponse
from django.utils.http import content_disposition_header


def safe_zip_stem(name: str, fallback_name: str) -> str:
    safe_name = re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip("._-")
    return safe_name or fallback_name


def _resolve_contained_path(root, path):
    # A visible filename can be a link to a hidden file or another directory.
    try:
        resolved = path.resolve(strict=True)
        relative = resolved.relative_to(root)
    except (ValueError, RuntimeError, OSError) as error:
        raise Http404 from error
    if any(part.startswith(".") for part in relative.parts):
        raise Http404
    return resolved


def iter_visible_files(root: Path, cancelled: threading.Event | None = None, *, resolve=_resolve_contained_path):
    """Use this in the file callback for `build_directory_zip_response` to include a whole directory.

    It yields sorted file paths under `root`, skipping hidden entries and links outside the directory.
    Pass the writer's `cancelled` event to stop scanning if the client disconnects.
    """

    if cancelled is not None and cancelled.is_set():
        return
    root = root.resolve()
    for current_root, dirnames, filenames in os.walk(root):
        # Empty directories and denied links never produce ZIP bytes, so queue
        # shutdown cannot stop their metadata reads. Check between entries to
        # release remote storage work as soon as an in-flight call returns.
        if cancelled is not None and cancelled.is_set():
            return
        dirnames[:] = sorted(dirname for dirname in dirnames if not dirname.startswith("."))
        directory = Path(current_root)
        try:
            if directory != root:
                directory = resolve(root, directory)
        except Http404:
            dirnames[:] = []
            continue
        for filename in sorted(name for name in filenames if not name.startswith(".")):
            if cancelled is not None and cancelled.is_set():
                return
            entry = directory / filename
            # os.walk skips directory links but still yields file links; ZIP
            # creation must not dereference those into files outside this tree.
            # As for directory listings, ordinary files need only one lstat;
            # resolving every file repeats the complete FUSE ancestor walk.
            try:
                metadata = entry.lstat()
                if stat.S_ISLNK(metadata.st_mode):
                    metadata = resolve(root, entry).stat()
            except (Http404, OSError):
                continue
            if stat.S_ISREG(metadata.st_mode):
                yield entry


class _StreamingQueueWriter:
    # Expose a write-only file-like object so zipfile can stream into a queue.

    def __init__(self, emit: Callable[[bytes], None]) -> None:
        self.emit = emit
        self.position = 0
        self.aborted = False

    def write(self, data: bytes) -> int:
        if data:
            if not self.aborted:
                self.emit(data)
            self.position += len(data)
        return len(data)

    def tell(self) -> int:
        return self.position

    def flush(self) -> None:
        return None

    def close(self) -> None:
        return None

    def writable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return False


def build_directory_zip_response(
    request: HttpRequest,
    fullpath: Path,
    files: Callable[[threading.Event], Iterable[Path]],
    *,
    fallback_name: str = "download",
) -> StreamingHttpResponse:
    """- The directory name supplies the download filename and root folder. `fallback_name` supplies a name if
      sanitizing the directory name leaves it empty.
    - `X-Accel-Buffering: no` asks Nginx to pass chunks through as they arrive.
    - A file read error interrupts the download so a client can detect an incomplete ZIP.

    The ZIP writer calls `files(cancelled)` in a background thread. Yield only paths under `fullpath` the user
    may download.
    The response sets the cancellation event when it closes so the writer and file scan can stop.
    """
    root_name = safe_zip_stem(fullpath.name, fallback_name)
    head_only = request.method == "HEAD"
    use_async_stream = isinstance(request, ASGIRequest) or "scope" in request.__dict__
    output_queue: queue.Queue[bytes | BaseException | None] = queue.Queue(maxsize=8)
    cancelled = threading.Event()
    initial_chunk_target = 64 * 1024
    initial_chunk_wait = 0.05
    wake_consumer: Callable[[], None] | None = None

    def enqueue(chunk) -> None:
        output_queue.put(chunk)
        if wake_consumer is not None:
            wake_consumer()

    def close_stream() -> None:
        # Wake both a producer blocked on a full queue and an async adapter
        # waiting for its next chunk. Disconnected downloads own no more work.
        cancelled.set()
        output_queue.shutdown(immediate=True)
        if wake_consumer is not None:
            wake_consumer()

    def build_zip() -> None:
        # zipfile wants a write-only file object. Feed those bytes straight into
        # a queue so the response can stream them out as soon as they are ready.
        writer = _StreamingQueueWriter(enqueue)
        try:
            try:
                zip_file = zipfile.ZipFile(writer, mode="w", compression=zipfile.ZIP_DEFLATED, compresslevel=6)
                try:
                    for entry in files(cancelled):
                        if cancelled.is_set():
                            break
                        rel_parts = entry.relative_to(fullpath).parts
                        arcname = Path(root_name, *rel_parts).as_posix()
                        zip_file.write(entry, arcname)
                except BaseException:
                    # Normal ZipFile cleanup writes a valid central directory
                    # even after a failed member. Omit it and preserve the failure.
                    writer.aborted = True
                    with suppress(Exception):
                        zip_file.close()
                    raise
                else:
                    zip_file.close()
            except queue.ShutDown:
                raise
            except Exception as err:  # noqa: BLE001 - forward all producer errors to the HTTP consumer.
                # Catalog and remote backend errors must reach the reader.
                # A sentinel alone would silently return a partial archive.
                enqueue(err)
            finally:
                enqueue(None)
        except queue.ShutDown:
            # Closing the response also interrupts ZIP writes/error delivery.
            pass

    def start_zip() -> None:
        # Starting from the body iterator keeps an abandoned response from
        # launching a producer that no consumer can close.
        threading.Thread(target=copy_context().run, args=(build_zip,), name=f"zip-stream-{root_name}", daemon=True).start()

    def iter_zip_chunks():
        if head_only:
            return
        # Emit a meaningful first chunk quickly so browsers show the download
        # immediately instead of waiting on dozens of tiny ZIP header writes.
        first_chunk = bytearray()
        initial_deadline = time.monotonic() + initial_chunk_wait

        try:
            start_zip()
            while True:
                timeout = max(initial_deadline - time.monotonic(), 0) if len(first_chunk) < initial_chunk_target else None
                try:
                    chunk = output_queue.get(timeout=timeout) if timeout is not None else output_queue.get()
                except queue.Empty:
                    if first_chunk:
                        yield bytes(first_chunk)
                        first_chunk.clear()
                        continue
                    chunk = output_queue.get()

                if chunk is None:
                    if first_chunk:
                        yield bytes(first_chunk)
                    break
                if isinstance(chunk, BaseException):
                    raise chunk
                if len(first_chunk) < initial_chunk_target:
                    first_chunk.extend(chunk)
                    if len(first_chunk) >= initial_chunk_target or time.monotonic() >= initial_deadline:
                        yield bytes(first_chunk)
                        first_chunk.clear()
                    continue
                yield chunk
        except queue.ShutDown:
            return
        finally:
            close_stream()

    async def stream_zip_async():
        if head_only:
            # The transport suppresses HEAD body bytes, but Django would still
            # drive the iterator and compress the entire directory.
            return
        nonlocal wake_consumer
        loop = asyncio.get_running_loop()
        ready = asyncio.Event()
        waiting = False

        def wake():
            # A fast producer doesn't need a callback for every buffered chunk.
            if waiting:
                with suppress(RuntimeError):
                    loop.call_soon_threadsafe(ready.set)

        async def read_chunk():
            nonlocal waiting
            while True:
                # Clear before checking the queue so a concurrent put is
                # either visible here or wakes this wait without an executor.
                ready.clear()
                waiting = True
                try:
                    return output_queue.get_nowait()
                except queue.Empty:
                    await ready.wait()
                finally:
                    waiting = False

        wake_consumer = wake
        first_chunk = bytearray()
        deadline = loop.time() + initial_chunk_wait
        try:
            start_zip()
            while True:
                if first_chunk:
                    try:
                        async with asyncio.timeout_at(deadline):
                            chunk = await read_chunk()
                    except TimeoutError:
                        yield bytes(first_chunk)
                        first_chunk.clear()
                        continue
                else:
                    chunk = await read_chunk()

                if chunk is None:
                    if first_chunk:
                        yield bytes(first_chunk)
                    return
                if isinstance(chunk, BaseException):
                    raise chunk
                if loop.time() < deadline or first_chunk:
                    first_chunk.extend(chunk)
                    if len(first_chunk) >= initial_chunk_target or loop.time() >= deadline:
                        yield bytes(first_chunk)
                        first_chunk.clear()
                else:
                    yield chunk
        except queue.ShutDown:
            return
        finally:
            close_stream()

    response = StreamingHttpResponse(
        stream_zip_async() if use_async_stream else iter_zip_chunks(),
        content_type="application/zip",
    )
    # Django closes responses even when the body iterator was never started.
    response._resource_closers.append(close_stream)
    response.headers["Content-Disposition"] = content_disposition_header(True, f"{root_name}.zip")
    response.headers["X-Accel-Buffering"] = "no"
    return response
