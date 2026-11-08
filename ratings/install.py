import frappe


def after_install():
	_ensure_roles()
	_ensure_evaluation_categories()


def after_migrate():
	_ensure_roles()
	_ensure_evaluation_categories()
	_backfill_result_instructors()


def before_install():
	_ensure_roles()


def _ensure_evaluation_categories():
	for category in ("Officer", "Soldier", "Recruit"):
		if not frappe.db.exists("Evaluation Category", category):
			frappe.get_doc(
				{
					"doctype": "Evaluation Category",
					"category": category,
				}
			).insert(ignore_permissions=True)


def _backfill_result_instructors():
	frappe.db.sql(
		"""
		UPDATE `tabSoldier Evaluation Log` result
		INNER JOIN `tabEvaluation Session` session ON session.name = result.session
		SET result.instructor = session.instructor
		WHERE result.instructor IS NULL OR result.instructor = ''
		"""
	)
	frappe.db.sql(
		"""
		UPDATE `tabGroup Evaluation Log` result
		INNER JOIN `tabEvaluation Session` session ON session.name = result.session
		SET result.instructor = session.instructor
		WHERE result.instructor IS NULL OR result.instructor = ''
		"""
	)


def _ensure_roles():
	for role_name in ("Ratings Manager", "Ratings Instructor"):
		if not frappe.db.exists("Role", role_name):
			frappe.get_doc(
				{
					"doctype": "Role",
					"role_name": role_name,
					"desk_access": 1,
				}
			).insert(ignore_permissions=True)
