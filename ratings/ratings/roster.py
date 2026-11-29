"""Who a Ratings evaluation covers, and which categories describe soldiers."""

import frappe

# The DocType evaluated by this app. Categories pointing elsewhere belong to another app.
SUBJECT_DOCTYPE = "Soldier"

# Statuses an instructor may choose. Any other status comes from a `ratings_roster_status`
# hook: the soldier is excused, so neither scored nor counted as absent.
SELECTABLE_STATUSES = ("Present", "Absent")


def is_excused(status):
	return status not in SELECTABLE_STATUSES


def get_categories(subject_doctype=SUBJECT_DOCTYPE):
	return frappe.get_all(
		"Evaluation Category",
		filters={"subject_doctype": subject_doctype},
		pluck="name",
		order_by="name",
	)


def get_roster(alsiriya_names, category, date):
	"""Soldiers of `category` in `alsiriya_names`, each with `forced_status` when excused on `date`."""
	soldiers = frappe.get_all(
		"Soldier",
		filters={"alsiriya": ["in", list(alsiriya_names)], "category": category},
		fields=["name", "soldier_name", "alsiriya", "battalion", "camp", "category"],
		order_by="soldier_name",
	)
	statuses = get_forced_statuses([soldier.name for soldier in soldiers], date)
	for soldier in soldiers:
		soldier.forced_status = statuses.get(soldier.name)
	return soldiers


def get_forced_statuses(soldier_names, date):
	statuses = {}
	if not soldier_names:
		return statuses
	for method in frappe.get_hooks("ratings_roster_status"):
		statuses.update(frappe.get_attr(method)(soldier_names, date) or {})
	return statuses
