import frappe


def execute():
	frappe.reload_doc("ratings", "doctype", "evaluation_session")
	frappe.db.sql(
		"""update `tabEvaluation Session` s
		join `tabInstructor` i on i.name = s.instructor
		set s.camp = i.camp where ifnull(s.camp, '') = ''"""
	)
