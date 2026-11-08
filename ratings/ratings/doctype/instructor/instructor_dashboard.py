from frappe import _


def get_data():
	return {
		"fieldname": "instructor",
		"transactions": [
			{
				"label": _("Evaluation Results"),
				"items": ["Soldier Evaluation Log", "Group Evaluation Log"],
			},
		],
	}
