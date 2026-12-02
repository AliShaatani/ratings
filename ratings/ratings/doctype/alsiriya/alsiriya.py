import frappe
from frappe import _
from frappe.model.document import Document


class Alsiriya(Document):
	def validate(self):
		battalion_camp = frappe.db.get_value("Battalion", self.battalion, "camp")
		if not battalion_camp:
			frappe.throw(_("Select a valid Battalion."))
		self.camp = battalion_camp
		if (self.has_value_changed("alsiriya_name") or self.has_value_changed("battalion")) and frappe.db.exists(
			"Alsiriya",
			{"alsiriya_name": self.alsiriya_name, "battalion": self.battalion, "name": ["!=", self.name]},
		):
			frappe.throw(_("{0} already exists.").format(self.alsiriya_name))
		if (
			self.alsiriya_leader
			and self.has_value_changed("alsiriya_leader")
			and frappe.db.get_value("Soldier", self.alsiriya_leader, "camp") != self.camp
		):
			frappe.throw(_("The Alsiriya Leader must be in the same camp."))

	def on_update(self):
		before = self.get_doc_before_save()
		if before and (before.battalion, before.camp) != (self.battalion, self.camp):
			frappe.db.set_value(
				"Soldier", {"alsiriya": self.name}, {"battalion": self.battalion, "camp": self.camp}
			)
