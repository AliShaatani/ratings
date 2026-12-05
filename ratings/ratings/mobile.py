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
from ratings.ratings.doctype.instructor.instructor import is_app_user
from ratings.ratings.roster import get_categories
from ratings.ratings.scoring import parse_item_scores

# All a phone account may call. Evaluating waits until the first password, the phone, is changed.
ACCOUNT_METHODS = {
	"logout",
	*(f"ratings.ratings.mobile.{name}" for name in ("login", "get_session", "change_password")),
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
		if method in EVALUATION_METHODS and not frappe.db.get_value(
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
	"""Soldier instructors only: prison guards use the main site."""
	return bool(frappe.db.exists("Instructor", {"user": user})) and "Ratings Instructor" in frappe.get_roles(user)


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
			filters={
				"parent": profile.name,
				"parenttype": "Instructor",
				"category": ["in", get_categories()],
			},
			pluck="category",
			order_by="idx",
		)
	]
	return profile


@frappe.whitelist()
def get_home():
	home = evaluation.get_home_data()
	home["labels"] = {name: _(name) for name in home["categories"]}
	return home


@frappe.whitelist()
def get_records(start: int = 0, days: int = 0, template: str | None = None, alsiriya: str | None = None):
	"""The evaluations this instructor submitted, newest first. `days`: 1 is today, 0 is any date."""
	instructor = _instructor().name
	mine = {"instructor": instructor, "docstatus": ["in", [1, 2]]}
	filters = dict(mine)
	if cint(days) > 0:
		filters["date"] = [">=", add_days(today(), 1 - cint(days))]
	if template:
		filters["evaluation_template"] = template
	if alsiriya:
		filters["name"] = [
			"in",
			frappe.get_all(
				"Session Alsiriya",
				filters={"alsiriya": alsiriya, "parenttype": "Evaluation Session"},
				pluck="parent",
			)
			or [""],
		]
	sessions = frappe.get_all(
		"Evaluation Session",
		filters=filters,
		fields=[
			"name",
			"evaluation_template",
			"date",
			"category",
			"evaluation_type",
			"final_percentage",
			"total_strength",
			"present_count",
			"docstatus",
		],
		order_by="date desc, creation desc",
		limit_start=cint(start),
		limit=PAGE_LENGTH + 1,
	)
	names = {}
	for row in frappe.get_all(
		"Session Alsiriya",
		filters={"parent": ["in", [s.name for s in sessions] or [""]], "parenttype": "Evaluation Session"},
		fields=["parent", "alsiriya.alsiriya_name"],
		order_by="idx",
	):
		names.setdefault(row.parent, []).append(row.alsiriya_name)
	for session in sessions:
		session.category = _(session.category)
		session.alsiriyas = names.get(session.name, [])
	result = {"records": sessions[:PAGE_LENGTH], "more": len(sessions) > PAGE_LENGTH}
	if not cint(start):
		# Filter choices: only what this instructor has recorded.
		result["templates"] = frappe.get_all(
			"Evaluation Session", filters=mine, pluck="evaluation_template", distinct=True, order_by="evaluation_template"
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
	if frappe.db.get_value("Evaluation Session", name, "instructor") != _instructor().name:
		frappe.throw(_("You can only open your own evaluations."), frappe.PermissionError)
	session = frappe.get_doc("Evaluation Session", name)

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
		"excused_count": session.excused_count,
		"alsiriyas": [
			row.alsiriya_name
			for row in frappe.get_all(
				"Session Alsiriya",
				filters={"parent": name, "parenttype": "Evaluation Session"},
				fields=["alsiriya.alsiriya_name"],
				order_by="idx",
			)
		],
		"group_scores": scores(session.group_scores),
		"attendees": [
			{
				"soldier": row.soldier,
				"soldier_name": row.soldier_name,
				"status": row.status,
				"percentage": row.percentage,
				"scores": scores(parse_item_scores(row.item_scores)),
			}
			for row in session.attendees
		],
	}


@frappe.whitelist(methods=["POST"])
def change_password(old_password: str, new_password: str):
	instructor = _instructor()
	user = frappe.session.user
	tracker = get_login_attempt_tracker(user)
	try:
		check_password(user, old_password)
	except frappe.AuthenticationError:
		tracker.add_failure_attempt()
		# Not an authentication error: that would sign the instructor out of the app.
		frappe.throw(_("The current password is wrong."))
	tracker.add_success_attempt()
	if len(new_password) < MINIMUM_PASSWORD_LENGTH:
		frappe.throw(_("The password must have at least {0} characters.").format(MINIMUM_PASSWORD_LENGTH))
	if new_password == old_password:
		frappe.throw(_("The new password must be different."))
	feedback = (test_password_strength(new_password) or {}).get("feedback")
	if feedback and not feedback.get("password_policy_validation_passed"):
		frappe.throw(_("The password is too easy to guess."))
	update_password(user, new_password)
	frappe.db.set_value("User", user, "last_password_reset_date", today(), update_modified=False)
	frappe.db.set_value("Instructor", instructor.name, "must_change_password", 0)
	clear_sessions(user, keep_current=True, force=True)
