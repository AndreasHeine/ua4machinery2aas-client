"""Tests for OPC UA application certificates."""

import socket

import pytest
from cryptography import x509
from cryptography.x509.oid import ExtendedKeyUsageOID

from common.ua_security import prepare_client_certificate


def test_certificate_has_san_and_is_reused(tmp_path):
    """The generated client identity has the required SANs and persists."""
    uri = "urn:test:client"
    cert_path, key_path = prepare_client_certificate(str(tmp_path), uri)
    cert_bytes = cert_path.read_bytes()
    key_bytes = key_path.read_bytes()
    cert = x509.load_der_x509_certificate(cert_bytes)
    san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value

    assert uri in san.get_values_for_type(x509.UniformResourceIdentifier)
    assert socket.gethostname() in san.get_values_for_type(x509.DNSName)
    assert ExtendedKeyUsageOID.CLIENT_AUTH in cert.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
    assert prepare_client_certificate(str(tmp_path), uri) == (cert_path, key_path)
    assert cert_path.read_bytes() == cert_bytes
    assert key_path.read_bytes() == key_bytes


def test_incomplete_or_wrong_identity_is_not_silently_replaced(tmp_path):
    """An incomplete or incorrect identity fails without replacing the key."""
    cert_path, key_path = prepare_client_certificate(str(tmp_path), "urn:test:client")
    original_key = key_path.read_bytes()
    with pytest.raises(ValueError, match="application URI"):
        prepare_client_certificate(str(tmp_path), "urn:other:client")
    cert_path.unlink()
    with pytest.raises(ValueError, match="Both"):
        prepare_client_certificate(str(tmp_path), "urn:test:client")
    assert key_path.read_bytes() == original_key
