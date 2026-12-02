import frappe
from frappe import _
from frappe.model.document import Document


class Battalion(Document):
	def validate(self):
		if (self.has_value_changed("battalion_name") or self.has_value_changed("camp")) and frappe.db.exists(
			"Battalion",
			{"battalion_name": self.battalion_name, "camp": self.camp, "name": ["!=", self.name]},
		):
			frappe.throw(_("{0} already exists.").format(self.battalion_name))

	def on_update(self):
		before = self.get_doc_before_save()
		if before and before.camp != self.camp:
			for doctype in ("Alsiriya", "Soldier"):
				frappe.db.set_value(doctype, {"battalion": self.name}, "camp", self.camp)
