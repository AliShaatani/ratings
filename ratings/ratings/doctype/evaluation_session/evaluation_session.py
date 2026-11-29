import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt

from ratings.ratings import scoring
from ratings.ratings.roster import SELECTABLE_STATUSES, get_categories, get_roster, is_excused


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
			if self.category not in get_categories():
				frappe.throw(_("This category is not evaluated with Ratings."), frappe.PermissionError)
			instructor_categories = set(
				frappe.get_all(
					"Instructor Category",
					filters={"parent": self.instructor, "parenttype": "Instructor"},
					pluck="category",
				)
			)
			template_categories = set(scoring.get_template_categories(template.name))
			if self.category not in template_categories or (
				not self._is_manager() and self.category not in instructor_categories
			):
				frappe.throw(_("The instructor and template must both be eligible for the selected category."))
		elif self.evaluation_type not in ("Individual", "Group") or self.calculation_method not in ("Sum", "Average"):
			frappe.throw(_("The session is missing its evaluation configuration snapshot."))
		items = scoring.get_template_items(template.name)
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
			scoring.validate_counts(self, excused_field="excused_count")
			return

		# Forced statuses must be in place before anyone is counted.
		self._apply_forced_statuses()
		self.total_strength = len(self.attendees)
		self.absent_count = sum(attendee.status == "Absent" for attendee in self.attendees)
		self.excused_count = sum(is_excused(attendee.status) for attendee in self.attendees)
		self.present_count = self.total_strength - self.absent_count - self.excused_count

	def _apply_forced_statuses(self):
		"""Take excused statuses from the server: the roster, or the original logs on an amendment."""
		if self.flags.ratings_existing_submitted:
			forced = {
				row.soldier: row.status
				for row in frappe.get_all(
					"Soldier Evaluation Log",
					filters={"session": self.name},
					fields=["soldier", "status"],
				)
				if is_excused(row.status)
			}
		else:
			self._roster = {
				soldier.name: soldier for soldier in get_roster(self._alsiriyas, self.category, self.date)
			}
			forced = {
				name: soldier.forced_status
				for name, soldier in self._roster.items()
				if soldier.forced_status
			}
		for attendee in self.attendees:
			if attendee.soldier in forced:
				attendee.status = forced[attendee.soldier]
			elif attendee.status not in SELECTABLE_STATUSES:
				frappe.throw(_("Attendance status must be Present or Absent."))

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
			roster = self._roster
			if set(attendee_names) != set(roster):
				frappe.throw(_("The attendee list must contain every registered soldier in the selected Alsiriya and category."))

		for attendee in self.attendees:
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
			if attendee.status != "Present":
				attendee.item_scores = "[]"
				attendee.total_score = 0
				attendee.percentage = 0
			elif self.evaluation_type == "Individual":
				scores = self._get_attendee_scores(attendee)
				attendee.total_score, attendee.percentage = self._validate_scores(scores)
				attendee.item_scores = scoring.dump_item_scores(scores)
			elif self._get_attendee_scores(attendee):
				frappe.throw(_("Group Roster scores must be entered once in Group Scores, not per soldier."))
			else:
				attendee.item_scores = "[]"
		if self.evaluation_type == "Individual" and not self.attendees:
			frappe.throw(_("An Individual evaluation must include at least one soldier."))

	def _get_attendee_scores(self, attendee):
		return scoring.parse_item_scores(attendee.get("item_scores"))

	def _validate_group_scores(self):
		if self.evaluation_type != "Group":
			return
		self._validate_scores(self.group_scores)

	def _validate_scores(self, rows):
		return scoring.validate_scores(
			rows,
			self._template_items,
			self.calculation_method,
			self.maximum_score,
			existing_submitted=self.flags.ratings_existing_submitted,
		)

	def _percentage(self, rows):
		return scoring.percentage(rows, self.calculation_method, self.maximum_score)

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
			"excused_count": self.excused_count,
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
