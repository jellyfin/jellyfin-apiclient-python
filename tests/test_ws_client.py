from unittest import TestCase

from jellyfin_apiclient_python.ws_client import websocket_url


class WebsocketUrlTest(TestCase):
    def test_only_the_scheme_becomes_websocket(self):
        for server, expected in (
                ("https://media.home", "wss://media.home/socket"),
                ("http://media.home:8096", "ws://media.home:8096/socket"),
                # Only the scheme changes: the same letters later stay.
                ("https://https-media.home", "wss://https-media.home/socket"),
                ("http://http.lan/jellyfin", "ws://http.lan/jellyfin/socket"),
                ("https://media.home/https", "wss://media.home/https/socket")):
            with self.subTest(server=server):
                self.assertEqual(expected, websocket_url(server))
