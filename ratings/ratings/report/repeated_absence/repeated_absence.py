import frappe
from frappe import _

from ratings.ratings.report.utils import build_scope


def execute(filters=None):
	filters = frappe._dict(filters or {})
	values = []
	scope = build_scope(filters, "log", "eval_session", values)
	columns = [
		{"label": _("Military Number"), "fieldname": "soldier", "fieldtype": "Link", "options": "Soldier", "width": 150},
		{"label": _("Soldier Name"), "fieldname": "soldier_name", "fieldtype": "Data", "width": 180},
		{"label": _("Alsiriya"), "fieldname": "alsiriya", "fieldtype": "Link", "options": "Alsiriya", "width": 140},
		{"label": _("Battalion"), "fieldname": "battalion", "fieldtype": "Link", "options": "Battalion", "width": 140},
		{"label": _("Category"), "fieldname": "category", "fieldtype": "Data", "width": 100},
		{"label": _("Absence Count"), "fieldname": "absence_count", "fieldtype": "Int", "width": 120},
	]
	data = frappe.db.sql(
		f"""
		select log.soldier, soldier.soldier_name, log.alsiriya, log.battalion,
			log.category, count(*) as absence_count
		from `tabSoldier Evaluation Log` log
		join `tabEvaluation Session` eval_session on eval_session.name = log.session
		join `tabSoldier` soldier on soldier.name = log.soldier
		where log.status = 'Absent' and {scope}
		group by log.soldier, soldier.soldier_name, log.alsiriya, log.battalion, log.category
		order by absence_count desc, soldier.soldier_name
		""",
		values,
		as_dict=True,
	)
	for row in data:
		row.category = _(row.category)
	return columns, data
