import frappe


def add_instructor_scope(conditions, values, session_alias, log_alias=None):
	user = frappe.session.user
	if user == "Administrator" or {
		"Ratings Manager",
		"System Manager",
	} & set(frappe.get_roles(user)):
		return
	instructor = frappe.db.get_value(
		"Instructor",
		{"user": user},
		["name", "camp"],
		as_dict=True,
	)
	if not instructor:
		conditions.append("1 = 0")
		return
	conditions.extend(
		[
			f"{session_alias}.category in (select category from `tabInstructor Category` "
			"where parent = %s and parenttype = 'Instructor')",
			f"({session_alias}.instructor = %s or exists (select 1 from `tabSession Alsiriya` sc where "
			f"sc.parent = {session_alias}.name and sc.parenttype = 'Evaluation Session' "
			"and sc.camp = %s))",
		]
	)
	values.extend([instructor.name, instructor.name, instructor.camp])
	if log_alias:
		conditions.append(f"({log_alias}.camp = %s or {log_alias}.instructor = %s)")
		values.extend([instructor.camp, instructor.name])


def build_scope(filters, alias, session_alias, values):
	conditions = []
	for key, field in (("from_date", "date"), ("to_date", "date"), ("alsiriya", "alsiriya"), ("battalion", "battalion")):
		value = filters.get(key)
		if not value:
			continue
		operator = ">=" if key == "from_date" else "<=" if key == "to_date" else "="
		conditions.append(f"{alias}.{field} {operator} %s")
		values.append(value)

	add_instructor_scope(conditions, values, session_alias, alias)
	return " AND ".join(conditions) if conditions else "1 = 1"
