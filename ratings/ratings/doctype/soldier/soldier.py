import frappe
from frappe import _
from frappe.model.document import Document

from ratings.ratings.roster import get_categories


class Soldier(Document):
	def validate(self):
		alsiriya = frappe.db.get_value(
			"Alsiriya", self.alsiriya, ["camp", "battalion"], as_dict=True
		)
		if not alsiriya:
			frappe.throw(_("Select a valid Alsiriya."))
		self.camp = alsiriya.camp
		self.battalion = alsiriya.battalion
		if self.category not in get_categories():
			frappe.throw(_("Select a category that evaluates soldiers."))
