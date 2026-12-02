app_name = "ratings"
app_title = "Ratings"
app_publisher = "Ratings"
app_description = "Personnel evaluation and progress tracking"
app_email = "support@example.com"
app_license = "MIT"
app_home = "/app/ratings"
before_request = ["ratings.ratings.mobile.restrict_phone_accounts"]
before_install = "ratings.install.before_install"
after_install = "ratings.install.after_install"
after_migrate = "ratings.install.after_migrate"
app_include_css = ["/assets/ratings/css/ratings.css"]
doctype_js = {
	"Evaluation Session": "public/js/evaluation_session.js",
}

add_to_apps_screen = [
	{
		"name": "ratings",
		"logo": "/assets/ratings/images/ratings.svg",
		"title": "Ratings",
		"route": "/app/ratings",
		"has_permission": "ratings.permissions.has_app_permission",
	}
]

# The role an Evaluation Category may grant, by the kind of person it evaluates. Other apps add theirs.
ratings_instructor_roles = {"Soldier": "Ratings Instructor"}
# Submitted documents that record results of an Evaluation Template.
ratings_session_doctypes = ["Evaluation Session"]

permission_query_conditions = {
	"Camp": "ratings.permissions.get_camp_query",
	"Battalion": "ratings.permissions.get_battalion_query",
	"Alsiriya": "ratings.permissions.get_alsiriya_query",
	"Soldier": "ratings.permissions.get_soldier_query",
	"Evaluation Template": "ratings.permissions.get_template_query",
	"Evaluation Session": "ratings.permissions.get_session_query",
	"Soldier Evaluation Log": "ratings.permissions.get_soldier_log_query",
	"Group Evaluation Log": "ratings.permissions.get_group_log_query",
}

has_permission = {
	"Camp": "ratings.permissions.has_scope_permission",
	"Battalion": "ratings.permissions.has_scope_permission",
	"Alsiriya": "ratings.permissions.has_scope_permission",
	"Soldier": "ratings.permissions.has_scope_permission",
	"Evaluation Template": "ratings.permissions.has_scope_permission",
	"Evaluation Session": "ratings.permissions.has_session_permission",
	"Soldier Evaluation Log": "ratings.permissions.has_soldier_log_permission",
	"Group Evaluation Log": "ratings.permissions.has_group_log_permission",
}
