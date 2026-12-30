"""Exercise the installed wheel via real Django WSGI and ASGI servers."""

import os
import socket
import subprocess
import threading
from pathlib import Path
from secrets import token_urlsafe
from wsgiref.simple_server import make_server
from zipfile import ZipFile

import django
import pytest
import requests
import uvicorn
from django.conf import settings
from django.contrib import admin
from django.core.asgi import get_asgi_application
from django.core.wsgi import get_wsgi_application
from django.urls import path

from django_streaming_zip import build_directory_zip_response

settings.configure(ROOT_URLCONF=__name__, SECRET_KEY=token_urlsafe(), ALLOWED_HOSTS=["127.0.0.1"])
ICONS = Path(admin.__file__).parent / "static/admin/img"
SOURCE = Path(django.__file__).parent
started = threading.Event()
finished = threading.Event()


def icons(request):
    return build_directory_zip_response(request, ICONS, lambda cancelled: ICONS.glob("icon-*link.svg"))


def source(request):
    def files(cancelled):
        started.set()
        for item in SOURCE.rglob("*"):
            if cancelled.is_set():
                return
            if item.is_file():
                yield item
        finished.set()

    return build_directory_zip_response(request, SOURCE, files)


urlpatterns = [path("icons/", icons), path("source/", source)]


@pytest.fixture(params=["wsgi", "asgi"])
def server(request):
    host = "127.0.0.1"
    if request.param == "wsgi":
        with make_server(host, 0, get_wsgi_application()) as httpd:
            thread = threading.Thread(target=httpd.serve_forever)
            thread.start()
            try:
                yield f"http://{host}:{httpd.server_port}"
            finally:
                httpd.shutdown()
                thread.join()
    else:
        # Bind before starting the server to avoid a port-selection race.
        with socket.socket() as listener:
            listener.bind((host, 0))
            listener.listen()
            app = uvicorn.Server(uvicorn.Config(get_asgi_application(), lifespan="off"))
            thread = threading.Thread(target=app.run, kwargs={"sockets": [listener]})
            thread.start()
            try:
                yield f"http://{host}:{listener.getsockname()[1]}"
            finally:
                app.should_exit = True
                thread.join()


def test_directory_zip_download(server, tmp_path):
    url = f"{server}/icons/"
    saved = tmp_path / "img.zip"
    with requests.get(url, timeout=15, stream=True) as response, saved.open("wb") as output:
        assert response.status_code == 200
        assert response.headers["Content-Type"] == "application/zip"
        assert response.headers["Content-Disposition"] == 'attachment; filename="img.zip"'
        assert response.headers["X-Accel-Buffering"] == "no"
        for chunk in response.iter_content(65536):
            output.write(chunk)
    with ZipFile(saved) as archive:
        expected = {f"img/{icon.name}": icon for icon in ICONS.glob("icon-*link.svg")}
        assert expected and sorted(archive.namelist()) == sorted(expected)
        for name, icon in expected.items():
            assert archive.read(name) == icon.read_bytes()
    if (out := os.getenv("SCREENSHOT_DIR")) and response.headers["Server"].lower() == "uvicorn":
        subprocess.run(["bash", Path(__file__).with_name("screenshots.sh"), url, Path(out).resolve()], cwd=tmp_path, check=True)


def test_directory_zip_close_stops_producer(server):
    url = f"{server}/source/"
    started.clear()
    finished.clear()
    head = requests.head(url, timeout=15)
    assert head.status_code == 200
    assert head.headers["Content-Disposition"] == 'attachment; filename="django.zip"'
    assert head.content == b"" and not started.is_set()
    with requests.get(url, stream=True, timeout=15) as response:
        # Hold the iterator until the client explicitly disconnects.
        chunks = response.iter_content(65536)
        assert next(chunks).startswith(b"PK") and started.is_set()
        producers = [thread for thread in threading.enumerate() if thread.name == "zip-stream-django"]
        assert len(producers) == 1
    chunks.close()
    producers[0].join(timeout=5)
    assert not producers[0].is_alive()
    assert not finished.is_set()
