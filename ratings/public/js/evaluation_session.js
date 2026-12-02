frappe.ui.form.on("Evaluation Session", {
	onload(frm) {
		if (frm.is_new()) {
			frappe.set_route("evaluation-entry");
		}
	},
	refresh(frm) {
		frm.page.wrapper.addClass("ratings-session-form");
		if (frm.is_new()) return;
		const pct = Math.round(frm.doc.final_percentage || 0);
		const tone = pct >= 75 ? "green" : pct >= 50 ? "orange" : "red";
		frm.dashboard.clear_headline();
		frm.dashboard.set_headline(
			`<span class="indicator-pill ${tone}">${__("Final Score")}: ${pct}%</span>
			 <span class="indicator-pill gray">${frappe.utils.escape_html(__(frm.doc.category || ""))}</span>
			 <span class="indicator-pill blue">${frappe.utils.escape_html(frm.doc.camp || "")}</span>`
		);
	},
});
