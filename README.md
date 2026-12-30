# django-streaming-zip

Stream a directory as a ZIP download from a Django view under WSGI or ASGI. Compression starts when Django reads the response body and stops when the client disconnects.

![Downloading Django admin icons with curl](docs/images/download.png)

```sh
uv add git+https://github.com/ArchiveBox/django-streaming-zip.git
```

Pass the request, a directory and a function that yields paths the user can download. This view serves the public link icons from Django’s admin package.

```python
from pathlib import Path
from django.contrib import admin
from django_streaming_zip import build_directory_zip_response


def icons(request):
    root = Path(admin.__file__).parent / "static/admin/img"
    return build_directory_zip_response(request, root, lambda cancelled: root.glob("icon-*link.svg"))
```

![Checking every member in the downloaded ZIP with unzip](docs/images/unzip.png)

The directory name becomes the ZIP filename and top-level folder. For a long directory scan, check `cancelled.is_set()` between entries to stop work early. The view controls file access and cache headers.
