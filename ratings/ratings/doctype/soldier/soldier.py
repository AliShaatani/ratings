import frappe
from frappe import _
from frappe.model.document import Document


class Soldier(Document):
	def validate(self):
		alsiriya = frappe.db.get_value(
			"Alsiriya", self.alsiriya, ["camp", "battalion"], as_dict=True
		)
		if not alsiriya:
			frappe.throw(_("Select a valid Alsiriya."))
		self.camp = alsiriya.camp
		self.battalion = alsiriya.battalion
