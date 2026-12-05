from unittest.mock import Mock, call, patch

import frappe
from frappe.utils.password import check_password
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, today

from werkzeug.exceptions import HTTPException

from ratings.ratings import evaluation, mobile, scoring
from ratings.ratings.report.unit_averages.unit_averages import execute as unit_averages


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


class TestRules(RatingsTestCase):
	def count_only(self, template, category="Soldier", **extra):
		values = {"total_strength": 5, "absent_count": 0, "group_scores": self.scores(template, 10, 30)}
		return self.save(template, category=category, **{**values, **extra})

	def test_count_only_is_per_category(self):
		other = f"Cat {self.tag}"
		make("Evaluation Category", category=other, subject_doctype="Soldier")
		template = self.make_template("Group", mode="Count Only", categories=("Soldier", other))
		self.count_only(template)
		self.count_only(template, other)
		with self.assertRaises(frappe.ValidationError):
			self.count_only(template)

	def test_group_needs_someone_present(self):
		template = self.make_template("Group", mode="Count Only")
		for strength, absent in ((0, 0), (5, 5)):
			with self.assertRaises(frappe.ValidationError):
				self.count_only(template, total_strength=strength, absent_count=absent)

	def test_dates(self):
		template = self.make_template("Group", mode="Count Only")
		for date in (add_days(today(), 1), "1900-01-01"):
			with self.assertRaises(frappe.ValidationError):
				self.count_only(template, date=date)

	def test_one_camp_per_session(self):
		camp = make("Camp", camp_name=f"Other {self.tag}").name
		battalion = make("Battalion", battalion_name="B", camp=camp).name
		foreign = make("Alsiriya", alsiriya_name="A", battalion=battalion).name
		with self.assertRaises(frappe.ValidationError):
			self.count_only(self.make_template("Group", mode="Count Only"), alsiriyas=[self.alsiriya, foreign])

	def test_used_template_keeps_its_rules(self):
		template = self.make_template("Group", mode="Count Only")
		self.count_only(template)
		template.reload()
		template.is_active = 0
		template.save()
		template.evaluation_type = "Individual"
		with self.assertRaises(frappe.ValidationError):
			template.save()

	def test_cancel(self):
		template = self.make_template("Group", mode="Count Only")
		name = self.count_only(template)["name"]
		session = frappe.get_doc("Evaluation Session", name)
		manager = make_user(f"rm-{self.tag}@example.com", ["Ratings Manager"])
		admin = make_user(f"sm-{self.tag}@example.com", ["System Manager"])
		self.assertFalse(session.has_permission("cancel", user=manager))
		self.assertFalse(session.has_permission("write", user=admin))
		frappe.set_user(admin)
		session.cancel()
		self.assertFalse(frappe.db.exists("Group Evaluation Log", {"session": name}))

	def test_category_cannot_grant_other_roles(self):
		category = make("Evaluation Category", category=f"Cat {self.tag}", subject_doctype="Soldier")
		category.instructor_role = "System Manager"
		with self.assertRaises(frappe.ValidationError):
			category.save()
		# Even a role stored earlier is neither granted nor removed.
		category.reload()
		category.db_set("instructor_role", "System Manager")
		instructor = frappe.get_doc("Instructor", self.instructor)
		instructor.append("categories", {"category": category.name})
		instructor.save()
		self.assertNotIn("System Manager", frappe.get_roles(self.user))
		admin = make_user(f"sm-{self.tag}@example.com", ["System Manager"])
		make("Instructor", military_number=f"S-{self.tag}", instructor_name="S", camp=self.camp, user=admin, categories=[{"category": "Soldier"}])
		self.assertIn("System Manager", frappe.get_roles(admin))

	def test_managers_do_not_edit_categories(self):
		manager = make_user(f"rm-{self.tag}@example.com", ["Ratings Manager"])
		for ptype in ("create", "write", "delete"):
			self.assertFalse(frappe.has_permission("Evaluation Category", ptype, user=manager))

	def test_role_leaves_with_the_instructor(self):
		instructor = frappe.get_doc("Instructor", self.instructor)
		other = make_user(f"new-{self.tag}@example.com")
		instructor.user = other
		instructor.save()
		self.assertNotIn("Ratings Instructor", frappe.get_roles(self.user))
		self.assertIn("Ratings Instructor", frappe.get_roles(other))
		instructor.delete()
		self.assertNotIn("Ratings Instructor", frappe.get_roles(other))

	def test_disabled_user_can_be_edited(self):
		frappe.db.set_value("User", self.user, "enabled", 0)
		instructor = frappe.get_doc("Instructor", self.instructor)
		instructor.phone = "0911"
		instructor.save()

	def test_moving_a_battalion_moves_its_people(self):
		camp = make("Camp", camp_name=f"Other {self.tag}").name
		battalion = frappe.get_doc("Battalion", self.battalion)
		battalion.camp = camp
		battalion.save()
		self.assertEqual(frappe.db.get_value("Alsiriya", self.alsiriya, "camp"), camp)
		self.assertEqual(frappe.db.get_value("Soldier", self.soldiers[0], "camp"), camp)

	def test_records_of_another_camp_cannot_be_opened(self):
		camp = make("Camp", camp_name=f"Other {self.tag}").name
		battalion = make("Battalion", battalion_name="B", camp=camp).name
		alsiriya = make("Alsiriya", alsiriya_name="A", battalion=battalion).name
		soldier = make("Soldier", military_number=f"{self.tag}-X", soldier_name="X", category="Soldier", alsiriya=alsiriya, phone="0911").name
		for doctype, own, foreign in (
			("Camp", self.camp, camp),
			("Battalion", self.battalion, battalion),
			("Alsiriya", self.alsiriya, alsiriya),
			("Soldier", self.soldiers[0], soldier),
		):
			self.assertTrue(frappe.has_permission(doctype, "read", own, user=self.user))
			self.assertFalse(frappe.has_permission(doctype, "read", foreign, user=self.user))

	def test_unit_averages_count_each_alsiriya(self):
		second = make("Alsiriya", alsiriya_name="Second", battalion=self.battalion).name
		make("Soldier", military_number=f"{self.tag}-9", soldier_name="N", category="Soldier", alsiriya=second, phone="0911")
		template = self.make_template("Group")
		self.save(
			template,
			[{"soldier": s, "status": "Present"} for s in (*self.soldiers, f"{self.tag}-9")],
			alsiriyas=[self.alsiriya, second],
			group_scores=self.scores(template, 20, 20),
		)
		rows = {row.alsiriya: row for row in unit_averages({"evaluation_template": template.name})[1]}
		self.assertEqual((rows[self.alsiriya].present_count, rows[second].present_count), (2, 1))
		self.assertEqual(rows[second].battalion, self.battalion)
		self.assertEqual(rows[second].average_percentage, 80)


class TestMobile(RatingsTestCase):
	def add(self, number, **values):
		return make(
			"Instructor",
			**{
				"military_number": f"{number}-{self.tag}",
				"instructor_name": "M",
				"camp": self.camp,
				"categories": [{"category": "Soldier"}],
				**values,
			},
		)

	def test_account_without_a_user(self):
		with self.assertRaises(frappe.ValidationError):
			self.add("M0")
		doc = self.add("M1", phone="091 000-1234")
		self.assertEqual(mobile.find_user(doc.name), doc.user)
		self.assertEqual(check_password(doc.user, "0910001234"), doc.user)
		self.assertIn("Ratings Instructor", frappe.get_roles(doc.user))
		self.assertTrue(doc.must_change_password)
		# Managers may correct the phone before the instructor chooses a password, not after.
		doc.phone = "0920001234"
		doc.save()
		check_password(doc.user, "0920001234")
		frappe.set_user(doc.user)
		mobile.change_password("Chosen-pass-77")
		frappe.set_user("Administrator")
		doc.reload()
		doc.must_change_password = 1
		doc.phone = "0930001234"
		doc.save()
		self.assertFalse(doc.must_change_password)
		check_password(doc.user, "Chosen-pass-77")

	def test_managers_can_set_the_phone(self):
		manager = make_user(f"rm-{self.tag}@example.com", ["Ratings Manager"])
		frappe.set_user(manager)
		doc = frappe.get_doc(
			{
				"doctype": "Instructor",
				"military_number": f"M5-{self.tag}",
				"instructor_name": "M",
				"camp": self.camp,
				"phone": "0910001234",
				"categories": [{"category": "Soldier"}],
			}
		).insert()
		self.assertEqual(doc.phone, "0910001234")

	def test_account_is_closed_when_unused(self):
		doc = self.add("M2", phone="0910001234")
		app_user = doc.user
		doc.user = make_user(f"real-{self.tag}@example.com")
		doc.save()
		self.assertFalse(frappe.db.get_value("User", app_user, "enabled"))
		self.assertEqual(mobile.find_user(app_user), None)

	def test_linked_user_signs_in_both_ways(self):
		frappe.db.set_value("User", self.user, "username", f"u{self.tag}")
		for usr in (self.instructor, self.user, f"u{self.tag}"):
			self.assertEqual(mobile.find_user(usr), self.user)
		for usr in ("Administrator", "", "nobody"):
			self.assertIsNone(mobile.find_user(usr))

	def test_password_rules(self):
		doc = self.add("M3", phone="0910001234")
		frappe.set_user(doc.user)
		# First login: no current password, but not short and not the phone.
		for new in ("short", "0910001234"):
			with self.assertRaises(frappe.ValidationError):
				mobile.change_password(new)
		mobile.change_password("Chosen-pass-77")
		# Afterwards the current password is required, and must be right.
		for old, new in ((None, "Other-pass-88"), ("wrong", "Other-pass-88"), ("Chosen-pass-77", "Chosen-pass-77")):
			with self.assertRaises(frappe.ValidationError):
				mobile.change_password(new, old)
		mobile.change_password("Other-pass-88", "Chosen-pass-77")

	def test_keeping_the_phone_as_password(self):
		doc = self.add("M7", phone="0910001234")
		frappe.set_user(doc.user)
		mobile.keep_phone_password()
		self.assertFalse(frappe.db.get_value("Instructor", doc.name, "must_change_password"))
		self.assertEqual(check_password(doc.user, "0910001234"), doc.user)
		# From now on a change needs the current password, the phone.
		with self.assertRaises(frappe.ValidationError):
			mobile.change_password("Chosen-pass-77")
		mobile.change_password("Chosen-pass-77", "0910001234")

	def test_only_own_records(self):
		template = self.make_template("Group", mode="Count Only")
		frappe.set_user(self.user)
		name = self.save(template, total_strength=5, absent_count=1, group_scores=self.scores(template, 10, 30))["name"]
		self.assertEqual([row.name for row in mobile.get_records()["records"]], [name])
		self.assertEqual(mobile.get_record(name)["present_count"], 4)
		frappe.set_user("Administrator")
		colleague = self.add("M4", phone="0910001234")
		frappe.set_user(colleague.user)
		self.assertEqual(mobile.get_records()["records"], [])
		with self.assertRaises(frappe.PermissionError):
			mobile.get_record(name)

	def test_record_filters(self):
		template = self.make_template("Group", mode="Count Only")
		frappe.set_user(self.user)
		scores = self.scores(template, 10, 30)
		today_name = self.save(template, total_strength=5, absent_count=0, group_scores=scores)["name"]
		old_name = self.save(template, total_strength=5, absent_count=0, group_scores=scores, date=add_days(today(), -3))["name"]

		def names(**filters):
			return [row.name for row in mobile.get_records(**filters)["records"]]

		self.assertEqual(names(days=1), [today_name])
		self.assertEqual(names(days=7, template=template.name, alsiriya=self.alsiriya), [today_name, old_name])
		self.assertEqual(names(template="another"), [])
		self.assertEqual(names(alsiriya="another"), [])
		choices = mobile.get_records()
		self.assertEqual((choices["templates"], [row.name for row in choices["alsiriyas"]]), ([template.name], [self.alsiriya]))
		self.assertNotIn("templates", mobile.get_records(start=20))

	def request(self, path, **form):
		frappe.local.request = frappe._dict(path=path)
		self.addCleanup(setattr, frappe.local, "request", None)
		with patch.object(frappe.local, "form_dict", frappe._dict(form)):
			mobile.restrict_phone_accounts()

	def test_phone_account_reaches_only_the_app(self):
		doc = self.add("M6", phone="0910001234")
		frappe.set_user(doc.user)
		home = "/api/method/ratings.ratings.mobile.get_home"
		self.request("/instructor-app")
		self.request("/api/method/ratings.ratings.mobile.change_password")
		with self.assertRaises(frappe.PermissionError):
			self.request(home)
		mobile.change_password("Chosen-pass-77")
		self.request(home)
		for path in ("/api/resource/Soldier", "/api/method/frappe.client.get_list", "/api/v2/method/logout"):
			with self.assertRaises(frappe.PermissionError):
				self.request(path)
		with self.assertRaises(frappe.PermissionError):
			self.request("/instructor-app", cmd="frappe.client.get_list")
		for path in ("/desk", "/app", "/", "/private/files/x"):
			with self.assertRaises(HTTPException):
				self.request(path)
		frappe.set_user(self.user)
		self.request("/desk")

	def test_login(self):
		manager = Mock()
		with patch.object(frappe.local, "login_manager", manager, create=True):
			for usr in ("Administrator", "nobody", self.soldiers[0]):
				with self.assertRaises(frappe.AuthenticationError):
					mobile.login(usr, "x")
			manager.login.assert_not_called()
			manager.login.return_value = False
			with self.assertRaises(frappe.ValidationError):
				mobile.login(self.instructor, "secret")
			self.assertEqual((frappe.form_dict.usr, frappe.form_dict.pwd), (self.user, "secret"))


class TestLock(RatingsTestCase):
	def test_lock_starts_a_new_snapshot_then_locks_in_order(self):
		calls = Mock()
		with (
			patch.object(frappe.local, "request", object(), create=True),
			patch.object(frappe.db, "rollback", calls.rollback),
			patch.object(frappe.db, "get_value", calls.get_value),
		):
			scoring.lock("Alsiriya", ["B", "A", "B"])
		self.assertEqual(
			calls.mock_calls,
			[call.rollback(), *(call.get_value("Alsiriya", name, "name", for_update=True) for name in "AB")],
		)

	def test_saving_takes_the_lock(self):
		template = self.make_template("Group", mode="Count Only")
		with patch.object(evaluation, "lock") as lock:
			self.save(template, total_strength=5, absent_count=0, group_scores=self.scores(template, 10, 30))
		lock.assert_called_once_with("Alsiriya", [self.alsiriya])

	def test_long_template_names(self):
		with self.assertRaises(frappe.CharacterLengthExceededError):
			make(
				"Evaluation Template",
				evaluation_name="x" * 101,
				evaluation_type="Group",
				calculation_method="Average",
				attendance_mode="Roster",
				categories=[{"category": "Soldier"}],
				items=[{"item_name": "A", "maximum_score": 1}],
			)


class TestHomeStats(RatingsTestCase):
	def test_only_managers_see_stats(self):
		before = evaluation.get_home_data()["stats"]
		template = self.make_template()
		frappe.set_user(self.user)
		self.save(template, [{"soldier": s, "status": "Absent", "item_scores": []} for s in self.soldiers])
		self.assertIsNone(evaluation.get_home_data()["stats"])
		self.assertRaises(frappe.PermissionError, evaluation.soldiers_card)
		frappe.set_user("Administrator")
		stats = evaluation.get_home_data()["stats"]
		self.assertEqual(stats["evaluations"], before["evaluations"] + 1)
		self.assertEqual(len(stats["daily"]), 30)
		self.assertEqual(stats["daily"][-1], {"date": today(), "count": before["daily"][-1]["count"] + 1})
		self.assertEqual(evaluation.soldiers_card(), stats["soldiers"])
