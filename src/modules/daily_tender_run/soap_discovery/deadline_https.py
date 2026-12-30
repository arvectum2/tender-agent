"""Trial-only direct HTTPS transport with a final pre-HTTP-byte deadline check."""

import http.client
from urllib.request import HTTPSHandler

from src.modules.daily_tender_run.soap_discovery.resumable import CollectionHold


class DeadlineHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, *args, provider_window, **kwargs):
        self._provider_window = provider_window
        super().__init__(*args, **kwargs)

    def send(self, data):
        # Only the existing SOAP bytes body and bounded HTTP request headers
        # are admitted. A file/iterator could send unchecked multiple chunks.
        try:
            if not isinstance(data, bytes) or self._tunnel_host:
                raise CollectionHold("admission_deadline")
            self.timeout = min(8, self._provider_window())
            if self.sock is None:
                if not self.auto_open:
                    raise http.client.NotConnected()
                # Actual TCP/TLS may consume the parent admission interval.
                self.connect()
            # Recheck after the handshake, before *each* HTTP bytes send.
            self.sock.settimeout(min(8, self._provider_window()))
            self._provider_window()
            super().send(data)
        except CollectionHold:
            self.close()
            raise


class DeadlineHTTPSHandler(HTTPSHandler):
    def __init__(self, *, context, provider_window):
        super().__init__(context=context)
        self._provider_window = provider_window

    def https_open(self, req):
        def connection(host, **kwargs):
            return DeadlineHTTPSConnection(
                host, provider_window=self._provider_window, **kwargs
            )

        return self.do_open(connection, req, context=self._context)
