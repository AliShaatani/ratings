import json
from math import isfinite

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt


class EvaluationSession(Document):
	def validate(self):
		self.flags.ratings_existing_submitted = bool(
			not self.is_new()
			and frappe.db.get_value("Evaluation Session", self.name, "docstatus") == 1
		)
		if self.is_new() and not self.flags.get("ratings_tool_submission"):
			frappe.throw(_("Create evaluations with the Evaluation Tool."), frappe.PermissionError)
		self._validate_instructor_owner()
		self._load_template()
		self._validate_alsiriyas()
		self._validate_strength_and_attendance()
		if self.evaluation_type == "Individual" or self.attendance_mode == "Roster":
			self._validate_attendees()
		if self.evaluation_type == "Group":
			self._validate_group_scores()
			self.final_percentage = self._percentage(self.group_scores)
		else:
			percentages = [
				flt(attendee.percentage)
				for attendee in self.attendees
				if attendee.status == "Present"
			]
			self.final_percentage = sum(percentages) / len(percentages) if percentages else 0

	def _is_manager(self):
		return frappe.session.user == "Administrator" or bool(
			{"Ratings Manager", "System Manager"} & set(frappe.get_roles())
		)

	def _validate_instructor_owner(self):
		if self._is_manager():
			return
		linked_instructor = frappe.db.get_value(
			"Instructor", {"user": frappe.session.user}, "name"
		)
		if not linked_instructor or linked_instructor != self.instructor:
			frappe.throw(_("You can only create evaluations as your linked Instructor."), frappe.PermissionError)

	def _load_template(self):
		if not self.evaluation_template:
			frappe.throw(_("Select an Evaluation Template."))
		template = frappe.get_doc("Evaluation Template", self.evaluation_template)
		if not template.is_active and not self.flags.ratings_existing_submitted:
			frappe.throw(_("The selected Evaluation Template is inactive."))
		if not self.flags.ratings_existing_submitted:
			self.evaluation_type = template.evaluation_type
			self.calculation_method = template.calculation_method
			self.attendance_mode = template.attendance_mode if template.evaluation_type == "Group" else "Roster"
			self.maximum_score = template.maximum_score if template.calculation_method == "Sum" else 100
			instructor_categories = set(
				frappe.get_all(
					"Instructor Category",
					filters={"parent": self.instructor, "parenttype": "Instructor"},
					pluck="category",
				)
			)
			template_categories = set(
				frappe.get_all(
					"Evaluation Template Category",
					filters={"parent": template.name, "parenttype": "Evaluation Template"},
					pluck="category",
				)
			)
			if self.category not in template_categories or (
				not self._is_manager() and self.category not in instructor_categories
			):
				frappe.throw(_("The instructor and template must both be eligible for the selected category."))
		elif self.evaluation_type not in ("Individual", "Group") or self.calculation_method not in ("Sum", "Average"):
			frappe.throw(_("The session is missing its evaluation configuration snapshot."))
		items = frappe.get_all(
			"Evaluation Item",
			filters={"parent": template.name, "parenttype": "Evaluation Template"},
			fields=["name", "item_name", "maximum_score"],
			order_by="idx",
		)
		self._template_items = {item.name: item for item in items}
		if not self._template_items and not self.flags.ratings_existing_submitted:
			frappe.throw(_("The selected template has no evaluation items."))
		if not self.flags.ratings_existing_submitted or not self.item_count:
			self.item_count = len(self._template_items)

	def _validate_alsiriyas(self):
		alsiriya_names = [row.alsiriya for row in self.alsiriyas if row.alsiriya]
		if not alsiriya_names:
			frappe.throw(_("Select at least one Alsiriya."))
		if len(alsiriya_names) != len(set(alsiriya_names)):
			frappe.throw(_("A Alsiriya cannot be selected more than once."))
		if self.evaluation_type == "Individual" and len(alsiriya_names) != 1:
			frappe.throw(_("Individual evaluations must have exactly one Alsiriya."))

		alsiriyas = frappe.get_all(
			"Alsiriya",
			filters={"name": ["in", alsiriya_names]},
			fields=["name", "camp", "battalion"],
		)
		if len(alsiriyas) != len(alsiriya_names):
			frappe.throw(_("One or more selected Alsiriya do not exist."))
		camp = frappe.db.get_value("Instructor", self.instructor, "camp") if self.instructor else None
		manager = self._is_manager()
		if not self.flags.ratings_existing_submitted:
			self.camp = alsiriyas[0].camp if manager else camp
		if not self.flags.ratings_existing_submitted and not manager and any(alsiriya.camp != camp for alsiriya in alsiriyas):
			frappe.throw(_("You can only evaluate Alsiriya in your camp."))
		if (
			not self.flags.ratings_existing_submitted
			and self.battalion
			and any(alsiriya.battalion != self.battalion for alsiriya in alsiriyas)
		):
			frappe.throw(_("Every selected Alsiriya must belong to the selected Battalion."))
		self._alsiriyas = {alsiriya.name: alsiriya for alsiriya in alsiriyas}
		for row in self.alsiriyas:
			alsiriya = self._alsiriyas[row.alsiriya]
			if not self.flags.ratings_existing_submitted:
				row.battalion = alsiriya.battalion
				row.camp = alsiriya.camp
			elif row.battalion and row.camp:
				alsiriya.battalion = row.battalion
				alsiriya.camp = row.camp
		self._validate_no_duplicates(alsiriya_names)

	def _validate_no_duplicates(self, alsiriya_names):
		if self.attendance_mode == "Count Only":
			for session_name in frappe.get_all(
				"Evaluation Session",
				filters={
					"evaluation_template": self.evaluation_template,
					"date": self.date,
					"attendance_mode": "Count Only",
					"docstatus": 1,
					"name": ["!=", self.name or ""],
				},
				pluck="name",
			):
				if frappe.db.exists(
					"Session Alsiriya",
					{
						"parent": session_name,
						"parenttype": "Evaluation Session",
						"alsiriya": ["in", alsiriya_names],
					},
				):
					frappe.throw(_("A Count Only evaluation already exists for one of these Alsiriya on this date."))
			return

		soldier_names = [attendee.soldier for attendee in self.attendees if attendee.soldier]
		if not soldier_names:
			return
		duplicates = frappe.get_all(
			"Soldier Evaluation Log",
			filters={
				"evaluation_template": self.evaluation_template,
				"date": self.date,
				"soldier": ["in", soldier_names],
				"session": ["!=", self.name or ""],
			},
			fields=["soldier"],
			limit=1,
		)
		if duplicates:
			frappe.throw(_("A soldier has already been evaluated with this template on this date."))

	def _validate_strength_and_attendance(self):
		if self.attendance_mode == "Count Only":
			for fieldname in ("total_strength", "absent_count"):
				value = self.get(fieldname)
				if value is None or value == "":
					if fieldname == "total_strength":
						frappe.throw(_("Enter Total Strength for a Count Only evaluation."))
					value = 0
				try:
					number = float(value)
				except (TypeError, ValueError):
					label = _("Total Strength") if fieldname == "total_strength" else _("Absent Count")
					frappe.throw(_("{0} must be a whole number.").format(label))
				if not isfinite(number) or not number.is_integer():
					label = _("Total Strength") if fieldname == "total_strength" else _("Absent Count")
					frappe.throw(_("{0} must be a whole number.").format(label))
				self.set(fieldname, int(number))
			if self.total_strength < 0:
				frappe.throw(_("Total Strength cannot be negative."))
			if self.absent_count < 0 or self.absent_count > self.total_strength:
				frappe.throw(_("Absent Count must be between zero and Total Strength."))
			self.present_count = self.total_strength - self.absent_count
			return

		self.total_strength = (
			len(self.attendees)
			if self.flags.ratings_existing_submitted
			else len(self._get_roster())
		)
		if self.evaluation_type == "Individual" or self.attendance_mode == "Roster":
			absent = sum(attendee.status == "Absent" for attendee in self.attendees)
			self.absent_count = absent
			self.present_count = self.total_strength - absent

	def _get_roster(self):
		return frappe.get_all(
			"Soldier",
			filters={
				"alsiriya": ["in", list(self._alsiriyas)],
				"category": self.category,
			},
			fields=["name", "soldier_name", "alsiriya", "battalion", "camp", "category"],
			order_by="soldier_name",
		)

	def _validate_attendees(self):
		attendee_names = [row.soldier for row in self.attendees if row.soldier]
		if len(attendee_names) != len(set(attendee_names)):
			frappe.throw(_("A soldier can only appear once in the attendee list."))
		if self.flags.ratings_existing_submitted:
			if any(not row.alsiriya or not row.camp or not row.category for row in self.attendees):
				frappe.throw(_("An attendee is missing its historical organizational snapshot."))
			original_soldiers = set(
				frappe.get_all(
					"Soldier Evaluation Log",
					filters={"session": self.name},
					pluck="soldier",
				)
			)
			if set(attendee_names) != original_soldiers:
				frappe.throw(_("Amendments cannot add or remove soldiers from the original roster."))
		else:
			roster = {soldier.name: soldier for soldier in self._get_roster()}
			if set(attendee_names) != set(roster):
				frappe.throw(_("The attendee list must contain every registered soldier in the selected Alsiriya and category."))

		for attendee in self.attendees:
			if attendee.status not in ("Present", "Absent"):
				frappe.throw(_("Attendance status must be Present or Absent."))
			soldier = None
			if not self.flags.ratings_existing_submitted:
				soldier = roster.get(attendee.soldier)
				if not soldier:
					frappe.throw(_("Soldier {0} is not in the selected Alsiriya roster.").format(attendee.soldier))
				attendee.soldier_name = soldier.soldier_name
				attendee.alsiriya = soldier.alsiriya
				attendee.battalion = soldier.battalion
				attendee.camp = soldier.camp
				attendee.category = soldier.category
			if attendee.status == "Absent":
				attendee.item_scores = "[]"
				attendee.total_score = 0
				attendee.percentage = 0
			elif self.evaluation_type == "Individual":
				scores = self._get_attendee_scores(attendee)
				attendee.total_score, attendee.percentage = self._validate_scores(scores)
				attendee.item_scores = json.dumps(
					[
						{
							"evaluation_item": row.evaluation_item,
							"score": row.score,
							"item_name": row.item_name,
							"maximum_score": row.maximum_score,
						}
						for row in scores
					],
					ensure_ascii=False,
				)
			elif self._get_attendee_scores(attendee):
				frappe.throw(_("Group Roster scores must be entered once in Group Scores, not per soldier."))
			else:
				attendee.item_scores = "[]"
		if self.evaluation_type == "Individual" and not self.attendees:
			frappe.throw(_("An Individual evaluation must include at least one soldier."))

	def _get_attendee_scores(self, attendee):
		rows = attendee.get("item_scores") or []
		if isinstance(rows, str):
			try:
				rows = json.loads(rows)
			except json.JSONDecodeError:
				frappe.throw(_("Attendee item scores contain invalid JSON."))
		if not isinstance(rows, list) or any(
			not isinstance(row, (dict, frappe._dict)) and not hasattr(row, "evaluation_item")
			for row in rows
		):
			frappe.throw(_("Attendee item scores must be a list of score records."))
		return [frappe._dict(row) if isinstance(row, dict) else row for row in rows]

	def _validate_group_scores(self):
		if self.evaluation_type != "Group":
			return
		self._validate_scores(self.group_scores)

	def _validate_scores(self, rows):
		scores = [row.evaluation_item for row in rows if row.evaluation_item]
		if len(scores) != len(set(scores)):
			frappe.throw(_("An evaluation item can only be scored once."))
		if not self.flags.ratings_existing_submitted and set(scores) != set(self._template_items):
			frappe.throw(_("Enter exactly one score for every item in the selected template."))

		total = 0
		for row in rows:
			item = self._template_items.get(row.evaluation_item)
			if (
				self.flags.ratings_existing_submitted
				and row.item_name
				and row.maximum_score is not None
			):
				item_name = row.item_name
				maximum = flt(row.maximum_score)
			elif item:
				item_name = item.item_name
				maximum = flt(item.maximum_score) if self.calculation_method == "Sum" else 100
				row.item_name = item_name
				row.maximum_score = maximum
			else:
				frappe.throw(_("An evaluation item is missing its historical snapshot."))
			if row.score is None or row.score == "":
				frappe.throw(_("Enter a score for {0}.").format(item_name))
			try:
				score = float(row.score)
			except (TypeError, ValueError):
				frappe.throw(_("Score for {0} must be a number.").format(item_name))
			if not isfinite(score) or score < 0 or score > maximum:
				frappe.throw(
					_("Score for {0} must be between 0 and {1}.").format(item_name, maximum)
				)
			row.score = score
			total += score
		return total, self._percentage(rows)

	def _percentage(self, rows):
		if not rows:
			return 0
		total = sum(flt(row.score) for row in rows)
		if self.calculation_method == "Average":
			return total / len(rows)
		return total / flt(self.maximum_score) * 100 if flt(self.maximum_score) else 0

	def on_submit(self):
		self._regenerate_logs()

	def on_update_after_submit(self):
		self._regenerate_logs()

	def on_cancel(self):
		self._delete_logs()

	def _delete_logs(self):
		for log in frappe.get_all("Soldier Evaluation Log", filters={"session": self.name}, pluck="name"):
			frappe.delete_doc(
				"Soldier Evaluation Log",
				log,
				force=True,
				ignore_permissions=True,
				flags={"ratings_generated": True},
			)
		for log in frappe.get_all("Group Evaluation Log", filters={"session": self.name}, pluck="name"):
			frappe.delete_doc(
				"Group Evaluation Log",
				log,
				force=True,
				ignore_permissions=True,
				flags={"ratings_generated": True},
			)

	def _regenerate_logs(self):
		self._delete_logs()
		group_scores = {row.evaluation_item: row for row in self.group_scores}

		if self.evaluation_type == "Group":
			self._create_group_log()
		if self.attendance_mode == "Count Only":
			return

		for attendee in self.attendees:
			if self.evaluation_type == "Group":
				scores = group_scores if attendee.status == "Present" else {}
				percentage = self.final_percentage if attendee.status == "Present" else 0
				total_score = sum(flt(row.score) for row in scores.values())
			else:
				scores = {
					row.evaluation_item: row for row in self._get_attendee_scores(attendee)
				}
				percentage = flt(attendee.percentage) if attendee.status == "Present" else 0
				total_score = flt(attendee.total_score) if attendee.status == "Present" else 0

			log = frappe.get_doc({
				"doctype": "Soldier Evaluation Log",
				"soldier": attendee.soldier,
				"instructor": self.instructor,
				"session": self.name,
				"evaluation_template": self.evaluation_template,
				"date": self.date,
				"status": attendee.status,
				"total_score": total_score,
				"maximum_score": self.item_count * 100 if self.calculation_method == "Average" else self.maximum_score,
				"percentage": percentage,
				"category": attendee.category,
				"alsiriya": attendee.alsiriya,
				"battalion": attendee.battalion,
				"camp": attendee.camp,
				"items": [
					{
						"item_name": score.item_name,
						"maximum_score": flt(score.maximum_score),
						"score": flt(score.score),
					}
					for score in scores.values()
				],
			})
			log.flags.ratings_generated = True
			log.insert(ignore_permissions=True)

	def _create_group_log(self):
		alsiriyas = list(self._alsiriyas.values())
		battalion = alsiriyas[0].battalion if len({c.battalion for c in alsiriyas}) == 1 else None
		log = frappe.get_doc({
			"doctype": "Group Evaluation Log",
			"instructor": self.instructor,
			"session": self.name,
			"evaluation_template": self.evaluation_template,
			"date": self.date,
			"category": self.category,
			"battalion": battalion,
			"total_strength": self.total_strength,
			"present_count": self.present_count,
			"absent_count": self.absent_count,
			"percentage": self.final_percentage,
			"alsiriyas": [{"alsiriya": alsiriya.name} for alsiriya in alsiriyas],
			"items": [
				{
					"item_name": row.item_name,
					"maximum_score": flt(row.maximum_score),
					"score": flt(row.score),
				}
				for row in self.group_scores
			],
		})
		log.flags.ratings_generated = True
		log.insert(ignore_permissions=True)
