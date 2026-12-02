frappe.listview_settings["Evaluation Category"] = {
	formatters: { category: (value) => frappe.utils.escape_html(__(value)) },
};
