import frappe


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
	instructor = frappe.db.get_value("Instructor", {"user": user}, "name")
	if not instructor:
		return "1=0"
	instructor_doc = frappe.get_doc("Instructor", instructor)
	return (
		"`tabSoldier Evaluation Log`.session in "
		"(select es.name from `tabEvaluation Session` es where "
		+ _session_scope("es", {"name": instructor, "camp": instructor_doc.camp})
		+ ")"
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


def has_session_permission(doc, user=None, permission_type=None):
	user = user or frappe.session.user
	if permission_type not in (None, "read", "print", "report", "export"):
		return False
	if _is_manager(user):
		return True
	instructor = frappe.db.get_value(
		"Instructor", {"user": user}, ["name", "camp"], as_dict=True
	)
	if not instructor:
		return False
	categories = frappe.get_all(
		"Instructor Category",
		filters={"parent": instructor.name, "parenttype": "Instructor"},
		pluck="category",
	)
	if doc.category not in categories:
		return False
	return any(
		frappe.db.get_value("Session Alsiriya", row.name, "camp") == instructor.camp
		for row in frappe.get_all(
			"Session Alsiriya",
			filters={"parent": doc.name, "parenttype": "Evaluation Session"},
			fields=["name"],
		)
	)


def has_soldier_log_permission(doc, user=None, permission_type=None):
	user = user or frappe.session.user
	if _is_manager(user):
		return permission_type in (None, "read")
	if permission_type not in (None, "read"):
		return False
	return _has_log_scope(doc.session, user)


def has_group_log_permission(doc, user=None, permission_type=None):
	user = user or frappe.session.user
	if _is_manager(user):
		return permission_type in (None, "read")
	if permission_type not in (None, "read"):
		return False
	return _has_log_scope(doc.session, user)


def _session_scope(alias, instructor):
	return (
		f"{alias}.category in (select category from `tabInstructor Category` "
		f"where parent = {frappe.db.escape(instructor['name'])} and parenttype = 'Instructor') "
		"and exists (select 1 from `tabSession Alsiriya` sc "
		f"where sc.parent = {alias}.name and sc.parenttype = 'Evaluation Session' "
		f"and sc.camp = {frappe.db.escape(instructor['camp'])})"
	)


def _has_log_scope(session_name, user):
	session = frappe.get_doc("Evaluation Session", session_name)
	return has_session_permission(session, user)
