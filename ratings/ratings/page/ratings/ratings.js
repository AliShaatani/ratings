function statsHtml(stats) {
	if (!stats) return "";
	const tile = (label, value) => `
		<div class="col-6 col-md-3">
			<div class="ratings-card ratings-stat">
				<div class="text-muted">${label}</div>
				<div class="ratings-stat__value">${frappe.utils.escape_html(String(value))}</div>
			</div>
		</div>`;
	return `
		<div class="row">
			${tile(__("Soldiers"), stats.soldiers)}
			${tile(__("Instructors"), stats.instructors)}
			${tile(__("Submitted Evaluations"), stats.evaluations)}
			${tile(__("Average Evaluations per Day"), stats.daily_average)}
		</div>
		<div class="ratings-card">
			<div class="ratings-card__title">${__("Evaluations per Day (Last {0} Days)", [stats.days])}</div>
			<div class="ratings-stats__chart"></div>
		</div>`;
}

frappe.pages["ratings"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: __("Today's Evaluations"),
		single_column: true,
	});

	frappe.call("ratings.ratings.evaluation.get_home_data").then(({ message }) => {
		const alsiriyas = message.alsiriyas || [];
		const templates = message.templates || [];
		const recorded = message.recorded || {};
		const cards = alsiriyas
			.map((alsiriya) => {
				const choices = templates
					.map(
						(template) =>
							`<option value="${frappe.utils.escape_html(template.name)}">${frappe.utils.escape_html(template.evaluation_name)}</option>`
					)
					.join("");
				const done = recorded[alsiriya.name] || [];
				return `
					<div class="col-md-6">
						<div class="ratings-card">
							<div class="ratings-card__title">${frappe.utils.escape_html(alsiriya.alsiriya_name)}</div>
							<div class="text-muted">${frappe.utils.escape_html(alsiriya.battalion_name || "")}</div>
							${done.length ? `<div class="ratings-recorded">${__("Recorded today")}: ${done.map(frappe.utils.escape_html).join(", ")}</div>` : `<div class="ratings-pending">${__("No evaluation recorded today")}</div>`}
							<div class="ratings-card__actions">
								<select class="form-control ratings-template">${choices}</select>
								<button class="btn btn-primary btn-sm ratings-start" data-alsiriya="${frappe.utils.escape_html(alsiriya.name)}">${__("Start evaluation")}</button>
							</div>
						</div>
					</div>`;
			})
			.join("");
		const alsiriyaContent = message.setup_message
			? ""
			: cards || `<div class="col-md-12 text-muted">${__("No Alsiriya are configured for your camp.")}</div>`;

		page.main.html(`
			<div class="ratings-page">
				<div class="ratings-page__intro">
					<h3>${message.instructor
						? __("Welcome, {0}", [frappe.utils.escape_html(message.instructor)])
						: __("Ratings")}</h3>
					${message.setup_message
						? `<div class="alert alert-info">${frappe.utils.escape_html(message.setup_message)}</div>`
						: `<p class="text-muted">${__("Choose a template and Alsiriya to record an evaluation for {0}.", [frappe.utils.escape_html(message.date)])}</p>`}
				</div>
				${statsHtml(message.stats)}
				<div class="row">${alsiriyaContent}</div>
			</div>
		`);

		if (message.stats) {
			new frappe.Chart(page.main.find(".ratings-stats__chart")[0], {
				type: "bar",
				height: 220,
				colors: ["#2490ef"],
				data: {
					labels: message.stats.daily.map((row) => frappe.datetime.str_to_user(row.date)),
					datasets: [{ name: __("Evaluations"), values: message.stats.daily.map((row) => row.count) }],
				},
			});
		}

		page.main.find(".ratings-start").on("click", function () {
			const alsiriya = this.dataset.alsiriya;
			const template = $(this).siblings(".ratings-template").val();
			if (!template) {
				frappe.msgprint(__("There are no active templates available."));
				return;
			}
			const selectedTemplate = templates.find((row) => row.name === template);
			frappe.route_options = {
				alsiriya,
				template,
				category: selectedTemplate.categories.find((category) => message.categories.includes(category)),
			};
			frappe.set_route("evaluation-entry");
		});
	});
};
