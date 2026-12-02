import frappe
from frappe import _
from frappe.model.document import Document


class EvaluationCategory(Document):
	def validate(self):
		roles = get_instructor_roles()
		if self.subject_doctype not in roles:
			frappe.throw(_("No installed app evaluates this kind of person."))
		# The form defaults to the Ratings role, whichever subject is chosen.
		if self.is_new() or self.has_value_changed("subject_doctype"):
			self.instructor_role = roles[self.subject_doctype]
		if self.instructor_role and self.instructor_role != roles[self.subject_doctype]:
			frappe.throw(_("The Instructor Role of this category must be {0}.").format(_(roles[self.subject_doctype])))
		self.validate_subject_change()

	def validate_subject_change(self):
		before = self.get_doc_before_save()
		if not before or before.subject_doctype == self.subject_doctype or self.flags.ratings_adopted:
			return
		if (
			frappe.db.exists("Instructor Category", {"category": self.name})
			or frappe.db.exists("Evaluation Template Category", {"category": self.name})
			or frappe.db.exists(before.subject_doctype, {"category": self.name})
		):
			frappe.throw(_("This category is in use, so the kind of person it evaluates cannot change."))


def get_instructor_roles():
	"""{kind of person: the role its instructors get}"""
	return {
		subject: roles[-1] if isinstance(roles, list) else roles
		for subject, roles in frappe.get_hooks("ratings_instructor_roles").items()
	}
