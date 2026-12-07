"""Persistent OPC UA client application certificate generation."""

import os
import socket
from datetime import datetime, timezone
from pathlib import Path

from asyncua.crypto.cert_gen import (
    dump_private_key_as_pem,
    generate_private_key,
    generate_self_signed_app_certificate,
)
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.x509.oid import ExtendedKeyUsageOID


def prepare_client_certificate(directory: str, application_uri: str) -> tuple[Path, Path]:
    """Create or reuse a client certificate and matching private key."""
    if not directory.strip():
        raise ValueError("UA_CLIENT_CERT_DIR must not be empty")
    cert_dir = Path(directory)
    cert_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    cert_path = cert_dir / "client_cert.der"
    key_path = cert_dir / "client_key.pem"
    if cert_path.exists() != key_path.exists():
        raise ValueError(f"Both {cert_path} and {key_path} must exist, or neither must exist")

    if not cert_path.exists():
        key = generate_private_key()
        cert = generate_self_signed_app_certificate(
            key,
            "ua4machinery2aas-client",
            {},
            [x509.UniformResourceIdentifier(application_uri), x509.DNSName(socket.gethostname())],
            [ExtendedKeyUsageOID.CLIENT_AUTH],
        )
        key_fd = os.open(key_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        cert_created = False
        try:
            with os.fdopen(key_fd, "wb") as key_file:
                key_file.write(dump_private_key_as_pem(key))
            with cert_path.open("xb") as cert_file:
                cert_created = True
                cert_file.write(cert.public_bytes(serialization.Encoding.DER))
        except Exception:
            key_path.unlink(missing_ok=True)
            if cert_created:
                cert_path.unlink(missing_ok=True)
            raise
        print(f"Created OPC UA client certificate: {cert_path}")
    else:
        cert = x509.load_der_x509_certificate(cert_path.read_bytes())
        key = serialization.load_pem_private_key(key_path.read_bytes(), password=None)
        if cert.public_key().public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
        ) != key.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo):
            raise ValueError(f"OPC UA certificate {cert_path} does not match its private key")
        now = datetime.now(timezone.utc)
        if not cert.not_valid_before_utc <= now <= cert.not_valid_after_utc:
            raise ValueError(f"OPC UA client certificate {cert_path} is not currently valid")
        san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName)
        if application_uri not in san.value.get_values_for_type(x509.UniformResourceIdentifier):
            raise ValueError(
                f"OPC UA client certificate {cert_path} does not contain application URI {application_uri}"
            )

    return cert_path, key_path
