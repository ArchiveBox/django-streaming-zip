# django-streaming-zip

[![Tests](https://github.com/ArchiveBox/django-streaming-zip/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/ArchiveBox/django-streaming-zip/actions/workflows/tests.yml)
![Django 5.2+](https://img.shields.io/badge/Django-5.2%2B-0C4B33?logo=django&logoColor=white)
![Python 3.13+](https://img.shields.io/badge/Python-3.13%2B-306998?logo=python&logoColor=white)

📦 **Start downloading files as a ZIP while Django compresses them.**

- Download selected files or a whole directory.
- Preserve the original folder structure.
- Save disk space by streaming directly to the browser.
- Stop compression when the download ends.

![Downloading monthly earthquake reports with curl](https://raw.githubusercontent.com/ArchiveBox/django-streaming-zip/main/docs/images/download.png)

1. **Install**

   ```sh
   uv add git+https://github.com/ArchiveBox/django-streaming-zip.git
   ```

2. **`views.py`** · download a public directory of reports

   ```python
   from pathlib import Path

   from django.conf import settings
   from django_streaming_zip import build_directory_zip_response, iter_visible_files


   def download(request):
       root = Path(settings.BASE_DIR) / "reports" / "earthquakes"
       return build_directory_zip_response(request, root, lambda cancelled: iter_visible_files(root, cancelled))
   ```

3. **`urls.py`**

   ```python
   from django.urls import path
   from . import views

   urlpatterns = [path("earthquakes/", views.download)]
   ```

```mermaid
flowchart LR
    A["Selected files"] --> B["Compress files as needed"] --> D["ZIP download"]
    D -. Disconnect .-> B
```

**Download CSV files only**

```python
def download(request):
    root = Path(settings.BASE_DIR) / "reports" / "earthquakes"

    def csv_files(cancelled):
        for path in iter_visible_files(root, cancelled):
            if path.suffix.lower() == ".csv":
                yield path

    return build_directory_zip_response(request, root, csv_files)
```

`HEAD` returns the download name and content type.

![Checking the download name and ZIP content type with a HEAD request](https://raw.githubusercontent.com/ArchiveBox/django-streaming-zip/main/docs/images/headers.png)

Save and check the archive from a running Django server.

```sh
curl -fS http://127.0.0.1:8000/earthquakes/ -o earthquakes.zip
unzip -t earthquakes.zip
```

![Checking every member in the downloaded ZIP with unzip](https://raw.githubusercontent.com/ArchiveBox/django-streaming-zip/main/docs/images/unzip.png)

[ArchiveBox downloads](https://github.com/ArchiveBox/ArchiveBox/blob/dev/archivebox/misc/serve_static.py) · [Django StreamingHttpResponse](https://docs.djangoproject.com/en/5.2/ref/request-response/#streaminghttpresponse-objects) · zipstream-ng ([PyPI](https://pypi.org/project/zipstream-ng/), [GitHub](https://github.com/pR0Ps/zipstream-ng))

## API Reference

[`safe_zip_stem`](#safe_zip_stem) · [`iter_visible_files`](#iter_visible_files) · [`build_directory_zip_response`](#build_directory_zip_response)

### `safe_zip_stem`

[`from django_streaming_zip import safe_zip_stem`](https://github.com/ArchiveBox/django-streaming-zip/blob/main/django_streaming_zip/__init__.py#L21)

```python
def safe_zip_stem(name: str, fallback_name: str) -> str: ...
```

### `iter_visible_files`

[`from django_streaming_zip import iter_visible_files`](https://github.com/ArchiveBox/django-streaming-zip/blob/main/django_streaming_zip/__init__.py#L38)

```python
def iter_visible_files(root: Path, cancelled: threading.Event | None = None, *, resolve=_resolve_contained_path): ...
```

Use this in the file callback for [`build_directory_zip_response`](#build_directory_zip_response) to include a whole directory.

It yields sorted file paths under `root`, skipping hidden entries and links outside the directory.
Pass the writer's `cancelled` event to stop scanning if the client disconnects.

### `build_directory_zip_response`

[`from django_streaming_zip import build_directory_zip_response`](https://github.com/ArchiveBox/django-streaming-zip/blob/main/django_streaming_zip/__init__.py#L111)

```python
def build_directory_zip_response(
    request: HttpRequest, fullpath: Path, files: Callable[[threading.Event], Iterable[Path]], *, fallback_name: str = "download"
) -> StreamingHttpResponse: ...
```

- The directory name supplies the download filename and root folder. `fallback_name` supplies a name if
  sanitizing the directory name leaves it empty.
- `X-Accel-Buffering: no` asks Nginx to pass chunks through as they arrive.
- A file read error interrupts the download so a client can detect an incomplete ZIP.

The ZIP writer calls `files(cancelled)` in a background thread. Yield only paths under `fullpath` the user
may download.
The response sets the cancellation event when it closes so the writer and file scan can stop.
