frappe.query_reports["Soldier Progress"] = {
	formatter(value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);
		if (column.fieldname === "item_breakdown" && data && data.log && value) {
			const href = frappe.utils.get_form_link("Soldier Evaluation Log", data.log);
			value = `<a href="${href}">${value}</a>`;
		}
		return value;
	},
};
