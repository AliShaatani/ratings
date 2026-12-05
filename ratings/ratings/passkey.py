"""Fingerprint / passkey sign in for the instructors' app (WebAuthn).

The phone keeps the private key behind its fingerprint or face check; the server keeps only the
public key, in Instructor Passkey. A passkey synced by the phone's account (Google, iCloud) signs in
on the user's other devices too, and any phone can sign in with a nearby one by scanning a QR code.
"""

import hashlib
import json
from urllib.parse import urlparse

import frappe
from frappe import _
from frappe.rate_limiter import rate_limit
from frappe.utils import now_datetime
from webauthn import (
	generate_authentication_options,
	generate_registration_options,
	options_to_json,
	verify_authentication_response,
	verify_registration_response,
)
from webauthn.helpers import base64url_to_bytes, bytes_to_base64url
from webauthn.helpers.structs import (
	AuthenticatorSelectionCriteria,
	PublicKeyCredentialDescriptor,
	ResidentKeyRequirement,
	UserVerificationRequirement,
)

CHALLENGE_SECONDS = 300


def _relying_party():
	"""This site's host, and the page's origin once it is known to be this site."""
	rp_id = (frappe.get_request_header("Host") or "").split(":")[0]
	origin = frappe.get_request_header("Origin") or ""
	if not rp_id or urlparse(origin).hostname != rp_id:
		frappe.throw(_("Fingerprint sign in must be used from this site's own address."), frappe.PermissionError)
	return rp_id, origin


def _challenge_key(kind, token):
	return f"ratings-passkey-{kind}:{token}"


def _take_challenge(kind, token):
	"""A challenge works once, so a recorded answer cannot be sent again."""
	key = _challenge_key(kind, token)
	challenge = frappe.cache.get_value(key)
	frappe.cache.delete_value(key)
	if not challenge:
		frappe.throw(_("The fingerprint request expired. Try again."))
	return base64url_to_bytes(challenge)


def _device_name():
	agent = frappe.get_request_header("User-Agent") or ""
	for marker, name in (("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android"), ("Windows", "Windows"), ("Mac OS", "Mac")):
		if marker in agent:
			return name
	return _("Device")


def _current_user():
	from ratings.ratings.mobile import can_use_app

	if not can_use_app(frappe.session.user):
		frappe.throw(_("Your user is not linked to an Instructor record."), frappe.PermissionError)
	return frappe.session.user


# ---------- adding a passkey (signed in)
@frappe.whitelist(methods=["POST"])
def registration_options():
	user = _current_user()
	rp_id, _origin = _relying_party()
	options = generate_registration_options(
		rp_id=rp_id,
		rp_name="منظومة التقييمات",
		# Opaque and stable: the same phone replaces its old passkey instead of adding a second.
		user_id=hashlib.sha256(user.encode()).digest(),
		user_name=frappe.db.get_value("Instructor", {"user": user}, "name") or user,
		user_display_name=frappe.db.get_value("Instructor", {"user": user}, "instructor_name") or user,
		exclude_credentials=[
			PublicKeyCredentialDescriptor(id=base64url_to_bytes(credential_id))
			for credential_id in frappe.get_all("Instructor Passkey", filters={"user": user}, pluck="credential_id")
		],
		# Discoverable, so signing in needs no username; the fingerprint or face check is required.
		authenticator_selection=AuthenticatorSelectionCriteria(
			resident_key=ResidentKeyRequirement.REQUIRED,
			user_verification=UserVerificationRequirement.REQUIRED,
		),
		timeout=CHALLENGE_SECONDS * 1000,
	)
	frappe.cache.set_value(
		_challenge_key("add", user), bytes_to_base64url(options.challenge), expires_in_sec=CHALLENGE_SECONDS
	)
	return json.loads(options_to_json(options))


@frappe.whitelist(methods=["POST"])
def register(credential):
	user = _current_user()
	rp_id, origin = _relying_party()
	try:
		verified = verify_registration_response(
			credential=credential,
			expected_challenge=_take_challenge("add", user),
			expected_rp_id=rp_id,
			expected_origin=origin,
			require_user_verification=True,
		)
	except Exception:
		frappe.throw(_("The fingerprint could not be verified. Try again."))
	frappe.get_doc(
		{
			"doctype": "Instructor Passkey",
			"user": user,
			"device_name": _device_name(),
			"credential_id": bytes_to_base64url(verified.credential_id),
			"public_key": bytes_to_base64url(verified.credential_public_key),
			"sign_count": verified.sign_count,
		}
	).insert(ignore_permissions=True)
	return get_passkeys()


@frappe.whitelist()
def get_passkeys():
	return frappe.get_all(
		"Instructor Passkey",
		filters={"user": _current_user()},
		fields=["name", "device_name", "creation", "last_used"],
		order_by="creation desc",
	)


@frappe.whitelist(methods=["POST"])
def remove_passkey(name):
	user = _current_user()
	if frappe.db.get_value("Instructor Passkey", name, "user") != user:
		frappe.throw(_("Not permitted"), frappe.PermissionError)
	frappe.delete_doc("Instructor Passkey", name, ignore_permissions=True)
	return get_passkeys()


# ---------- signing in (guest)
@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=20, seconds=60)
def login_options():
	rp_id, _origin = _relying_party()
	options = generate_authentication_options(
		rp_id=rp_id, user_verification=UserVerificationRequirement.REQUIRED, timeout=CHALLENGE_SECONDS * 1000
	)
	token = frappe.generate_hash(length=32)
	frappe.cache.set_value(
		_challenge_key("login", token), bytes_to_base64url(options.challenge), expires_in_sec=CHALLENGE_SECONDS
	)
	return {"token": token, "options": json.loads(options_to_json(options))}


@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=10, seconds=60)
def login(token, credential):
	from ratings.ratings.mobile import can_use_app, get_session

	rp_id, origin = _relying_party()
	challenge = _take_challenge("login", token)
	credential = frappe.parse_json(credential)
	passkey = frappe.db.get_value(
		"Instructor Passkey",
		{"credential_id": str(credential.get("id") or "")},
		["name", "user", "public_key", "sign_count"],
		as_dict=True,
	)
	if not passkey:
		frappe.throw(_("This fingerprint is not registered. Sign in with your password and add it from My Account."), frappe.AuthenticationError)
	try:
		verified = verify_authentication_response(
			credential=credential,
			expected_challenge=challenge,
			expected_rp_id=rp_id,
			expected_origin=origin,
			credential_public_key=base64url_to_bytes(passkey.public_key),
			credential_current_sign_count=passkey.sign_count or 0,
			require_user_verification=True,
		)
	except Exception:
		frappe.throw(_("The fingerprint could not be verified. Try again."), frappe.AuthenticationError)
	if not frappe.db.get_value("User", passkey.user, "enabled") or not can_use_app(passkey.user):
		frappe.throw(_("This account cannot use the app."), frappe.AuthenticationError)
	frappe.db.set_value(
		"Instructor Passkey",
		passkey.name,
		{"sign_count": verified.new_sign_count, "last_used": now_datetime()},
		update_modified=False,
	)
	frappe.local.login_manager.login_as(passkey.user)
	return get_session()
