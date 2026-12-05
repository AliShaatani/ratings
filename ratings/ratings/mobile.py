"""Server side of the instructors' mobile app (/instructor-app). Saving an evaluation uses ratings.evaluation."""

import frappe
from frappe import _
from frappe.auth import get_login_attempt_tracker
from frappe.core.doctype.user.user import test_password_strength
from frappe.sessions import clear_sessions, get_csrf_token
from frappe.utils import add_days, cint, today
from frappe.utils.password import check_password, update_password
from werkzeug.exceptions import abort
from werkzeug.utils import redirect

from ratings.ratings import evaluation
from ratings.ratings.doctype.evaluation_category.evaluation_category import get_instructor_roles
from ratings.ratings.doctype.instructor.instructor import is_app_user
from ratings.ratings.scoring import parse_item_scores

# All a phone account may call. Evaluating waits until the first password, the phone, is changed.
ACCOUNT_METHODS = {
	"logout",
	*(f"ratings.ratings.mobile.{name}" for name in ("login", "get_session", "change_password", "keep_phone_password")),
	*(
		f"ratings.ratings.passkey.{name}"
		for name in ("login_options", "login", "registration_options", "register", "get_passkeys", "remove_passkey")
	),
}
EVALUATION_METHODS = {
	*(f"ratings.ratings.mobile.{name}" for name in ("get_home", "get_records", "get_record")),
	*(f"ratings.ratings.evaluation.{name}" for name in ("get_entry_data", "save_evaluation")),
}
PAGE_LENGTH = 20
MINIMUM_PASSWORD_LENGTH = 8


def restrict_phone_accounts():
	"""Before every request: phone accounts reach the mobile app and nothing else of the site."""
	if not is_app_user(frappe.session.user):
		return
	path = frappe.request.path.rstrip("/")
	if not frappe.form_dict.cmd:
		if path in ("/instructor-app", "/instructor-sw.js"):
			return
		method = path.removeprefix("/api/method/")
		if method in ACCOUNT_METHODS:
			return
		# Other apps add the methods their part of the app calls (jail: evaluating prisoners).
		evaluating = method in EVALUATION_METHODS or method in frappe.get_hooks("ratings_mobile_methods")
		if evaluating and not frappe.db.get_value(
			"Instructor", {"user": frappe.session.user}, "must_change_password"
		):
			return
		if not path.startswith("/api"):
			abort(redirect("/instructor-app"))
	raise frappe.PermissionError


@frappe.whitelist(allow_guest=True, methods=["POST"])
def login(usr: str, pwd: str):
	"""Sign in with the military number, or with the linked user's email or username."""
	user = find_user(usr.strip())
	if not user:
		# The same answer as for a wrong password, so numbers cannot be probed.
		raise frappe.AuthenticationError
	frappe.form_dict.usr, frappe.form_dict.pwd = user, pwd
	# The standard login, with its attempt limits, two factor and password expiry rules.
	if frappe.local.login_manager.login() is False:
		frappe.throw(_("This account needs an extra login step. Sign in from the main site."))
	return get_session()


def find_user(usr):
	"""The instructor's user, from a military number, an email or a username."""
	user = (
		frappe.db.get_value("Instructor", usr, "user")
		or frappe.db.get_value("User", {"username": usr}, "name")
		or usr
	)
	return user if can_use_app(user) else None


def can_use_app(user):
	"""Instructors holding the role of a kind of person they evaluate: soldiers, prisoners."""
	return bool(frappe.db.exists("Instructor", {"user": user})) and bool(set(get_instructor_roles().values()) & set(frappe.get_roles(user)))


def get_kinds(user):
	"""The kinds of person this user evaluates, such as ["Soldier", "Prisoner"]."""
	roles = set(frappe.get_roles(user))
	return [subject for subject, role in get_instructor_roles().items() if role in roles]


@frappe.whitelist(allow_guest=True)
def get_session():
	if frappe.session.user == "Guest":
		return {}
	return {"csrf_token": get_csrf_token(), "profile": get_profile()}


def _instructor(*fields):
	if not can_use_app(frappe.session.user):
		frappe.throw(_("Your user is not linked to an Instructor record."), frappe.PermissionError)
	return frappe.db.get_value("Instructor", {"user": frappe.session.user}, ["name", *fields], as_dict=True)


def get_profile():
	if not can_use_app(frappe.session.user):
		return None
	profile = _instructor(
		"instructor_name", "camp", "phone", "blood_group", "photo", "must_change_password"
	)
	profile.categories = [
		_(category)
		for category in frappe.get_all(
			"Instructor Category",
			filters={"parent": profile.name, "parenttype": "Instructor"},
			pluck="category",
			order_by="idx",
		)
	]
	profile.kinds = get_kinds(frappe.session.user)
	return profile


@frappe.whitelist()
def get_home():
	home = evaluation.get_home_data()
	home["labels"] = {name: _(name) for name in home["categories"]}
	return home


SUMMARY_FIELDS = [
	"name", "evaluation_template", "date", "category", "evaluation_type",
	"final_percentage", "total_strength", "present_count", "docstatus", "creation", "camp",
]


def _session_doctypes():
	"""Evaluation Session, and the sessions other apps record (jail: Prisoner Evaluation Session)."""
	return frappe.get_hooks("ratings_session_doctypes")


def _alsiriyas(sessions):
	names = {}
	for row in frappe.get_all(
		"Session Alsiriya",
		filters={"parent": ["in", sessions or [""]], "parenttype": "Evaluation Session"},
		fields=["parent", "alsiriya.alsiriya_name"],
		order_by="idx",
	):
		names.setdefault(row.parent, []).append(row.alsiriya_name)
	return names


@frappe.whitelist()
def get_records(start: int = 0, days: int = 0, template: str | None = None, alsiriya: str | None = None):
	"""This instructor's evaluations of every kind, newest first. `days`: 1 is today, 0 is any date."""
	start = cint(start)
	mine = {"instructor": _instructor().name, "docstatus": ["in", [1, 2]]}
	filters = dict(mine)
	if cint(days) > 0:
		filters["date"] = [">=", add_days(today(), 1 - cint(days))]
	if template:
		filters["evaluation_template"] = template
	rows = []
	for doctype in _session_doctypes():
		these = dict(filters)
		if alsiriya:
			# Only soldier sessions are recorded by Alsiriya.
			if doctype != "Evaluation Session":
				continue
			these["name"] = [
				"in",
				frappe.get_all(
					"Session Alsiriya", filters={"alsiriya": alsiriya, "parenttype": doctype}, pluck="parent"
				)
				or [""],
			]
		for row in frappe.get_all(
			doctype,
			filters=these,
			fields=SUMMARY_FIELDS,
			order_by="date desc, creation desc",
			limit=start + PAGE_LENGTH + 1,
		):
			row.doctype = doctype
			rows.append(row)
	rows.sort(key=lambda row: (row.date, row.creation), reverse=True)
	sessions = rows[start : start + PAGE_LENGTH + 1]
	alsiriyas = _alsiriyas([row.name for row in sessions if row.doctype == "Evaluation Session"])
	for session in sessions:
		session.category = _(session.category)
		session.units = alsiriyas.get(session.name, []) if session.doctype == "Evaluation Session" else [session.camp]
		del session.creation
	result = {"records": sessions[:PAGE_LENGTH], "more": len(sessions) > PAGE_LENGTH}
	if not start:
		# Filter choices: only what this instructor has recorded.
		result["templates"] = sorted(
			{name for doctype in _session_doctypes() for name in frappe.get_all(doctype, filters=mine, pluck="evaluation_template")}
		)
		result["alsiriyas"] = frappe.get_all(
			"Session Alsiriya",
			filters={"parenttype": "Evaluation Session", "parent": ["in", frappe.get_all("Evaluation Session", filters=mine, pluck="name") or [""]]},
			fields=["alsiriya as name", "alsiriya.alsiriya_name as label"],
			distinct=True,
			order_by="label",
		)
	return result


@frappe.whitelist()
def get_record(name: str):
	doctype = next((doctype for doctype in _session_doctypes() if frappe.db.exists(doctype, name)), None)
	if not doctype or frappe.db.get_value(doctype, name, "instructor") != _instructor().name:
		frappe.throw(_("You can only open your own evaluations."), frappe.PermissionError)
	session = frappe.get_doc(doctype, name)
	soldiers = doctype == "Evaluation Session"
	person = "soldier" if soldiers else "prisoner"

	def scores(rows):
		return [
			{"item_name": row.item_name, "score": row.score, "maximum_score": row.maximum_score} for row in rows
		]

	return {
		"name": session.name,
		"evaluation_template": session.evaluation_template,
		"date": session.date,
		"category": _(session.category),
		"evaluation_type": session.evaluation_type,
		"cancelled": session.docstatus == 2,
		"final_percentage": session.final_percentage,
		"total_strength": session.total_strength,
		"present_count": session.present_count,
		"absent_count": session.absent_count,
		"excused_count": session.get("excused_count"),
		"unit_label": _("Alsiriya") if soldiers else _("Camp"),
		"units": _alsiriyas([name]).get(name, []) if soldiers else [session.camp],
		"group_scores": scores(session.group_scores),
		"attendees": [
			{
				"person": row.get(person),
				"person_name": row.get(person + "_name"),
				"status": row.status,
				"percentage": row.percentage,
				"scores": scores(parse_item_scores(row.item_scores)),
			}
			for row in session.attendees
		],
	}


@frappe.whitelist(methods=["POST"])
def keep_phone_password():
	"""First login: the instructor keeps the phone number as the password and starts evaluating."""
	frappe.db.set_value("Instructor", _instructor().name, "must_change_password", 0)


@frappe.whitelist(methods=["POST"])
def change_password(new_password: str, old_password: str | None = None):
	"""On the first login the phone was just used to sign in, so only the new password is asked for."""
	instructor = _instructor("must_change_password", "phone")
	user = frappe.session.user
	if not instructor.must_change_password:
		tracker = get_login_attempt_tracker(user)
		try:
			check_password(user, old_password or "")
		except frappe.AuthenticationError:
			tracker.add_failure_attempt()
			# Not an authentication error: that would sign the instructor out of the app.
			frappe.throw(_("The current password is wrong."))
		tracker.add_success_attempt()
	if len(new_password) < MINIMUM_PASSWORD_LENGTH:
		frappe.throw(_("The password must have at least {0} characters.").format(MINIMUM_PASSWORD_LENGTH))
	if new_password in (old_password, instructor.phone):
		frappe.throw(_("The new password must be different."))
	feedback = (test_password_strength(new_password) or {}).get("feedback")
	if feedback and not feedback.get("password_policy_validation_passed"):
		frappe.throw(_("The password is too easy to guess."))
	update_password(user, new_password)
	frappe.db.set_value("User", user, "last_password_reset_date", today(), update_modified=False)
	frappe.db.set_value("Instructor", instructor.name, "must_change_password", 0)
	clear_sessions(user, keep_current=True, force=True)
