import re

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils.password import update_password

from ratings.ratings.doctype.evaluation_category.evaluation_category import get_instructor_roles
from ratings.ratings.roster import get_categories

# Users made for instructors who have none. They sign in to the mobile app with their military number.
APP_USER_DOMAIN = "@instructor.invalid"


class Instructor(Document):
	def validate(self):
		categories = [row.category for row in self.categories if row.category]
		if not categories:
			frappe.throw(_("Select at least one evaluation category."))
		if len(categories) != len(set(categories)):
			frappe.throw(_("An instructor category can only be selected once."))
		# An instructor whose user was disabled later must remain editable.
		if self.user and self.has_value_changed("user"):
			user = frappe.db.get_value("User", self.user, ["enabled", "user_type"], as_dict=True)
			if not user or not user.enabled or user.user_type != "System User":
				frappe.throw(_("Link the instructor to an enabled System User."))
		# Set by the server only: while it is on, a new phone becomes the password.
		before = self.get_doc_before_save()
		self.must_change_password = before.must_change_password if before else 0
		# The phone may be the password, so spaces and dashes must not matter.
		self.phone = re.sub(r"[^\d+]", "", self.phone or "")
		if not self.user or is_app_user(self.user):
			# Phone accounts are for the mobile app, which evaluates soldiers only.
			if set(categories) - set(get_categories()):
				frappe.throw(_("An instructor who evaluates anyone other than soldiers must be linked to a User."))
			if len(self.phone) < 6:
				frappe.throw(_("An instructor without a user needs a Phone Number, which is the first password."))
			if self.user:
				self.update_first_password()
			else:
				self.create_app_user()

	def create_app_user(self):
		user = frappe.get_doc(
			{
				"doctype": "User",
				"email": frappe.generate_hash(length=12) + APP_USER_DOMAIN,
				"first_name": self.instructor_name,
				"language": "ar",
				"send_welcome_email": 0,
				"roles": [{"role": "Desk User"}],
			}
		).insert(ignore_permissions=True)
		# Set directly: a phone number would not pass the site's password policy.
		update_password(user.name, self.phone)
		self.user = user.name
		self.must_change_password = 1

	def update_first_password(self):
		"""A corrected phone also corrects the password, unless the instructor chose their own."""
		before = self.get_doc_before_save()
		if not before or before.phone == self.phone or not self.must_change_password:
			return
		update_password(self.user, self.phone, logout_all_sessions=True)

	def on_update(self):
		before = self.get_doc_before_save()
		if before and before.user and before.user != self.user:
			release_user(before.user)
		self.sync_roles()

	def on_trash(self):
		if self.user:
			release_user(self.user)

	def sync_roles(self):
		"""Give the user the role of each selected category, and no other category's role."""
		role_by_category = dict(
			frappe.get_all("Evaluation Category", fields=["name", "instructor_role"], as_list=True)
		)
		set_category_roles(self.user, {role_by_category.get(row.category) for row in self.categories})


def is_app_user(user):
	return bool(user) and user.endswith(APP_USER_DOMAIN)


def release_user(user):
	set_category_roles(user, set())
	if is_app_user(user):
		user = frappe.get_doc("User", user)
		user.enabled = 0
		user.save(ignore_permissions=True)


def set_category_roles(user, wanted):
	# Only these roles are ever granted or removed, whatever a category says.
	managed = set(get_instructor_roles().values())
	wanted = wanted & managed
	user = frappe.get_doc("User", user)
	current = {row.role for row in user.roles}
	added, removed = wanted - current, (managed - wanted) & current
	if not added and not removed:
		return
	user.roles = [row for row in user.roles if row.role not in removed]
	user.append_roles(*added)
	user.save(ignore_permissions=True)
