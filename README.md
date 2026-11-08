# Ratings

Ratings is a Frappe app for daily and weekly personnel evaluations, attendance tracking, and historical reporting.

## Features

- Camp, battalion, alsiriya, soldier, and instructor records
- Active evaluation templates with Sum or equal-weight Average scoring
- Individual, Group-Roster, and Group-Count-Only evaluation entry
- An Evaluation Tool that selects a template, loads eligible soldiers, and creates linked individual or group result records
- Snapshot-based soldier and group results created from submitted evaluation batches
- Instructor dashboard and responsive custom evaluation entry page
- Repeated Absence, Soldier Progress, Unit Averages, and Instructor Activity reports
- Instructor data scope based on assigned camp and evaluation categories; sensitive contact fields are restricted to Ratings Managers and System Managers

For Average calculations, each item is scored from 0 to 100 and the final percentage is the arithmetic mean. Instructors use the Evaluation Tool to select a template, load the eligible roster, enter scores, and save results. Each soldier result links directly to the soldier, instructor, template, and evaluation batch; group results link to the instructor and batch. Count Only group sessions require the instructor to enter Total Strength and Absent Count; because there is no roster, those sessions create only a group result.

Evaluation Sessions are internal, read-only batch records created by the Evaluation Tool; use the tool to start an evaluation and the linked result records to review outcomes.

## Installation

### Docker (frappe_docker) — official way

Add Ratings to the `apps.json` you build your image from (see `deploy/apps.json`; drop ERPNext if you don't use it):

```json
{"url": "https://github.com/YOUR_ACCOUNT/ratings.git", "branch": "main"}
```

Build the image (from your frappe_docker checkout):

```bash
docker build \
  --build-arg=FRAPPE_PATH=https://github.com/frappe/frappe \
  --build-arg=FRAPPE_BRANCH=version-16 \
  --secret=id=apps_json,src=apps.json \
  --tag=custom-frappe:16 \
  --file=images/layered/Containerfile .
```

Use that image for **every** service (backend, frontend, websocket, workers, scheduler), then:

```bash
bench --site <site> install-app ratings
bench --site <site> migrate
```

The frontend container must run the same image, otherwise `/assets/ratings/...` (CSS and the Cairo font) returns 404.

### Bench (no Docker)

```bash
bench get-app https://github.com/YOUR_ACCOUNT/ratings.git
bench --site <site> install-app ratings
```

### Notes

From the bench directory, install the app on the target site:

```bash
bench --site <site-name> install-app ratings
```

Assign the **Ratings Manager** role to administrators who configure evaluation templates and organizational records. Create an Instructor linked to an enabled Frappe User; saving the Instructor automatically grants that user the **Ratings Instructor** role. Select the instructor's categories using the multi-select field and assign a camp. The default Officer, Soldier, and Recruit categories are created automatically.

At least one Camp, Battalion, Alsiriya, and active Evaluation Template must be configured before instructors can submit evaluations. Register soldiers for Individual and Group-Roster evaluations; Group-Count-Only evaluations accept manually entered strength and can be used without a complete roster.
