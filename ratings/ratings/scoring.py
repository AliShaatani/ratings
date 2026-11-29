"""Score rules shared by every evaluation, whoever is being evaluated."""

import json
from math import isfinite

import frappe
from frappe import _
from frappe.utils import flt


def get_template_items(template_name):
	return frappe.get_all(
		"Evaluation Item",
		filters={"parent": template_name, "parenttype": "Evaluation Template"},
		fields=["name", "item_name", "maximum_score"],
		order_by="idx",
	)


def get_template_categories(template_name):
	return frappe.get_all(
		"Evaluation Template Category",
		filters={"parent": template_name, "parenttype": "Evaluation Template"},
		pluck="category",
	)


def parse_item_scores(value):
	rows = value or []
	if isinstance(rows, str):
		try:
			rows = json.loads(rows)
		except json.JSONDecodeError:
			frappe.throw(_("Attendee item scores contain invalid JSON."))
	if not isinstance(rows, list) or any(
		not isinstance(row, (dict, frappe._dict)) and not hasattr(row, "evaluation_item") for row in rows
	):
		frappe.throw(_("Attendee item scores must be a list of score records."))
	return [frappe._dict(row) if isinstance(row, dict) else row for row in rows]


def dump_item_scores(rows):
	return json.dumps(
		[
			{
				"evaluation_item": row.evaluation_item,
				"score": row.score,
				"item_name": row.item_name,
				"maximum_score": row.maximum_score,
			}
			for row in rows
		],
		ensure_ascii=False,
	)


def percentage(rows, calculation_method, maximum_score):
	if not rows:
		return 0
	total = sum(flt(row.score) for row in rows)
	if calculation_method == "Average":
		return total / len(rows)
	return total / flt(maximum_score) * 100 if flt(maximum_score) else 0


def validate_scores(rows, template_items, calculation_method, maximum_score, existing_submitted=False):
	"""Check `rows` against the template, fill their item snapshot, return (total, percentage)."""
	scores = [row.evaluation_item for row in rows if row.evaluation_item]
	if len(scores) != len(set(scores)):
		frappe.throw(_("An evaluation item can only be scored once."))
	if not existing_submitted and set(scores) != set(template_items):
		frappe.throw(_("Enter exactly one score for every item in the selected template."))

	total = 0
	for row in rows:
		item = template_items.get(row.evaluation_item)
		if existing_submitted and row.item_name and row.maximum_score is not None:
			item_name = row.item_name
			maximum = flt(row.maximum_score)
		elif item:
			item_name = item.item_name
			maximum = flt(item.maximum_score) if calculation_method == "Sum" else 100
			row.item_name = item_name
			row.maximum_score = maximum
		else:
			frappe.throw(_("An evaluation item is missing its historical snapshot."))
		if row.score is None or row.score == "":
			frappe.throw(_("Enter a score for {0}.").format(item_name))
		try:
			score = float(row.score)
		except (TypeError, ValueError):
			frappe.throw(_("Score for {0} must be a number.").format(item_name))
		if not isfinite(score) or score < 0 or score > maximum:
			frappe.throw(_("Score for {0} must be between 0 and {1}.").format(item_name, maximum))
		row.score = score
		total += score
	return total, percentage(rows, calculation_method, maximum_score)


def validate_counts(doc, excused_field=None):
	"""Check the manually entered head counts of a Count Only session and derive Present Count."""
	fieldnames = ["total_strength", "absent_count"] + ([excused_field] if excused_field else [])
	for fieldname in fieldnames:
		label = _(doc.meta.get_label(fieldname))
		value = doc.get(fieldname)
		if value is None or value == "":
			if fieldname == "total_strength":
				frappe.throw(_("Enter Total Strength for a Count Only evaluation."))
			value = 0
		try:
			number = float(value)
		except (TypeError, ValueError):
			frappe.throw(_("{0} must be a whole number.").format(label))
		if not isfinite(number) or not number.is_integer():
			frappe.throw(_("{0} must be a whole number.").format(label))
		if number < 0:
			frappe.throw(_("{0} cannot be negative.").format(label))
		doc.set(fieldname, int(number))
	missing = sum(doc.get(fieldname) for fieldname in fieldnames[1:])
	if missing > doc.total_strength:
		frappe.throw(_("Absent Count must be between zero and Total Strength."))
	doc.present_count = doc.total_strength - missing
