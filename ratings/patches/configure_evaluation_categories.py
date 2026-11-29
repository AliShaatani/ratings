import frappe


def execute():
	"""Describe existing categories, and keep old Select values valid as Links."""
	for doctype in (
		"Evaluation Template Category",
		"Evaluation Session",
		"Soldier Evaluation Log",
		"Group Evaluation Log",
	):
		for category in set(frappe.get_all(doctype, pluck="category")):
			if category and not frappe.db.exists("Evaluation Category", category):
				frappe.get_doc({"doctype": "Evaluation Category", "category": category}).insert(
					ignore_permissions=True
				)
	for category in frappe.get_all(
		"Evaluation Category", fields=["name", "subject_doctype", "instructor_role"]
	):
		frappe.db.set_value(
			"Evaluation Category",
			category.name,
			{
				"subject_doctype": category.subject_doctype or "Soldier",
				"instructor_role": category.instructor_role or "Ratings Instructor",
			},
		)
