# django-streaming-zip

[![Tests](https://github.com/ArchiveBox/django-streaming-zip/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/ArchiveBox/django-streaming-zip/actions/workflows/tests.yml)
![Django 5.2+](https://img.shields.io/badge/Django-5.2%2B-0C4B33?logo=django&logoColor=white)
![Python 3.13+](https://img.shields.io/badge/Python-3.13%2B-306998?logo=python&logoColor=white)

📦 Stream a ZIP download from a Django view. The browser can start downloading while the server compresses the files, without waiting for a temporary ZIP to be written to disk.

Useful when the files change frequently or each user can download a different selection.

![Downloading monthly earthquake reports with curl](https://raw.githubusercontent.com/ArchiveBox/django-streaming-zip/main/docs/images/download.png)

1. **Install**

   ```sh
   uv add git+https://github.com/ArchiveBox/django-streaming-zip.git
   ```

2. **`views.py`** · Public CSV files

   ```python
   from pathlib import Path

   from django.conf import settings
   from django_streaming_zip import build_directory_zip_response


   def download(request):
       root = Path(settings.BASE_DIR) / "reports"
       return build_directory_zip_response(request, root, lambda cancelled: root.glob("*.csv"))
   ```

3. **`urls.py`**

   ```python
   from django.urls import path
   from . import views

   urlpatterns = [path("download/", views.download)]
   ```

```mermaid
flowchart LR
    A["Allowed files"] --> B["ZIP writer"] --> C["Bounded queue"] --> D["HTTP response"]
    D -. Disconnect .-> B
```

- **Access** · The view chooses which files the current user may download.
- **Directory downloads** · `django_streaming_zip.iter_visible_files(root, cancelled)` walks non-hidden files in sorted order and skips links outside the directory.
- **Filename** · The directory name determines the ZIP filename and top-level folder.
- **Cancellation** · During a long scan, check `cancelled.is_set()` between files to stop when the client disconnects.
- **Servers** · Supports synchronous WSGI and asynchronous ASGI requests.

![Checking the download name and ZIP content type with a HEAD request](https://raw.githubusercontent.com/ArchiveBox/django-streaming-zip/main/docs/images/headers.png)

![Checking every member in the downloaded ZIP with unzip](https://raw.githubusercontent.com/ArchiveBox/django-streaming-zip/main/docs/images/unzip.png)

[Django StreamingHttpResponse](https://docs.djangoproject.com/en/5.2/ref/request-response/#streaminghttpresponse-objects) · zipstream-ng ([PyPI](https://pypi.org/project/zipstream-ng/), [GitHub](https://github.com/pR0Ps/zipstream-ng))

## API Reference

[`iter_visible_files`](#iter_visible_files) · [`build_directory_zip_response`](#build_directory_zip_response)

### `iter_visible_files`

[`from django_streaming_zip import iter_visible_files`](https://github.com/ArchiveBox/django-streaming-zip/blob/main/django_streaming_zip/__init__.py#L38)

Use this in the file callback for [`build_directory_zip_response`](#build_directory_zip_response) to include a whole directory.

It yields sorted file paths under `root`, skipping hidden entries and links outside the directory.
Pass the writer's `cancelled` event to stop scanning if the client disconnects.

`iter_visible_files(root, cancelled=None, *, resolve=_resolve_contained_path)`

### `build_directory_zip_response`

[`from django_streaming_zip import build_directory_zip_response`](https://github.com/ArchiveBox/django-streaming-zip/blob/main/django_streaming_zip/__init__.py#L111)

Return this response from a download view to send a ZIP as the server compresses the files.

The ZIP writer calls `files(cancelled)` in a background thread. Yield only paths under `fullpath` the user may download.
The response sets the cancellation event when it closes so the writer and file scan can stop.

`build_directory_zip_response(request, fullpath, files, *, fallback_name='download')`
