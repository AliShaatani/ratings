import hashlib
import json
from unittest.mock import Mock, patch

import cbor2
import frappe
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from webauthn.helpers import bytes_to_base64url as b64

from ratings.ratings import passkey
from ratings.tests.test_evaluation import RatingsTestCase

RP_ID, ORIGIN = "localhost", "http://localhost:8080"


class Authenticator:
	"""A phone's passkey in software: a P-256 key that answers WebAuthn challenges."""

	def __init__(self):
		self.key = ec.generate_private_key(ec.SECP256R1())
		self.id = frappe.generate_hash(length=16).encode()
		self.count = 0

	def client_data(self, kind, challenge):
		return json.dumps({"type": kind, "challenge": challenge, "origin": ORIGIN, "crossOrigin": False}).encode()

	def create(self, options):
		numbers = self.key.public_key().public_numbers()
		cose = cbor2.dumps({1: 2, 3: -7, -1: 1, -2: numbers.x.to_bytes(32, "big"), -3: numbers.y.to_bytes(32, "big")})
		data = (
			hashlib.sha256(RP_ID.encode()).digest() + bytes([0x45]) + (0).to_bytes(4, "big")
			+ bytes(16) + len(self.id).to_bytes(2, "big") + self.id + cose
		)
		response = {
			"clientDataJSON": b64(self.client_data("webauthn.create", options["challenge"])),
			"attestationObject": b64(cbor2.dumps({"fmt": "none", "attStmt": {}, "authData": data})),
			"transports": ["internal"],
		}
		return json.dumps({"id": b64(self.id), "rawId": b64(self.id), "type": "public-key", "response": response, "clientExtensionResults": {}})

	def get(self, options, key=None):
		self.count += 1
		data = hashlib.sha256(RP_ID.encode()).digest() + bytes([0x05]) + self.count.to_bytes(4, "big")
		client = self.client_data("webauthn.get", options["challenge"])
		signature = (key or self.key).sign(data + hashlib.sha256(client).digest(), ec.ECDSA(hashes.SHA256()))
		response = {"clientDataJSON": b64(client), "authenticatorData": b64(data), "signature": b64(signature), "userHandle": None}
		return json.dumps({"id": b64(self.id), "rawId": b64(self.id), "type": "public-key", "response": response, "clientExtensionResults": {}})


class TestPasskey(RatingsTestCase):
	def setUp(self):
		super().setUp()
		# Tests have no browser request: this site is localhost, opened on port 8080.
		for name, value in (("_relying_party", (RP_ID, ORIGIN)), ("_device_name", "Test phone")):
			patcher = patch.object(passkey, name, lambda value=value: value)
			patcher.start()
			self.addCleanup(patcher.stop)
		frappe.get_doc("User", self.user).add_roles("Ratings Instructor")
		self.phone = Authenticator()
		frappe.set_user(self.user)
		passkey.register(self.phone.create(passkey.registration_options()))

	def sign_in(self, key=None):
		start = passkey.login_options.__wrapped__()
		frappe.local.login_manager = Mock()
		frappe.set_user("Guest")
		passkey.login.__wrapped__(start["token"], self.phone.get(start["options"], key))
		return start

	def test_saved_on_the_server_and_signs_in(self):
		saved = frappe.get_all("Instructor Passkey", filters={"user": self.user}, fields=["public_key", "sign_count"])
		self.assertEqual(len(saved), 1)
		self.sign_in()
		frappe.local.login_manager.login_as.assert_called_once_with(self.user)
		self.assertEqual(frappe.db.get_value("Instructor Passkey", {"user": self.user}, "sign_count"), 1)

	def test_wrong_key_and_replay_are_refused(self):
		self.assertRaises(frappe.AuthenticationError, self.sign_in, ec.generate_private_key(ec.SECP256R1()))
		start = self.sign_in()
		# The same challenge cannot be answered twice.
		self.assertRaises(frappe.ValidationError, passkey.login.__wrapped__, start["token"], self.phone.get(start["options"]))

	def test_only_the_owner_removes_it(self):
		name = frappe.db.get_value("Instructor Passkey", {"user": self.user})
		frappe.set_user("Administrator")
		self.assertRaises(frappe.PermissionError, passkey.remove_passkey, name)
		frappe.set_user(self.user)
		self.assertEqual(passkey.remove_passkey(name), [])
