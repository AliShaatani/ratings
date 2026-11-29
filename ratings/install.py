import csv
from pathlib import Path

import frappe


def after_install():
	_ensure_roles()
	_ensure_evaluation_categories()
	_ensure_arabic_translations()


def after_migrate():
	_ensure_roles()
	_ensure_evaluation_categories()
	_ensure_arabic_translations()
	_backfill_result_instructors()


def before_install():
	_ensure_roles()


def _ensure_evaluation_categories():
	# Starting values only: a site may rename or replace them afterwards.
	if frappe.db.count("Evaluation Category"):
		return
	for category in ("Officer", "Soldier", "Recruit"):
		frappe.get_doc(
			{
				"doctype": "Evaluation Category",
				"category": category,
				"subject_doctype": "Soldier",
				"instructor_role": "Ratings Instructor",
			}
		).insert(ignore_permissions=True)


def _ensure_arabic_translations():
	import_arabic_translations(Path(__file__).parent / "translations" / "ar.csv")


def import_arabic_translations(translation_file):
	if not frappe.db.exists("Language", "ar"):
		frappe.throw("Arabic language (ar) is required to install Ratings translations.")

	with translation_file.open(encoding="utf-8", newline="") as file:
		translations = [row for row in csv.reader(file) if len(row) >= 2]

	sources = list({row[0] for row in translations})
	existing = frappe.get_all(
		"Translation",
		filters={"language": "ar", "source_text": ["in", sources]},
		fields=["name", "source_text", "translated_text", "context"],
		limit_page_length=0,
	)
	existing_by_source = {
		(row.source_text, row.context or ""): row for row in existing
	}
	changed = False

	for row in translations:
		source, translated = row[:2]
		context = row[2] if len(row) > 2 else ""
		existing_translation = existing_by_source.get((source, context))
		if existing_translation:
			if existing_translation.translated_text != translated:
				frappe.db.set_value(
					"Translation",
					existing_translation.name,
					"translated_text",
					translated,
					update_modified=False,
				)
				changed = True
			continue

		translation = frappe.get_doc(
			{
				"doctype": "Translation",
				"language": "ar",
				"source_text": source,
				"translated_text": translated,
				"context": context or None,
			}
		).insert(ignore_permissions=True)
		changed = True
		existing_by_source[(source, context)] = translation

	if changed:
		from frappe.translate import clear_cache

		clear_cache()


def _backfill_result_instructors():
	frappe.db.sql(
		"""
		UPDATE `tabSoldier Evaluation Log` result
		INNER JOIN `tabEvaluation Session` session ON session.name = result.session
		SET result.instructor = session.instructor
		WHERE result.instructor IS NULL OR result.instructor = ''
		"""
	)
	frappe.db.sql(
		"""
		UPDATE `tabGroup Evaluation Log` result
		INNER JOIN `tabEvaluation Session` session ON session.name = result.session
		SET result.instructor = session.instructor
		WHERE result.instructor IS NULL OR result.instructor = ''
		"""
	)


def _ensure_roles():
	for role_name in ("Ratings Manager", "Ratings Instructor", "Ratings Directory Reader"):
		if not frappe.db.exists("Role", role_name):
			frappe.get_doc(
				{
					"doctype": "Role",
					"role_name": role_name,
					"desk_access": 1,
				}
			).insert(ignore_permissions=True)
