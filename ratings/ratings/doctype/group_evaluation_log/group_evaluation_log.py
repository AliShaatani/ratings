import frappe
from frappe import _
from frappe.model.document import Document


class GroupEvaluationLog(Document):
	def validate(self):
		if not self.flags.get("ratings_generated"):
			frappe.throw(_("Group Evaluation Logs are generated from submitted sessions."), frappe.PermissionError)

	def on_trash(self):
		if not self.flags.get("ratings_generated"):
			frappe.throw(_("Group Evaluation Logs are maintained by submitted sessions."), frappe.PermissionError)
