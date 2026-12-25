"""Test helper: a software passkey that answers WebAuthn registration and sign-in like a browser would.

It builds the same JSON that allauth's webauthn.js posts (via webauthn-json), signed with a real P-256 key, so the
server side (allauth and fido2) verifies it exactly as in production.
"""

import hashlib
import os
from typing import Any

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from fido2.cose import ES256
from fido2.utils import websafe_decode
from fido2.webauthn import (
    AttestationObject,
    AttestedCredentialData,
    AuthenticationResponse,
    AuthenticatorAssertionResponse,
    AuthenticatorAttestationResponse,
    AuthenticatorData,
    CollectedClientData,
    RegistrationResponse,
)

RP_ID = "localhost"
ORIGIN = "http://localhost"


class SoftPasskey:
    """One credential on a pretend authenticator for the relying party `localhost`."""

    def __init__(self, user_verified: bool = True) -> None:
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.credential_id = os.urandom(16)
        self.user_handle: bytes | None = None
        self.user_verified = user_verified
        self.counter = 0

    def _flags(self, attested: bool = False) -> AuthenticatorData.FLAG:
        flags = AuthenticatorData.FLAG.UP
        if self.user_verified:
            flags |= AuthenticatorData.FLAG.UV
        if attested:
            flags |= AuthenticatorData.FLAG.AT
        return flags

    def register(self, creation_options: dict[str, Any]) -> dict[str, Any]:
        """Answer `navigator.credentials.create()` for the options from allauth's add-passkey page."""
        public_key = creation_options["publicKey"]
        self.user_handle = websafe_decode(public_key["user"]["id"])
        client_data = CollectedClientData.create(
            type=CollectedClientData.TYPE.CREATE, challenge=public_key["challenge"], origin=ORIGIN
        )
        credential_data = AttestedCredentialData.create(
            b"\0" * 16, self.credential_id, ES256.from_cryptography_key(self.key.public_key())
        )
        auth_data = AuthenticatorData.create(
            hashlib.sha256(RP_ID.encode()).digest(), self._flags(attested=True), self.counter, credential_data
        )
        response = RegistrationResponse(
            raw_id=self.credential_id,
            response=AuthenticatorAttestationResponse(
                client_data=client_data,
                attestation_object=AttestationObject.create("none", auth_data, {}),
            ),
        )
        return dict(response)

    def sign_in(self, request_options: dict[str, Any]) -> dict[str, Any]:
        """Answer `navigator.credentials.get()` for the options from allauth's passkey sign-in view."""
        self.counter += 1
        client_data = CollectedClientData.create(
            type=CollectedClientData.TYPE.GET, challenge=request_options["publicKey"]["challenge"], origin=ORIGIN
        )
        auth_data = AuthenticatorData.create(
            hashlib.sha256(RP_ID.encode()).digest(), self._flags(), self.counter
        )
        signature = self.key.sign(auth_data + client_data.hash, ec.ECDSA(hashes.SHA256()))
        response = AuthenticationResponse(
            raw_id=self.credential_id,
            response=AuthenticatorAssertionResponse(
                client_data=client_data,
                authenticator_data=auth_data,
                signature=signature,
                user_handle=self.user_handle,
            ),
        )
        return dict(response)
