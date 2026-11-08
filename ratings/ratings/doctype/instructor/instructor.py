import frappe
from frappe import _
from frappe.model.document import Document


class Instructor(Document):
	def validate(self):
		categories = [row.category for row in self.categories if row.category]
		if not categories:
			frappe.throw(_("Select at least one evaluation category."))
		if len(categories) != len(set(categories)):
			frappe.throw(_("An instructor category can only be selected once."))
		user = frappe.db.get_value("User", self.user, ["enabled", "user_type"], as_dict=True)
		if not user or not user.enabled or user.user_type != "System User":
			frappe.throw(_("Link the instructor to an enabled System User."))

	def on_update(self):
		user = frappe.get_doc("User", self.user)
		if "Ratings Instructor" not in {row.role for row in user.roles}:
			user.append_roles("Ratings Instructor")
			user.save(ignore_permissions=True)
