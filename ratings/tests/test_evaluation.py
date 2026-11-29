import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import today

from ratings.ratings import evaluation


def make(doctype, **values):
	return frappe.get_doc({"doctype": doctype, **values}).insert(ignore_permissions=True)


def make_user(email, roles=()):
	if not frappe.db.exists("User", email):
		frappe.get_doc(
			{
				"doctype": "User",
				"email": email,
				"first_name": email.split("@")[0],
				"send_welcome_email": 0,
				"user_type": "System User",
				"roles": [{"role": role} for role in ("Desk User", *roles)],
			}
		).insert(ignore_permissions=True)
	return email


class RatingsTestCase(IntegrationTestCase):
	"""Two soldiers and an instructor in one Alsiriya."""

	def setUp(self):
		frappe.set_user("Administrator")
		tag = frappe.generate_hash(length=6)
		self.tag = tag
		if not frappe.db.exists("Evaluation Category", "Soldier"):
			make("Evaluation Category", category="Soldier")
		self.camp = make("Camp", camp_name=f"Camp {tag}").name
		self.battalion = make("Battalion", battalion_name=f"Bat {tag}", camp=self.camp).name
		self.alsiriya = make("Alsiriya", alsiriya_name=f"Als {tag}", battalion=self.battalion).name
		self.soldiers = [
			make(
				"Soldier",
				military_number=f"{tag}-{n}",
				soldier_name=f"Soldier {n}",
				category="Soldier",
				alsiriya=self.alsiriya,
				phone=f"091{n}",
			).name
			for n in (1, 2)
		]
		self.user = make_user(f"instructor-{tag}@example.com")
		self.instructor = make(
			"Instructor",
			military_number=f"I-{tag}",
			instructor_name="Instructor",
			camp=self.camp,
			user=self.user,
			categories=[{"category": "Soldier"}],
		).name
		self.addCleanup(frappe.set_user, "Administrator")

	def make_template(self, evaluation_type="Individual", method="Sum", mode="Roster", categories=("Soldier",)):
		return make(
			"Evaluation Template",
			evaluation_name=f"T-{frappe.generate_hash(length=8)}",
			evaluation_type=evaluation_type,
			calculation_method=method,
			attendance_mode=mode,
			maximum_score=50,
			categories=[{"category": c} for c in categories],
			items=[{"item_name": "A", "maximum_score": 20}, {"item_name": "B", "maximum_score": 30}],
		)

	def scores(self, template, *values):
		return [
			{"evaluation_item": item.name, "score": value}
			for item, value in zip(template.items, values, strict=True)
		]

	def save(self, template, attendees=(), **extra):
		return evaluation.save_evaluation(
			{
				"evaluation_template": template.name,
				"category": "Soldier",
				"date": today(),
				"alsiriyas": [self.alsiriya],
				"attendees": list(attendees),
				**extra,
			}
		)

	def logs(self, session):
		return {
			row.soldier: row
			for row in frappe.get_all(
				"Soldier Evaluation Log",
				filters={"session": session},
				fields=["soldier", "status", "total_score", "maximum_score", "percentage"],
			)
		}


class TestScoringBaseline(RatingsTestCase):
	def individual(self, method):
		template = self.make_template(method=method)
		frappe.set_user(self.user)
		result = self.save(
			template,
			[
				{"soldier": self.soldiers[0], "status": "Present", "item_scores": self.scores(template, 10, 15)},
				{"soldier": self.soldiers[1], "status": "Absent", "item_scores": []},
			],
		)
		return result, self.logs(result["name"])

	def test_individual_sum(self):
		result, logs = self.individual("Sum")
		self.assertEqual(result["final_percentage"], 50)
		row = logs[self.soldiers[0]]
		self.assertEqual((row.total_score, row.maximum_score, row.percentage), (25, 50, 50))
		self.assertEqual(logs[self.soldiers[1]].status, "Absent")

	def test_individual_average(self):
		result, logs = self.individual("Average")
		self.assertEqual(result["final_percentage"], 12.5)
		row = logs[self.soldiers[0]]
		self.assertEqual((row.total_score, row.maximum_score, row.percentage), (25, 200, 12.5))

	def test_group_roster(self):
		template = self.make_template("Group")
		frappe.set_user(self.user)
		result = self.save(
			template,
			[
				{"soldier": self.soldiers[0], "status": "Present"},
				{"soldier": self.soldiers[1], "status": "Absent"},
			],
			group_scores=self.scores(template, 20, 20),
		)
		self.assertEqual(result["final_percentage"], 80)
		self.assertEqual(self.logs(result["name"])[self.soldiers[0]].percentage, 80)
		log = frappe.get_doc("Group Evaluation Log", result["group_result"])
		self.assertEqual((log.total_strength, log.present_count, log.absent_count), (2, 1, 1))

	def test_group_count_only(self):
		template = self.make_template("Group", mode="Count Only")
		frappe.set_user(self.user)
		result = self.save(
			template, total_strength=40, absent_count=5, group_scores=self.scores(template, 10, 30)
		)
		log = frappe.get_doc("Group Evaluation Log", result["group_result"])
		self.assertEqual((log.total_strength, log.present_count, log.absent_count, log.percentage), (40, 35, 5, 80))
		self.assertFalse(result["results"])

	def test_rejections(self):
		template = self.make_template()
		frappe.set_user(self.user)
		present = lambda *v: {"soldier": self.soldiers[0], "status": "Present", "item_scores": self.scores(template, *v)}
		absent = {"soldier": self.soldiers[1], "status": "Absent"}
		for attendees in ([present(21, 1), absent], [present(-1, 1), absent], [present(1, 1)]):
			with self.assertRaises(frappe.ValidationError):
				self.save(template, attendees)
		self.save(template, [present(1, 1), absent])
		with self.assertRaises(frappe.ValidationError):
			self.save(template, [present(1, 1), absent])
