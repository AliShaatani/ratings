import frappe
from frappe import _

from ratings.ratings.report.utils import add_instructor_scope


def execute(filters=None):
	filters = frappe._dict(filters or {})
	group_conditions = ["group_log.evaluation_template = %s"]
	group_values = [filters.evaluation_template]
	individual_conditions = [
		"soldier_log.evaluation_template = %s",
		"eval_session.evaluation_type = 'Individual'",
	]
	individual_values = [filters.evaluation_template]
	for key, operator in (("from_date", ">="), ("to_date", "<=")):
		if filters.get(key):
			group_conditions.append(f"group_log.date {operator} %s")
			group_values.append(filters[key])
			individual_conditions.append(f"soldier_log.date {operator} %s")
			individual_values.append(filters[key])
	if filters.get("camp"):
		group_conditions.append("group_session.camp = %s")
		group_values.append(filters.camp)
		individual_conditions.append("eval_session.camp = %s")
		individual_values.append(filters.camp)
	if filters.get("battalion"):
		group_conditions.append("group_log.battalion = %s")
		group_values.append(filters.battalion)
		individual_conditions.append("soldier_log.battalion = %s")
		individual_values.append(filters.battalion)
	if filters.get("alsiriya"):
		group_conditions.append("group_alsiriya.alsiriya = %s")
		group_values.append(filters.alsiriya)
		individual_conditions.append("soldier_log.alsiriya = %s")
		individual_values.append(filters.alsiriya)
	add_instructor_scope(group_conditions, group_values, "group_session")
	add_instructor_scope(individual_conditions, individual_values, "eval_session")

	columns = [
		{"label": _("Alsiriya"), "fieldname": "alsiriya", "fieldtype": "Link", "options": "Alsiriya", "width": 160},
		{"label": _("Battalion"), "fieldname": "battalion", "fieldtype": "Link", "options": "Battalion", "width": 160},
		{"label": _("Sessions"), "fieldname": "session_count", "fieldtype": "Int", "width": 100},
		{"label": _("Average Percentage"), "fieldname": "average_percentage", "fieldtype": "Percent", "width": 150},
		{"label": _("Present"), "fieldname": "present_count", "fieldtype": "Int", "width": 100},
		{"label": _("Absent"), "fieldname": "absent_count", "fieldtype": "Int", "width": 100},
		{"label": _("In Jail"), "fieldname": "excused_count", "fieldtype": "Int", "width": 100},
	]
	data = frappe.db.sql(
		f"""
		select unit_sessions.alsiriya, unit_sessions.battalion, count(*) as session_count,
			avg(unit_sessions.percentage) as average_percentage,
			sum(unit_sessions.present_count) as present_count,
			sum(unit_sessions.absent_count) as absent_count,
			sum(unit_sessions.excused_count) as excused_count
		from (
			select group_alsiriya.alsiriya, group_log.battalion, group_log.name as session_id,
				group_log.percentage, group_log.present_count, group_log.absent_count,
				group_log.excused_count
			from `tabGroup Evaluation Log` group_log
			join `tabEvaluation Session` group_session on group_session.name = group_log.session
			join `tabGroup Log Alsiriya` group_alsiriya on group_alsiriya.parent = group_log.name
			where {' AND '.join(group_conditions)}
			union all
			select soldier_log.alsiriya, soldier_log.battalion, soldier_log.session as session_id,
				avg(case when soldier_log.status = 'Present' then soldier_log.percentage end) as percentage,
				sum(soldier_log.status = 'Present') as present_count,
				sum(soldier_log.status = 'Absent') as absent_count,
				sum(soldier_log.status not in ('Present', 'Absent')) as excused_count
			from `tabSoldier Evaluation Log` soldier_log
			join `tabEvaluation Session` eval_session on eval_session.name = soldier_log.session
			where {' AND '.join(individual_conditions)}
			group by soldier_log.session, soldier_log.alsiriya, soldier_log.battalion
		) unit_sessions
		group by unit_sessions.alsiriya, unit_sessions.battalion
		order by unit_sessions.alsiriya
		""",
		group_values + individual_values,
		as_dict=True,
	)
	return columns, data
