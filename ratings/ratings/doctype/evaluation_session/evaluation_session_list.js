frappe.listview_settings["Evaluation Session"] = {
	add_fields: ["docstatus", "final_percentage"],
	onload(listview) {
		// Category dropdown fed by the categories defined on Evaluation Templates.
		frappe.call({
			method: "frappe.client.get_list",
			args: {
				doctype: "Evaluation Template Category",
				parent: "Evaluation Template",
				fields: ["category"],
				limit_page_length: 0,
			},
			callback(r) {
				const cats = [...new Set((r.message || []).map((d) => d.category))].sort();
				const field = listview.page.fields_dict && listview.page.fields_dict.category;
				if (field) {
					field.df.fieldtype = "Select";
					field.df.options = ["", ...cats].join("\n");
					field.refresh();
				}
			},
		});
	},
};
