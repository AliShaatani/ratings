import frappe
from frappe import _

from ratings.ratings.report.utils import add_instructor_scope


def execute(filters=None):
	filters = frappe._dict(filters or {})
	values = [filters.soldier]
	conditions = ["log.soldier = %s"]
	for key, operator in (("evaluation_template", "="), ("from_date", ">="), ("to_date", "<=")):
		if filters.get(key):
			conditions.append(f"log.{key} {operator} %s")
			values.append(filters[key])
	add_instructor_scope(conditions, values, "eval_session", "log")
	columns = [
		{"label": _("Evaluation Log"), "fieldname": "log", "fieldtype": "Link", "options": "Soldier Evaluation Log", "width": 160},
		{"label": _("Date"), "fieldname": "date", "fieldtype": "Date", "width": 110},
		{"label": _("Evaluation Template"), "fieldname": "evaluation_template", "fieldtype": "Link", "options": "Evaluation Template", "width": 180},
		{"label": _("Status"), "fieldname": "status", "fieldtype": "Data", "width": 100},
		{"label": _("Percentage"), "fieldname": "percentage", "fieldtype": "Percent", "width": 110},
		{"label": _("Item Breakdown"), "fieldname": "item_breakdown", "fieldtype": "Data", "width": 350},
	]
	data = frappe.db.sql(
		f"""
		select log.name as log, log.date, log.evaluation_template, log.status,
			case when log.status in ('Present', 'Absent') then log.percentage end as percentage,
			(select group_concat(concat(item.item_name, ': ', cast(item.score as double), '/', cast(item.maximum_score as double)) order by item.idx separator ', ')
			 from `tabLog Item` item where item.parent = log.name) as item_breakdown
		from `tabSoldier Evaluation Log` log
		join `tabEvaluation Session` eval_session on eval_session.name = log.session
		where {' AND '.join(conditions)}
		order by log.date, log.creation
		""",
		values,
		as_dict=True,
	)
	for row in data:
		row.status = _(row.status)
	return columns, data
