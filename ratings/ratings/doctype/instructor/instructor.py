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
		self.sync_roles()

	def sync_roles(self):
		"""Give the user the role of each selected category, and no other category's role."""
		role_by_category = dict(
			frappe.get_all("Evaluation Category", fields=["name", "instructor_role"], as_list=True)
		)
		wanted = {role_by_category.get(row.category) for row in self.categories} - {None, ""}
		managed = set(role_by_category.values()) - {None, ""}

		user = frappe.get_doc("User", self.user)
		current = {row.role for row in user.roles}
		added, removed = wanted - current, (managed - wanted) & current
		if not added and not removed:
			return
		user.roles = [row for row in user.roles if row.role not in removed]
		user.append_roles(*added)
		user.save(ignore_permissions=True)
