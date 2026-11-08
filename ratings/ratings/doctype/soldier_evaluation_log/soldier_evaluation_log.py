import frappe
from frappe import _
from frappe.model.document import Document


class SoldierEvaluationLog(Document):
	def validate(self):
		if not self.flags.get("ratings_generated"):
			frappe.throw(_("Soldier Evaluation Logs are generated from submitted sessions."), frappe.PermissionError)

	def on_trash(self):
		if not self.flags.get("ratings_generated"):
			frappe.throw(_("Soldier Evaluation Logs are maintained by submitted sessions."), frappe.PermissionError)
