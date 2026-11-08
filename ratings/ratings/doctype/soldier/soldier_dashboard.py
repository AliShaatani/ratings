from frappe import _


def get_data():
	return {
		"fieldname": "soldier",
		"transactions": [
			{"label": _("Ratings"), "items": ["Soldier Evaluation Log"]},
		],
	}
