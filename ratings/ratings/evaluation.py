import json

import frappe
from frappe import _
from frappe.utils import add_days, cint, getdate, today

from ratings.ratings.roster import get_categories, get_roster
from ratings.ratings.scoring import (
	get_template_categories,
	get_template_items,
	lock,
	parse_payload,
	validate_date,
)


def _is_manager():
	return frappe.session.user == "Administrator" or bool(
		{"Ratings Manager", "System Manager"} & set(frappe.get_roles())
	)


def _get_instructor():
	if not _is_manager() and "Ratings Instructor" not in frappe.get_roles():
		frappe.throw(_("Your user is not linked to an Instructor record."), frappe.PermissionError)
	instructor = frappe.db.get_value(
		"Instructor",
		{"user": frappe.session.user},
		["name", "camp"],
		as_dict=True,
	)
	if not instructor and _is_manager():
		return frappe._dict(name=None, camp=None, manager=True)
	if instructor and _is_manager():
		instructor.manager = True
	if not instructor:
		frappe.throw(_("Your user is not linked to an Instructor record."), frappe.PermissionError)
	return instructor


def _categories(instructor):
	return frappe.get_all(
		"Instructor Category",
		filters={
			"parent": instructor.name,
			"parenttype": "Instructor",
			"category": ["in", get_categories() or [""]],
		},
		pluck="category",
	)


def _ensure_template_access(template_name, category, instructor):
	template = frappe.get_doc("Evaluation Template", template_name)
	if not template.is_active:
		frappe.throw(_("This evaluation template is inactive."))
	allowed_categories = set(get_template_categories(template.name)) & set(get_categories())
	if category not in allowed_categories or (
		not instructor.get("manager") and category not in _categories(instructor)
	):
		frappe.throw(_("You are not permitted to use this evaluation template for the selected category."), frappe.PermissionError)
	return template


def _validate_alsiriya_access(alsiriya_names, category, instructor, battalion=None):
	alsiriya_names = list(dict.fromkeys(alsiriya_names or []))
	if not alsiriya_names:
		frappe.throw(_("Select at least one Alsiriya."))
	alsiriyas = frappe.get_all(
		"Alsiriya",
		filters={"name": ["in", alsiriya_names]},
		fields=["name", "camp", "battalion"],
	)
	if len(alsiriyas) != len(alsiriya_names):
		frappe.throw(_("One or more selected Alsiriya were not found."))
	if not instructor.get("manager") and any(alsiriya.camp != instructor.camp for alsiriya in alsiriyas):
		frappe.throw(_("You can only evaluate Alsiriya in your camp."), frappe.PermissionError)
	if len({alsiriya.camp for alsiriya in alsiriyas}) > 1:
		frappe.throw(_("All selected Alsiriya must be in the same camp."))
	if battalion and any(alsiriya.battalion != battalion for alsiriya in alsiriyas):
		frappe.throw(_("Every selected Alsiriya must belong to the selected Battalion."))
	return alsiriyas


def _already_recorded(template, date, alsiriya_names, category, soldier_names=None):
	if soldier_names is not None:
		logs = frappe.get_all(
			"Soldier Evaluation Log",
			filters={
				"evaluation_template": template,
				"date": date,
				"soldier": ["in", soldier_names] if soldier_names else ["in", [""]],
			},
			fields=["soldier.soldier_name"],
		)
		return [row.soldier_name for row in logs]

	recorded = set()
	for session in frappe.get_all(
		"Evaluation Session",
		filters={
			"evaluation_template": template,
			"date": date,
			"category": category,
			"docstatus": 1,
			"attendance_mode": "Count Only",
		},
		pluck="name",
	):
		for row in frappe.get_all(
			"Session Alsiriya",
			filters={"parent": session, "parenttype": "Evaluation Session", "alsiriya": ["in", alsiriya_names]},
			pluck="alsiriya",
		):
			recorded.add(row)
	return frappe.get_all(
		"Alsiriya",
		filters={"name": ["in", list(recorded) or [""]]},
		pluck="alsiriya_name",
		order_by="alsiriya_name",
	)


@frappe.whitelist()
def get_home_data():
	instructor = _get_instructor()
	is_manager = bool(instructor.get("manager"))
	category_names = get_categories() if is_manager else _categories(instructor)
	date = today()
	templates = frappe.get_all(
		"Evaluation Template",
		filters={"is_active": 1},
		fields=["name", "evaluation_name", "evaluation_type", "attendance_mode"],
		order_by="evaluation_name",
	)
	eligible_templates = []
	for template in templates:
		template.categories = [
			category for category in get_template_categories(template.name) if category in category_names
		]
		if template.categories:
			eligible_templates.append(template)
	templates = eligible_templates
	alsiriyas = frappe.get_all(
		"Alsiriya",
		filters={} if is_manager else {"camp": instructor.camp},
		fields=["name", "alsiriya_name", "battalion", "battalion.battalion_name", "camp"],
		order_by="alsiriya_name",
	)
	alsiriya_names = [alsiriya.name for alsiriya in alsiriyas]
	template_names = [template.name for template in templates]
	recorded = {}
	sessions = []
	if alsiriya_names and template_names:
		sessions = frappe.get_all(
			"Evaluation Session",
			filters={
				"date": date,
				"docstatus": 1,
				"evaluation_template": ["in", template_names],
			},
			fields=["name", "evaluation_template"],
		)
	for session in sessions:
		for row in frappe.get_all(
			"Session Alsiriya",
			filters={
				"parent": session.name,
				"parenttype": "Evaluation Session",
				"alsiriya": ["in", alsiriya_names],
			},
			fields=["alsiriya"],
		):
			recorded.setdefault(row.alsiriya, []).append(session.evaluation_template)
	return {
		"instructor": instructor.name,
		"is_manager": is_manager,
		"date": date,
		"categories": sorted({c for t in templates for c in t.categories}),
		"camp": instructor.camp,
		"templates": templates,
		"alsiriyas": alsiriyas,
		"recorded": recorded,
		"stats": _home_stats() if is_manager else None,
		"setup_message": None,
	}


# Site-wide figures: only Ratings Manager and System Manager see them.
def _home_stats(days=30):
	sessions = {"docstatus": 1}
	start = add_days(today(), 1 - days)
	per_day = dict(
		frappe.get_all(
			"Evaluation Session",
			filters={**sessions, "date": [">=", start]},
			fields=["date", {"COUNT": "*", "as": "count"}],
			group_by="date",
			as_list=True,
		)
	)
	daily = [
		{"date": str(add_days(start, i)), "count": per_day.get(getdate(add_days(start, i)), 0)}
		for i in range(days)
	]
	return {
		"soldiers": frappe.db.count("Soldier"),
		"instructors": frappe.db.count("Instructor"),
		"evaluations": frappe.db.count("Evaluation Session", sessions),
		"days": days,
		"daily": daily,
		"daily_average": round(sum(row["count"] for row in daily) / days, 2),
	}


@frappe.whitelist()
def get_entry_data(template_name, category, alsiriya_names, date=None, battalion=None):
	instructor = _get_instructor()
	if isinstance(alsiriya_names, str):
		alsiriya_names = parse_payload(alsiriya_names, list, _("Invalid evaluation data."))
	date = validate_date(date)
	template = _ensure_template_access(template_name, category, instructor)
	alsiriyas = _validate_alsiriya_access(alsiriya_names, category, instructor, battalion)
	if template.evaluation_type == "Individual" and len(alsiriyas) != 1:
		frappe.throw(_("Individual evaluations require exactly one Alsiriya."))

	soldiers = get_roster([alsiriya.name for alsiriya in alsiriyas], category, date)
	items = get_template_items(template.name)
	attendance_mode = template.attendance_mode if template.evaluation_type == "Group" else "Roster"
	duplicates = []
	if template.evaluation_type == "Individual" or attendance_mode == "Roster":
		duplicates = _already_recorded(
			template.name,
			date,
			[alsiriya.name for alsiriya in alsiriyas],
			category,
			[soldier.name for soldier in soldiers],
		)
	else:
		duplicates = _already_recorded(
			template.name, date, [alsiriya.name for alsiriya in alsiriyas], category
		)
	return {
		"template": {
			"name": template.name,
			"evaluation_name": template.evaluation_name,
			"evaluation_type": template.evaluation_type,
			"calculation_method": template.calculation_method,
			"maximum_score": template.maximum_score,
			"attendance_mode": attendance_mode,
			"items": items,
		},
		"alsiriyas": alsiriyas,
		"soldiers": soldiers,
		"total_strength": len(soldiers),
		"excused_count": sum(bool(soldier.forced_status) for soldier in soldiers),
		"already_recorded": duplicates,
	}


@frappe.whitelist()
def save_evaluation(payload):
	instructor = _get_instructor()
	payload = parse_payload(payload, dict, _("Invalid evaluation data."))
	lock("Alsiriya", payload.get("alsiriyas") or [])
	attendees = payload.get("attendees") or []
	if not isinstance(attendees, list) or any(
		not isinstance(attendee, dict) for attendee in attendees
	):
		frappe.throw(_("Invalid attendee data."))

	template = _ensure_template_access(
		payload.get("evaluation_template"), payload.get("category"), instructor
	)
	alsiriya_names = payload.get("alsiriyas") or []
	alsiriyas = _validate_alsiriya_access(
		alsiriya_names, payload.get("category"), instructor, payload.get("battalion")
	)
	if template.evaluation_type == "Individual" and len(alsiriyas) != 1:
		frappe.throw(_("Individual evaluations require exactly one Alsiriya."))

	date = validate_date(payload.get("date"))
	roster = get_roster([alsiriya.name for alsiriya in alsiriyas], payload["category"], date)
	attendance_mode = template.attendance_mode if template.evaluation_type == "Group" else "Roster"
	if attendance_mode == "Count Only":
		total_strength = payload.get("total_strength")
		absent_count = payload.get("absent_count")
		if total_strength is None or absent_count is None:
			frappe.throw(_("Enter Total Strength and Absent Count for Count Only evaluations."))
		excused_count = payload.get("excused_count") or 0
		if roster and cint(total_strength) > len(roster):
			frappe.msgprint(
				_("Total Strength is higher than the registered strength ({0}).").format(len(roster)),
				indicator="orange",
				alert=True,
			)
	else:
		total_strength = len(roster)
		absent_count = 0
		excused_count = 0

	duplicates = (
		_already_recorded(
			template.name, date, [alsiriya.name for alsiriya in alsiriyas], payload["category"]
		)
		if attendance_mode == "Count Only"
		else _already_recorded(
			template.name,
			date,
			[alsiriya.name for alsiriya in alsiriyas],
			payload["category"],
			[s.name for s in roster],
		)
	)
	if duplicates:
		frappe.throw(
			_("This evaluation has already been recorded today for: {0}").format(", ".join(duplicates))
		)

	session = frappe.get_doc({
		"doctype": "Evaluation Session",
		"instructor": instructor.name,
		"evaluation_template": template.name,
		"date": date,
		"category": payload["category"],
		"battalion": payload.get("battalion"),
		"alsiriyas": [{"alsiriya": alsiriya.name} for alsiriya in alsiriyas],
		"total_strength": total_strength,
		"absent_count": absent_count,
		"excused_count": excused_count,
		"group_scores": payload.get("group_scores") or [],
	})
	for attendee_data in attendees:
		item_scores = attendee_data.get("item_scores") or []
		if not isinstance(item_scores, list) or any(
			not isinstance(score, dict) for score in item_scores
		):
			frappe.throw(_("Invalid item score data."))
		session.append(
			"attendees",
			{
				**{key: value for key, value in attendee_data.items() if key != "item_scores"},
				"item_scores": json.dumps(item_scores, ensure_ascii=False),
			},
		)
	session.flags.ratings_tool_submission = True
	session.flags.ignore_permissions = True
	session.insert(ignore_permissions=True)
	session.submit()
	results = frappe.get_all(
		"Soldier Evaluation Log",
		filters={"session": session.name},
		fields=["name", "soldier"],
		order_by="soldier",
	)
	group_result = frappe.db.get_value("Group Evaluation Log", {"session": session.name}, "name")
	if not results and not group_result:
		frappe.throw(_("The evaluation was saved without creating a result record."))
	return {
		"name": session.name,
		"final_percentage": session.final_percentage,
		"results": results,
		"group_result": group_result,
	}


def _workspace_stat(key):
	if not _is_manager():
		frappe.throw(_("Not permitted"), frappe.PermissionError)
	return _home_stats()[key]


# Number Card methods for the Ratings workspace; each card calls its own method.
@frappe.whitelist()
def soldiers_card(filters=None):
	return _workspace_stat("soldiers")


@frappe.whitelist()
def instructors_card(filters=None):
	return _workspace_stat("instructors")


@frappe.whitelist()
def evaluations_card(filters=None):
	return _workspace_stat("evaluations")


@frappe.whitelist()
def daily_average_card(filters=None):
	return {"value": _workspace_stat("daily_average"), "fieldtype": "Float"}
