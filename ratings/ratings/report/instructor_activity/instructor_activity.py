import frappe
from frappe import _
from frappe.utils import today

from ratings.ratings.report.utils import add_instructor_scope


def execute(filters=None):
	filters = frappe._dict(filters or {})
	values = []
	conditions = ["eval_session.docstatus = 1"]
	for key, operator in (("from_date", ">="), ("to_date", "<=")):
		if filters.get(key):
			conditions.append(f"eval_session.date {operator} %s")
			values.append(filters[key])
	add_instructor_scope(conditions, values, "eval_session")
	columns = [
		{"label": _("Instructor"), "fieldname": "instructor", "fieldtype": "Link", "options": "Instructor", "width": 180},
		{"label": _("Sessions"), "fieldname": "session_count", "fieldtype": "Int", "width": 100},
		{"label": _("Last Evaluation"), "fieldname": "last_evaluation", "fieldtype": "Date", "width": 120},
		{"label": _("Recorded Today"), "fieldname": "recorded_today", "fieldtype": "Int", "width": 120},
	]
	data = frappe.db.sql(
		f"""
		select eval_session.instructor, count(*) as session_count, max(eval_session.date) as last_evaluation,
			sum(eval_session.date = %s) as recorded_today
		from `tabEvaluation Session` eval_session
		where {' AND '.join(conditions)}
		group by eval_session.instructor
		order by session_count desc
		""",
		[today(), *values],
		as_dict=True,
	)
	return columns, data
