import base64
import os
from django.conf import settings
from django.contrib.staticfiles import finders
from django.template.loader import render_to_string


class PdfUnavailable(Exception):
    """WeasyPrint or its system libraries (Pango) are not installed."""


def logo_data_uri():
    """
    The shop logo (static/img/logo.png) as a data: address, so the PDF has it
    without WeasyPrint having to download it. An empty text when there is no logo.
    """
    path = finders.find("img/logo.png")

    if not path:
        path = os.path.join(str(settings.STATIC_ROOT), "img", "logo.png")

    try:
        with open(path, "rb") as file:
            return "data:image/png;base64," + base64.b64encode(file.read()).decode("ascii")
    except (OSError, TypeError):
        return ""


def render_pdf(request, template_name, context):
    """Render an HTML template to PDF bytes with WeasyPrint."""
    try:
        from weasyprint import HTML
    except (ImportError, OSError) as error:
        raise PdfUnavailable(str(error))

    html = render_to_string(template_name, {**context, "logo_uri": logo_data_uri()}, request=request)

    try:
        return HTML(string=html, base_url=request.build_absolute_uri("/")).write_pdf()
    except OSError as error:
        raise PdfUnavailable(str(error))
