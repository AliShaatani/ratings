import frappe

READ_TYPES = (None, "read", "select", "print", "report", "export", "email")


def _is_manager(user=None):
	user = user or frappe.session.user
	return user == "Administrator" or bool({"Ratings Manager", "System Manager"} & set(frappe.get_roles(user)))


def _can_read_directory(user):
	"""Managers, and other apps' users holding the read-only directory role."""
	return _is_manager(user) or "Ratings Directory Reader" in frappe.get_roles(user)


def has_app_permission():
	"""Whether the Ratings tile is shown to the current user."""
	return _is_manager() or "Ratings Instructor" in frappe.get_roles()


def get_camp_query(user=None):
	user = user or frappe.session.user
	if _can_read_directory(user):
		return ""
	camp = frappe.db.get_value("Instructor", {"user": user}, "camp")
	return f"`tabCamp`.name = {frappe.db.escape(camp)}" if camp else "1=0"


def get_battalion_query(user=None):
	user = user or frappe.session.user
	if _can_read_directory(user):
		return ""
	camp = frappe.db.get_value("Instructor", {"user": user}, "camp")
	return f"`tabBattalion`.camp = {frappe.db.escape(camp)}" if camp else "1=0"


def get_alsiriya_query(user=None):
	user = user or frappe.session.user
	if _can_read_directory(user):
		return ""
	camp = frappe.db.get_value("Instructor", {"user": user}, "camp")
	return f"`tabAlsiriya`.camp = {frappe.db.escape(camp)}" if camp else "1=0"


def get_soldier_query(user=None):
	user = user or frappe.session.user
	if _can_read_directory(user):
		return ""
	instructor = frappe.db.get_value("Instructor", {"user": user}, ["name", "camp"], as_dict=True)
	if not instructor:
		return "1=0"
	return (
		f"`tabSoldier`.camp = {frappe.db.escape(instructor.camp)} and "
		"`tabSoldier`.category in (select category from `tabInstructor Category` "
		f"where parent = {frappe.db.escape(instructor.name)} and parenttype = 'Instructor')"
	)


def get_template_query(user=None):
	user = user or frappe.session.user
	if _is_manager(user):
		return ""
	instructor = frappe.db.get_value("Instructor", {"user": user}, "name")
	if not instructor:
		return "1=0"
	return (
		"`tabEvaluation Template`.is_active = 1 and `tabEvaluation Template`.name in "
		"(select parent from `tabEvaluation Template Category` where parenttype = 'Evaluation Template' "
		"and category in (select category from `tabInstructor Category` "
		f"where parent = {frappe.db.escape(instructor)} and parenttype = 'Instructor'))"
	)


def get_session_query(user=None):
	user = user or frappe.session.user
	if _is_manager(user):
		return ""
	instructor = frappe.db.get_value(
		"Instructor", {"user": user}, ["name", "camp"], as_dict=True
	)
	if not instructor:
		return "1=0"
	return _session_scope("`tabEvaluation Session`", instructor)


def get_soldier_log_query(user=None):
	user = user or frappe.session.user
	if _is_manager(user):
		return ""
	instructor = frappe.db.get_value("Instructor", {"user": user}, ["name", "camp"], as_dict=True)
	if not instructor:
		return "1=0"
	return (
		"`tabSoldier Evaluation Log`.session in "
		"(select es.name from `tabEvaluation Session` es where "
		+ _session_scope("es", instructor)
		+ f") and (`tabSoldier Evaluation Log`.camp = {frappe.db.escape(instructor.camp)}"
		f" or `tabSoldier Evaluation Log`.instructor = {frappe.db.escape(instructor.name)})"
	)


def get_group_log_query(user=None):
	user = user or frappe.session.user
	if _is_manager(user):
		return ""
	instructor = frappe.db.get_value("Instructor", {"user": user}, "name")
	if not instructor:
		return "1=0"
	instructor_doc = frappe.get_doc("Instructor", instructor)
	return (
		"`tabGroup Evaluation Log`.session in "
		"(select es.name from `tabEvaluation Session` es where "
		+ _session_scope("es", {"name": instructor, "camp": instructor_doc.camp})
		+ ")"
	)


def has_scope_permission(doc, ptype=None, user=None):
	"""A record outside the user's list cannot be opened by its link either."""
	if _can_read_directory(user or frappe.session.user) or doc.is_new():
		return True
	condition = SCOPE_QUERIES[doc.doctype](user)
	return not condition or bool(
		frappe.db.sql(f"select 1 from `tab{doc.doctype}` where name = %s and ({condition})", doc.name)
	)


SCOPE_QUERIES = {
	"Camp": get_camp_query,
	"Battalion": get_battalion_query,
	"Alsiriya": get_alsiriya_query,
	"Soldier": get_soldier_query,
	"Evaluation Template": get_template_query,
}


def has_session_permission(doc, ptype=None, user=None):
	user = user or frappe.session.user
	# Results are corrected by cancelling and recording again, never by editing.
	# Frappe also asks for write while saving the cancellation.
	if ptype == "cancel" or (ptype == "write" and doc.docstatus == 2):
		return user == "Administrator" or "System Manager" in frappe.get_roles(user)
	return ptype in READ_TYPES and _is_in_session_scope(doc.name, user)


def has_soldier_log_permission(doc, ptype=None, user=None):
	user = user or frappe.session.user
	if ptype not in READ_TYPES or not _is_in_session_scope(doc.session, user):
		return False
	if _is_manager(user):
		return True
	instructor = frappe.db.get_value("Instructor", {"user": user}, ["name", "camp"], as_dict=True)
	return doc.camp == instructor.camp or doc.instructor == instructor.name


def has_group_log_permission(doc, ptype=None, user=None):
	return ptype in READ_TYPES and _is_in_session_scope(doc.session, user or frappe.session.user)


def _is_in_session_scope(session, user):
	condition = get_session_query(user)
	return not condition or bool(
		frappe.db.sql(f"select 1 from `tabEvaluation Session` where name = %s and ({condition})", session)
	)


def _session_scope(alias, instructor):
	return (
		f"{alias}.category in (select category from `tabInstructor Category` "
		f"where parent = {frappe.db.escape(instructor['name'])} and parenttype = 'Instructor') "
		f"and ({alias}.instructor = {frappe.db.escape(instructor['name'])} or exists (select 1 from `tabSession Alsiriya` sc "
		f"where sc.parent = {alias}.name and sc.parenttype = 'Evaluation Session' "
		f"and sc.camp = {frappe.db.escape(instructor['camp'])}))"
	)

