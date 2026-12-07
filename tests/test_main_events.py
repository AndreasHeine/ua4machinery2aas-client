"""Tests for OPC UA event source diagnostics."""

# pylint: disable=protected-access

import asyncio
from unittest.mock import AsyncMock, Mock

import pytest
from asyncua import ua

import main
from main import _warn_if_events_not_advertised


def test_warns_when_source_does_not_advertise_events(capsys):
    """A missing event subscription bit produces a useful warning."""
    node = Mock(nodeid=ua.NodeId("results", 2))
    node.read_event_notifier = AsyncMock(return_value=set())

    asyncio.run(_warn_if_events_not_advertised(node))

    output = capsys.readouterr().out
    assert "ns=2;s=results" in output
    assert "does not advertise SubscribeToEvents" in output


def test_does_not_warn_for_event_notifier(capsys):
    """A source that supports events does not produce a warning."""
    node = Mock(nodeid=ua.NodeId("results", 2))
    node.read_event_notifier = AsyncMock(return_value={ua.EventNotifier.SubscribeToEvents})

    asyncio.run(_warn_if_events_not_advertised(node))

    assert capsys.readouterr().out == ""


def test_anonymous_connection_does_not_create_certificate(monkeypatch):
    """The existing anonymous connection remains the default."""
    monkeypatch.setattr(main, "UA_USERNAME", "")
    monkeypatch.setattr(main, "UA_PASSWORD", "")
    monkeypatch.setattr(main, "UA_SECURITY_MODE", "None")
    client = Mock()

    assert main._configure_ua_client(client) is None
    client.set_user.assert_not_called()


@pytest.mark.parametrize(
    ("username", "password", "mode"),
    [
        ("user", "", "SignAndEncrypt"),
        ("", "password", "SignAndEncrypt"),
        ("user", "password", "None"),
        ("", "", "invalid"),
    ],
)
def test_invalid_authentication_settings_are_rejected(monkeypatch, username, password, mode):
    """Incomplete credentials and insecure authentication are rejected."""
    monkeypatch.setattr(main, "UA_USERNAME", username)
    monkeypatch.setattr(main, "UA_PASSWORD", password)
    monkeypatch.setattr(main, "UA_SECURITY_MODE", mode)
    with pytest.raises(ValueError):
        main._configure_ua_client(Mock())


def test_encrypted_authentication_is_configured(monkeypatch, tmp_path):
    """Credentials and certificate are applied before connecting."""
    monkeypatch.setattr(main, "UA_USERNAME", "user")
    monkeypatch.setattr(main, "UA_PASSWORD", "test-password")
    monkeypatch.setattr(main, "UA_SECURITY_MODE", "SignAndEncrypt")
    monkeypatch.setattr(main, "UA_CLIENT_CERT_DIR", str(tmp_path))
    client = Mock(application_uri="urn:test:client")
    client.set_security = AsyncMock()
    client.connect = AsyncMock()

    certificate = main._configure_ua_client(client)
    assert certificate is not None
    client.set_user.assert_called_once_with("user")
    client.set_password.assert_called_once_with("test-password")
    assert asyncio.run(main._connect_ua_client(client, certificate))
    client.set_security.assert_awaited_once()
    assert client.set_security.await_args.kwargs["mode"] == ua.MessageSecurityMode.SignAndEncrypt
    client.connect.assert_awaited_once()


def test_rejected_credentials_stop_connection_retries(monkeypatch):
    """An invalid identity is not retried indefinitely."""
    client = Mock()
    client.connect = AsyncMock(side_effect=ua.uaerrors.BadUserAccessDenied())
    monkeypatch.setattr(main, "UA_CONNECT_MAX_ATTEMPTS", 0)

    assert not asyncio.run(main._connect_ua_client(client))
    client.connect.assert_awaited_once()
