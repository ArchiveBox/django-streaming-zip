# django-streaming-zip

[![Tests](https://github.com/ArchiveBox/django-streaming-zip/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/ArchiveBox/django-streaming-zip/actions/workflows/tests.yml)
![Django 5.2+](https://img.shields.io/badge/Django-5.2%2B-0C4B33?logo=django&logoColor=white)
![Python 3.13+](https://img.shields.io/badge/Python-3.13%2B-306998?logo=python&logoColor=white)

📦 A reader clicks **Download** once to get several files in a single ZIP. If everyone gets the same files, you can build the ZIP ahead of time. If each reader has access to different files, Django can start sending their download while it compresses the rest.

Here a command-line client called `curl` downloads five icons from Django’s admin site. The server suggests the filename `img.zip` and sends the file in chunks.

![Downloading img.zip from the icons URL with curl](docs/images/download.png)

```sh
uv add git+https://github.com/ArchiveBox/django-streaming-zip.git
```

```mermaid
flowchart LR
    A["Allowed files"] --> B["ZIP writer"] --> C["Bounded queue"] --> D["HTTP response"]
    D -. Disconnect .-> B
```

A Django **view** is a function that handles a browser request. Here is a complete `urls.py` for the download. The directory name becomes the ZIP filename and the top-level folder. The function passed as the third argument chooses the files the reader can access.

```python
from pathlib import Path
from django.contrib import admin
from django.urls import path
from django_streaming_zip import build_directory_zip_response


def icons(request):
    root = Path(admin.__file__).parent / "static/admin/img"
    return build_directory_zip_response(request, root, lambda cancelled: root.glob("icon-*link.svg"))


urlpatterns = [path("icons/", icons)]
```

Visit `/icons/` to download the ZIP. To check the filename and file type without downloading it, use `curl -I`. Then run `unzip -t img.zip` on the saved copy to verify all five icons.

![Checking the download name and ZIP content type with a HEAD request](docs/images/headers.png)

![Checking every member in the downloaded ZIP with unzip](docs/images/unzip.png)

Both WSGI and ASGI servers can stream this response. If the reader cancels a large download, check `cancelled.is_set()` between files to stop scanning the directory. Your view controls permissions and cache headers.

See Django’s [StreamingHttpResponse](https://docs.djangoproject.com/en/5.2/ref/request-response/#streaminghttpresponse-objects) and [ArchiveBox’s file downloads](https://github.com/ArchiveBox/ArchiveBox/blob/dev/archivebox/misc/serve_static.py). To stream a ZIP outside Django, see zipstream-ng ([PyPI](https://pypi.org/project/zipstream-ng/), [GitHub](https://github.com/pR0Ps/zipstream-ng)).
