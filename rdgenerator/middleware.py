"""Keep the operator interface and the build runner credentials separate."""

import base64
import binascii
import secrets

from django.conf import settings
from django.http import HttpResponse, JsonResponse


class PrivateBuilderMiddleware:
    runner_paths = {'/get_zip', '/get_png', '/save_custom_client', '/updategh', '/cleanzip'}

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.get_host()  # Enforce ALLOWED_HOSTS even when GENURL is configured.
        if request.path == '/healthz':
            return JsonResponse({'status': 'ok'})

        authorization = request.headers.get('Authorization', '')
        scheme, _, credential = authorization.partition(' ')
        operator = runner = False
        if scheme.lower() == 'bearer':
            operator = self._matches(credential, settings.RDGEN_API_TOKEN)
            runner = self._matches(credential, settings.RDGEN_RUNNER_TOKEN)
        elif scheme.lower() == 'basic':
            try:
                decoded = base64.b64decode(credential, validate=True).decode('utf-8')
                username, _, password = decoded.partition(':')
                operator = (
                    self._matches(username, settings.RDGEN_USERNAME)
                    and self._matches(password, settings.RDGEN_PASSWORD)
                )
            except (binascii.Error, UnicodeError, ValueError):
                pass

        if not operator and not runner:
            response = HttpResponse('Authentication required.', status=401)
            response['WWW-Authenticate'] = 'Basic realm="Private RustDesk builder", charset="UTF-8"'
            return response
        if runner and not operator and request.path not in self.runner_paths:
            return HttpResponse('Runner credentials cannot operate the builder.', status=403)

        # Bearer credentials are supplied explicitly by tools, never by a
        # browser's ambient cookie/Basic authentication. Browser forms retain
        # Django's normal CSRF checks, including Origin validation.
        if scheme.lower() == 'bearer':
            request._dont_enforce_csrf_checks = True
        return self.get_response(request)

    @staticmethod
    def _matches(supplied, configured):
        return bool(configured) and secrets.compare_digest(supplied.encode(), configured.encode())
