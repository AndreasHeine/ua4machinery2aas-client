"""Exercise an encrypted authenticated OPC UA event subscription."""

# pylint: disable=protected-access,too-few-public-methods

import asyncio
import socket

from asyncua import Client, Server, ua
from asyncua.crypto.cert_gen import setup_self_signed_certificate
from asyncua.server.user_managers import User, UserManager, UserRole
from cryptography.x509.oid import ExtendedKeyUsageOID

import main


class TestUserManager(UserManager):
    """Accept only the test identity."""

    def get_user(self, iserver, username=None, password=None, certificate=None):
        if username == "test-user" and password == "test-password":
            return User(role=UserRole.Admin, name=username)
        return None


class EventHandler:
    """Store incoming notifications for the test."""

    def __init__(self):
        self.events = asyncio.Queue()

    def event_notification(self, event):
        """Record a received event."""
        self.events.put_nowait(event)


def test_authenticated_encrypted_event_subscription(monkeypatch, tmp_path):
    """A valid user receives events; an invalid password is rejected."""
    monkeypatch.setattr(main, "UA_USERNAME", "test-user")
    monkeypatch.setattr(main, "UA_PASSWORD", "test-password")
    monkeypatch.setattr(main, "UA_SECURITY_MODE", "SignAndEncrypt")
    monkeypatch.setattr(main, "UA_CLIENT_CERT_DIR", str(tmp_path / "client"))
    monkeypatch.setattr(main, "UA_CONNECT_MAX_ATTEMPTS", 1)

    async def run():
        server = Server(user_manager=TestUserManager())
        await server.init()
        await server.set_application_uri("urn:test:server")
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        endpoint = f"opc.tcp://127.0.0.1:{port}/test/"
        server.set_endpoint(endpoint)
        server_dir = tmp_path / "server"
        server_dir.mkdir()
        server_key = server_dir / "key.pem"
        server_cert = server_dir / "cert.der"
        await setup_self_signed_certificate(
            server_key, server_cert, "urn:test:server", socket.gethostname(), [ExtendedKeyUsageOID.SERVER_AUTH], {}
        )
        await server.load_certificate(server_cert)
        await server.load_private_key(server_key)
        server.set_security_policy(
            [ua.SecurityPolicyType.NoSecurity, ua.SecurityPolicyType.Basic256Sha256_SignAndEncrypt]
        )
        index = await server.register_namespace("urn:test:events")
        event_type = await server.create_custom_event_type(index, "TestJobEvent")
        source = await server.nodes.objects.add_object(index, "JobOrderResults")
        await source.set_event_notifier([ua.EventNotifier.SubscribeToEvents])
        generator = await server.get_event_generator(event_type, source.nodeid)
        async with server:
            client = Client(endpoint, timeout=4)
            client.application_uri = "urn:ua4machinery2aas-client"
            cert = main._configure_ua_client(client)
            assert await main._connect_ua_client(client, cert)
            try:
                handler = EventHandler()
                subscription = await client.create_subscription(100, handler)
                await subscription.subscribe_events(
                    sourcenode=client.get_node(source.nodeid),
                    evtypes=[client.get_node(event_type.nodeid)],
                    where_clause_generation=True,
                )
                await generator.trigger()
                event = await asyncio.wait_for(handler.events.get(), timeout=5)
                assert event.EventType == event_type.nodeid
                await subscription.delete()
            finally:
                await client.disconnect()

            monkeypatch.setattr(main, "UA_PASSWORD", "wrong-password")
            rejected_client = Client(endpoint, timeout=4)
            rejected_client.application_uri = "urn:ua4machinery2aas-client"
            cert = main._configure_ua_client(rejected_client)
            assert not await main._connect_ua_client(rejected_client, cert)

    asyncio.run(run())
