from math import isfinite

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt


class EvaluationTemplate(Document):
	def validate(self):
		if not self.items:
			frappe.throw(_("Add at least one evaluation item."))
		if not self.categories:
			frappe.throw(_("Select at least one eligible category."))

		item_names = [(item.item_name or "").strip().casefold() for item in self.items]
		if len(item_names) != len(set(item_names)):
			frappe.throw(_("Evaluation item names must be unique within a template."))

		if self.calculation_method == "Sum":
			maximums = [flt(item.maximum_score) for item in self.items]
			if any(not isfinite(maximum) or maximum <= 0 for maximum in maximums):
				frappe.throw(_("Every item Maximum Score must be a positive number."))
			if flt(sum(maximums), 2) != flt(self.maximum_score, 2):
				frappe.throw(_("The sum of item maximum scores must equal Maximum Score."))
			if flt(self.maximum_score) <= 0:
				frappe.throw(_("Maximum Score must be greater than zero."))
		else:
			self.maximum_score = 100
			for item in self.items:
				item.maximum_score = 100

		scheduled_days = [row.day for row in self.schedule_days if row.day]
		if len(scheduled_days) != len(set(scheduled_days)):
			frappe.throw(_("A schedule day can only be selected once."))
		categories = [row.category for row in self.categories if row.category]
		if len(categories) != len(set(categories)):
			frappe.throw(_("A category can only be selected once."))
		subjects = set(
			frappe.get_all(
				"Evaluation Category",
				filters={"name": ["in", categories]},
				pluck="subject_doctype",
			)
		)
		if len(subjects) > 1:
			frappe.throw(_("All categories of a template must evaluate the same kind of person."))
