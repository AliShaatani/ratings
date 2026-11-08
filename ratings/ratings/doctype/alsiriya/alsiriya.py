import frappe
from frappe import _
from frappe.model.document import Document


class Alsiriya(Document):
	def validate(self):
		battalion_camp = frappe.db.get_value("Battalion", self.battalion, "camp")
		if not battalion_camp:
			frappe.throw(_("Select a valid Battalion."))
		self.camp = battalion_camp
