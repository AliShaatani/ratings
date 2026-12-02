frappe.pages["evaluation-entry"].on_page_load = function (wrapper) {
	wrapper.entry = new RatingsEvaluationEntry(wrapper);
};

frappe.pages["evaluation-entry"].on_page_show = function (wrapper) {
	wrapper.entry?.apply_route_options();
};

class RatingsEvaluationEntry {
	constructor(wrapper) {
		this.page = frappe.ui.make_app_page({
			parent: wrapper,
			title: __("Evaluation Tool"),
			single_column: true,
		});
		this.route_options = {};
		this.selectedAlsiriyaNames = new Set();
		this.render_form();
		frappe.call("ratings.ratings.evaluation.get_home_data").then(({ message }) => {
			this.home = message;
			this.populate_form();
		});
	}

	apply_route_options() {
		if (!this.home || !frappe.route_options?.template) return;
		this.route_options = frappe.route_options;
		frappe.route_options = null;
		const { template, alsiriya } = this.route_options;
		this.selectedAlsiriyaNames = new Set(alsiriya ? [alsiriya] : []);
		this.clear_entry();
		this.template_control.set_value(template).then(() => this.update_categories(this.route_options.category));
		this.battalion_control.set_value("");
		this.render_alsiriyas();
	}

	clear_entry() {
		// A list loaded for other choices must not be saved under the new ones.
		this.data = null;
		this.loaded = null;
		this.page.main.find('[data-field="entry-body"]').empty();
	}

	render_form() {
		this.page.main.html(`
			<div class="ratings-entry ratings-modern">
				<div class="ratings-entry__filters">
					<div class="form-group">
						<div data-field="template-wrap"></div>
					</div>
					<div class="form-group">
						<div data-field="camp-wrap"></div>
					</div>
					<div class="form-group">
						<label>${__("Category")}</label>
						<select class="form-control" data-field="category"></select>
					</div>
					<div class="form-group">
						<div data-field="battalion-wrap"></div>
					</div>
					<div class="form-group">
						<label>${__("Date")}</label>
						<input type="date" class="form-control" data-field="date" max="${frappe.datetime.get_today()}">
					</div>
				</div>
				<div class="form-group ratings-alsiriya-picker">
					<label>${__("Alsiriya")}</label>
					<input type="search" class="form-control" data-field="alsiriya-search" placeholder="${__("Search Alsiriya")}">
					<div data-field="alsiriyas"></div>
				</div>
				<button class="btn btn-default" data-action="load">${__("Load Roster")}</button>
				<div data-field="entry-body"></div>
			</div>
		`);
		this.template_control = frappe.ui.form.make_control({
			df: {
				fieldtype: "Link",
				options: "Evaluation Template",
				fieldname: "evaluation_template",
				label: __("Evaluation Template"),
				placeholder: __("Select Evaluation Template"),
				get_query: () => ({
					filters: { name: ["in", (this.home?.templates || []).map((row) => row.name)] },
				}),
				change: () => {
					if (!this.home) return;
					this.clear_entry();
					this.update_categories();
				},
			},
			parent: this.page.main.find('[data-field="template-wrap"]'),
			render_input: true,
		});
		this.camp_control = frappe.ui.form.make_control({
			df: {
				fieldtype: "Link",
				options: "Camp",
				fieldname: "camp",
				label: __("Camp"),
				placeholder: __("Select Camp"),
				change: () => {
					if (!this.home) return;
					this.clear_entry();
					this.on_camp_change();
				},
			},
			parent: this.page.main.find('[data-field="camp-wrap"]'),
			render_input: true,
		});
		this.battalion_control = frappe.ui.form.make_control({
			df: {
				fieldtype: "Link",
				options: "Battalion",
				fieldname: "battalion",
				label: __("Battalion (optional)"),
				placeholder: __("Select Battalion"),
				get_query: () => {
					const camp = this.camp_control.get_value();
					return camp ? { filters: { camp } } : {};
				},
				change: () => {
					if (!this.home) return;
					this.clear_entry();
					this.render_alsiriyas();
				},
			},
			parent: this.page.main.find('[data-field="battalion-wrap"]'),
			render_input: true,
		});
		this.page.main.find('[data-action="load"]').on("click", () => this.load_roster());
		this.page.main.on("change", '[data-field="category"], [data-field="date"], [data-field="alsiriyas"]', () =>
			this.clear_entry()
		);
		this.page.main.on("input", '[data-field="alsiriya-search"]', () => this.render_alsiriyas());
		this.page.main.on("change", '[data-field="alsiriyas"] input[type="checkbox"]', (event) => {
			if (event.target.checked) {
				this.selectedAlsiriyaNames.add(event.target.value);
			} else {
				this.selectedAlsiriyaNames.delete(event.target.value);
			}
		});
	}

	populate_form() {
		if (this.home.setup_message) {
			this.page.main.html(`<div class="alert alert-info">${frappe.utils.escape_html(this.home.setup_message)}</div>`);
			return;
		}
		this.camp_control.set_value(this.home.camp || "");
		this.on_camp_change(false);
		this.page.main.find('[data-field="date"]').val(this.home.date);
		this.update_categories();
		this.render_alsiriyas();
		this.apply_route_options();
	}

	update_categories(wanted) {
		const name = this.template_control.get_value();
		const template = (this.home.templates || []).find((row) => row.name === name);
		const categories = template ? template.categories : [];
		const current = wanted || this.page.main.find('[data-field="category"]').val();
		this.set_options(
			"category",
			categories.map((category) => ({ name: category, label: __(category) })),
			"name",
			"label",
			categories.includes(current) ? current : undefined
		);
	}

	on_camp_change(render = true) {
		const camp = this.camp_control.get_value();
		const battalion = this.battalion_control.get_value();
		if (battalion && camp) {
			frappe.db.get_value("Battalion", battalion, "camp").then(({ message }) => {
				if (message && message.camp !== camp) this.battalion_control.set_value("");
			});
		}
		if (render) this.render_alsiriyas();
	}

	set_options(field, rows, value_key, label_key, selected) {
		const $select = this.page.main.find(`[data-field="${field}"]`);
		$select.empty();
		for (const row of rows) {
			const value = row[value_key];
			const option = new Option(row[label_key], value, false, value === selected);
			$select.append(option);
		}
		if (!selected && rows.length) $select.val(rows[0][value_key]);
	}

	render_alsiriyas() {
		const battalion = this.battalion_control.get_value();
		const camp = this.camp_control.get_value();
		const search = (this.page.main.find('[data-field="alsiriya-search"]').val() || "").trim().toLowerCase();
		const selectedAlsiriyas = this.selectedAlsiriyaNames;
		const alsiriyas = (this.home.alsiriyas || []).filter(
			(alsiriya) =>
				(!camp || alsiriya.camp === camp) && (!battalion || alsiriya.battalion === battalion)
		);
		// Nothing outside the chosen camp and battalion stays selected unseen.
		const offered = new Set(alsiriyas.map((alsiriya) => alsiriya.name));
		for (const name of selectedAlsiriyas) if (!offered.has(name)) selectedAlsiriyas.delete(name);
		const shown = alsiriyas.filter(
			(alsiriya) =>
				selectedAlsiriyas.has(alsiriya.name) ||
				`${alsiriya.alsiriya_name} ${alsiriya.battalion_name || ""}`.toLowerCase().includes(search)
		);
		const html = shown
			.map(
				(alsiriya) => `
					<label class="ratings-alsiriya-option">
						<input type="checkbox" value="${frappe.utils.escape_html(alsiriya.name)}" ${selectedAlsiriyas.has(alsiriya.name) ? "checked" : ""}>
						<span>${frappe.utils.escape_html(alsiriya.alsiriya_name)} <small class="text-muted">${frappe.utils.escape_html(alsiriya.battalion_name || "")}</small></span>
					</label>`
			)
			.join("");
		this.page.main.find('[data-field="alsiriyas"]').html(html || `<div class="text-muted">${__("No Alsiriya available.")}</div>`);
	}

	selected_alsiriyas() {
		return [...this.selectedAlsiriyaNames];
	}

	load_roster() {
		const template = this.template_control.get_value();
		const category = this.page.main.find('[data-field="category"]').val();
		const alsiriyas = this.selected_alsiriyas();
		if (!template || !category || !alsiriyas.length) {
			frappe.msgprint(__("Choose a template, category, and at least one Alsiriya."));
			return;
		}
		const selectedTemplate = (this.home.templates || []).find((row) => row.name === template);
		if (selectedTemplate.evaluation_type === "Individual" && alsiriyas.length !== 1) {
			frappe.msgprint(__("Individual evaluations require exactly one Alsiriya."));
			return;
		}
		const loaded = {
			category,
			alsiriyas,
			date: this.page.main.find('[data-field="date"]').val(),
			battalion: this.battalion_control.get_value() || null,
		};
		this.clear_entry();
		this.loaded = loaded;
		this.page.main.find('[data-field="entry-body"]').html(`<p class="text-muted">${__("Loading roster...")}</p>`);
		frappe
			.call("ratings.ratings.evaluation.get_entry_data", {
				template_name: template,
				category,
				alsiriya_names: alsiriyas,
				date: loaded.date,
				battalion: loaded.battalion,
			})
			.then(({ message }) => this.loaded === loaded && this.render_entry(message))
			.catch(() => this.clear_entry());
	}

	render_entry(data) {
		this.data = data;
		const { template, soldiers, already_recorded } = data;
		const isCountOnly = template.evaluation_type === "Group" && template.attendance_mode === "Count Only";
		const isGroup = template.evaluation_type === "Group";
		const duplicateWarning = already_recorded.length
			? `<div class="alert alert-warning">${__("Already recorded today for")}: ${already_recorded.map(frappe.utils.escape_html).join(", ")}</div>`
			: "";
		const strengthFields = isCountOnly
			? `<div class="ratings-count-fields">
					<label>${__("Total Strength")}<input type="number" min="0" step="1" required class="form-control" data-field="total-strength" value="${data.total_strength}"></label>
					<label>${__("Absent Count")}<input type="number" min="0" step="1" required class="form-control" data-field="absent-count" value="0"></label>
					<label>${__("In Jail Count")}<input type="number" min="0" step="1" required class="form-control" data-field="excused-count" value="${data.excused_count}"></label>
				</div>`
			: `<p class="text-muted">${__("Registered strength")}: ${soldiers.length}${data.excused_count ? ` · ${__("In Jail")}: ${data.excused_count}` : ""}</p>`;
		const itemHeadings = template.items
			.map((item) => `<th>${frappe.utils.escape_html(item.item_name)}${template.calculation_method === "Sum" ? ` (${item.maximum_score})` : " (%)"}</th>`)
			.join("");
		const groupScoreInputs = isGroup
			? `<div class="ratings-group-scores">
					<h4>${__("Group Scores")}</h4>
					<div class="row">${template.items
						.map(
							(item) => `<div class="col-sm-3 form-group">
								<label>${frappe.utils.escape_html(item.item_name)} (${template.calculation_method === "Sum" ? item.maximum_score : 100})</label>
								<input type="number" min="0" max="${template.calculation_method === "Sum" ? item.maximum_score : 100}" step="0.01" required class="form-control ratings-group-score" data-item="${frappe.utils.escape_html(item.name)}">
							</div>`
						)
						.join("")}</div>
				</div>`
			: "";
		const peopleTable =
			isCountOnly || !soldiers.length
				? ""
				: `<input type="search" class="form-control ratings-soldier-search" data-field="soldier-search" placeholder="${__("Search soldiers by name or military number")}">
					<div class="table-responsive"><table class="table table-bordered ratings-attendees">
						<thead><tr><th>${__("Soldier")}</th><th>${__("Status")}</th>${isGroup ? "" : itemHeadings}</tr></thead>
						<tbody>${soldiers
							.map(
								(soldier) => `<tr data-soldier="${frappe.utils.escape_html(soldier.name)}" class="${soldier.forced_status ? "ratings-excused-row" : ""}">
									<td>${frappe.utils.escape_html(soldier.soldier_name)} <span class="text-muted">${frappe.utils.escape_html(soldier.name)}</span></td>
									<td>${soldier.forced_status
										? `<span class="indicator-pill orange">${__(soldier.forced_status)}</span><input type="hidden" class="ratings-status" value="${frappe.utils.escape_html(soldier.forced_status)}">`
										: `<select class="form-control ratings-status"><option value="Present">${__("Present")}</option><option value="Absent">${__("Absent")}</option></select>`}</td>
									${isGroup ? "" : template.items
										.map(
											(item) => `<td><input type="number" min="0" max="${template.calculation_method === "Sum" ? item.maximum_score : 100}" step="0.01" ${soldier.forced_status ? "disabled" : "required"} class="form-control ratings-person-score" data-item="${frappe.utils.escape_html(item.name)}"></td>`
										)
										.join("")}
								</tr>`
							)
							.join("")}</tbody>
					</table></div>`;

		this.page.main.find('[data-field="entry-body"]').html(`
			<div class="ratings-entry__results">
				${duplicateWarning}
				<h3>${frappe.utils.escape_html(template.evaluation_name)}</h3>
				<p class="text-muted">${__(template.evaluation_type)} · ${__(template.calculation_method)} · ${__(template.attendance_mode)}</p>
				${strengthFields}
				${groupScoreInputs}
				${peopleTable}
				${!isCountOnly && !soldiers.length ? `<div class="alert alert-warning">${__("No soldiers match this category in the selected Alsiriya.")}</div>` : ""}
				<button class="btn btn-primary" data-action="save" ${already_recorded.length || (!isCountOnly && !soldiers.length) ? "disabled" : ""}>${__("Save Evaluation Results")}</button>
			</div>
		`);
		this.page.main.find('[data-action="save"]').on("click", () => this.save());
		this.page.main.find('[data-field="soldier-search"]').on("input", (event) => {
			const search = event.target.value.trim().toLowerCase();
			this.page.main.find(".ratings-attendees tbody tr").each((_, row) => {
				$(row).toggle($(row).text().toLowerCase().includes(search));
			});
		});
		this.page.main.find(".ratings-status").on("change", function () {
			$(this).closest("tr").toggleClass("ratings-absent-row", this.value === "Absent");
		});
	}

	save() {
		const template = this.data.template;
		const isCountOnly = template.evaluation_type === "Group" && template.attendance_mode === "Count Only";
		if (isCountOnly) {
			const strength = this.page.main.find('[data-field="total-strength"]').val();
			const absent = this.page.main.find('[data-field="absent-count"]').val();
			if (strength === "" || absent === "") {
				frappe.msgprint(__("Enter Total Strength and Absent Count."));
				return;
			}
		}
		const $presentRows = this.page.main.find(".ratings-attendees tbody tr").filter(
			(_, row) => $(row).find(".ratings-status").val() === "Present"
		);
		const scoreInputs = template.evaluation_type === "Group"
			? this.page.main.find(".ratings-group-score")
			: $presentRows.find(".ratings-person-score");
		if (scoreInputs.toArray().some((input) => input.value === "")) {
			frappe.msgprint(__("Enter a score for every item before submitting."));
			return;
		}
		const payload = {
			evaluation_template: template.name,
			...this.loaded,
			group_scores: template.evaluation_type === "Group"
				? this.page.main.find(".ratings-group-score").map((_, input) => ({
					evaluation_item: input.dataset.item,
					score: input.value,
				})).get()
				: [],
			attendees: isCountOnly
				? []
				: this.page.main.find(".ratings-attendees tbody tr").map((_, row) => ({
					soldier: row.dataset.soldier,
					status: $(row).find(".ratings-status").val(),
					item_scores: template.evaluation_type === "Individual"
						? $(row).find(".ratings-person-score").map((_, input) => ({
							evaluation_item: input.dataset.item,
							score: input.value,
						})).get()
						: [],
				})).get(),
		};
		if (isCountOnly) {
			payload.total_strength = this.page.main.find('[data-field="total-strength"]').val();
			payload.absent_count = this.page.main.find('[data-field="absent-count"]').val();
			payload.excused_count = this.page.main.find('[data-field="excused-count"]').val();
		}
		if (this.saving) return;
		this.saving = true;
		const request = frappe.call({
			method: "ratings.ratings.evaluation.save_evaluation",
			args: { payload },
			freeze: true,
		});
		request.always(() => (this.saving = false));
		request.then(({ message }) => {
			this.clear_entry();
			const resultCount = (message.results || []).length;
			frappe.show_alert({
				message: resultCount
					? __("Saved {0} soldier result(s)", [resultCount])
					: __("Saved group evaluation result"),
				indicator: "green",
			});
			if (message.group_result) {
				frappe.set_route("Form", "Group Evaluation Log", message.group_result);
			} else if (resultCount) {
				frappe.set_route("List", "Soldier Evaluation Log", { session: message.name });
			}
		});
	}
}
