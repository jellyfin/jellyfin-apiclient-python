# -*- coding: utf-8 -*-

#################################################################################################

import json
import logging
import threading
import ssl
import certifi

import websocket

from .configuration import tls_verify
from .keepalive import KeepAlive

##################################################################################################

LOG = logging.getLogger('JELLYFIN.' + __name__)

##################################################################################################


def websocket_url(server):
    """The server's websocket address: only the scheme changes."""
    if server.startswith('https'):
        server = 'wss' + server[len('https'):]
    elif server.startswith('http'):
        server = 'ws' + server[len('http'):]
    return "%s/socket" % server


class WSClient(threading.Thread):
    multi_client = False
    global_wsc = None
    global_stop = False

    def __init__(self, client, allow_multiple_clients=False):

        LOG.debug("WSClient initializing...")

        self.client = client
        self.keepalive = None
        self.wsc = None
        self.stop = False
        self.message_ids = set()

        if self.multi_client or allow_multiple_clients:
            self.multi_client = True

        threading.Thread.__init__(self)

    def send(self, message, data=""):
        if self.wsc is None:
            raise ValueError("The websocket client is not started.")

        self.wsc.send(json.dumps({'MessageType': message, "Data": data}))

    def run(self):

        wsc_url = websocket_url(self.client.config.data['auth.server'])
        verify = tls_verify(self.client.config.data)

        LOG.info("Websocket url: %s", wsc_url)

        # Configure SSL context for client authentication
        ssl_context = None
        if 'auth.tls_client_cert' in self.client.config.data and 'auth.tls_client_key' in self.client.config.data:
            ssl_context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            ssl_context.load_default_certs()
            ssl_context.load_cert_chain(self.client.config.data['auth.tls_client_cert'], self.client.config.data['auth.tls_client_key'])

            if self.client.config.data['auth.tls_server_ca']:
                ssl_context.load_verify_locations(self.client.config.data['auth.tls_server_ca'])

        # Build authorization header for websocket connection
        auth_params = {}
        if "app.device_name" in self.client.config.data:
            auth_params.update({
                "Client": self.client.config.data['app.name'],
                "Device": self.client.config.data['app.device_name'],
                "DeviceId": self.client.config.data['app.device_id'],
                "Version": self.client.config.data['app.version']
            })
        if "auth.token" in self.client.config.data:
            auth_params["Token"] = self.client.config.data['auth.token']
        auth_line = ", ".join(f'{k}="{v}"' for k, v in auth_params.items())
        ws_headers = {"Authorization": f"MediaBrowser {auth_line}"}

        self.wsc = websocket.WebSocketApp(wsc_url,
                                          header=ws_headers,
                                          on_message=lambda ws, message: self.on_message(ws, message),
                                          on_error=lambda ws, error: self.on_error(ws, error))
        self.wsc.on_open = lambda ws: self.on_open(ws)

        if not self.multi_client:
            if self.global_wsc is not None:
                self.global_wsc.close()
            self.global_wsc = self.wsc

        while not self.stop and not self.global_stop:
            if wsc_url.startswith('wss'):
                if not verify:
                    # https://stackoverflow.com/questions/48740053/
                    self.wsc.run_forever(
                        ping_interval=10, sslopt={"cert_reqs": ssl.CERT_NONE}
                    )
                else:
                    ca_certs = verify if isinstance(verify, str) else certifi.where()
                    self.wsc.run_forever(ping_interval=10, sslopt={"context": ssl_context, "ca_certs": ca_certs})
            else:
                self.wsc.run_forever(ping_interval=10)

            if self.stop:
                break
            LOG.warning("Websocket disconnected, reconnecting...")

        LOG.info("---<[ websocket ]")
        self.client.callback('WebSocketDisconnect', None)

    def on_error(self, ws, error):
        LOG.error(error)
        self.client.callback('WebSocketError', error)

    def on_open(self, ws):
        LOG.info("--->[ websocket ]")
        self.client.callback('WebSocketConnect', None)

    def on_message(self, ws, message):

        message = json.loads(message)

        # If a message is received multiple times, ignore repeats.
        message_id = message.get("MessageId")
        if message_id is not None:
            if message_id in self.message_ids:
                return
            self.message_ids.add(message_id)

        data = message.get('Data', {})

        if message['MessageType'] == "ForceKeepAlive":
            self.send("KeepAlive")
            if self.keepalive is not None:
                self.keepalive.stop()
            self.keepalive = KeepAlive(data, self)
            self.keepalive.start()
            LOG.debug("ForceKeepAlive received from server.")
            return
        elif message['MessageType'] == "KeepAlive":
            LOG.debug("KeepAlive received from server.")
            return

        if data is None:
            data = {}
        elif not isinstance(data, dict):
            data = {"value": data}

        if not self.client.config.data['app.default']:
            data['ServerId'] = self.client.auth.server_id

        self.client.callback(message['MessageType'], data)

    def stop_client(self):

        self.stop = True

        if self.keepalive is not None:
            self.keepalive.stop()

        if self.wsc is not None:
            self.wsc.close()

        if not self.multi_client:
            self.global_stop = True
            self.global_wsc = None
