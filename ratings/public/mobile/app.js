const { createApp, reactive, computed, ref, watch, onMounted, onUnmounted, nextTick } = Vue;

// ---------- server
let csrf = "";
const store = reactive({ ready: false, offline: false, profile: null, toast: null, install: false, home: null, jail: null });

class ApiError extends Error {}

function message_of(body) {
	try {
		return JSON.parse(body._server_messages)
			.map((row) => JSON.parse(row).message)
			.map((html) => new DOMParser().parseFromString(html, "text/html").body.textContent)
			.join("\n");
	} catch {
		return "";
	}
}

async function api(method, args, retried) {
	const post = args && args.post;
	const data = { ...(post || args || {}), _lang: "ar" };
	const query = new URLSearchParams();
	for (const [key, value] of Object.entries(data)) query.set(key, typeof value === "object" ? JSON.stringify(value) : value);
	let response;
	try {
		response = await fetch("/api/method/" + method + (post ? "" : "?" + query), {
			method: post ? "POST" : "GET",
			credentials: "same-origin",
			headers: { Accept: "application/json", "X-Frappe-CSRF-Token": csrf || "None" },
			body: post ? query : undefined,
		});
	} catch {
		throw new ApiError("لا يوجد اتصال بالخادم. تحقق من الشبكة ثم أعد المحاولة.");
	}
	const body = await response.json().catch(() => ({}));
	if (response.ok) {
		const warning = message_of(body);
		if (warning) toast(warning);
		return body.message;
	}
	if (body.exc_type === "CSRFTokenError" && !retried) {
		await load_session();
		return api(method, args, true);
	}
	if (!LOGINS.includes(method) && (response.status === 401 || body.session_expired)) {
		sign_out_locally();
		throw new ApiError("انتهت الجلسة. سجّل الدخول مرة أخرى.");
	}
	// Without its session a request is only "not permitted".
	if (!LOGINS.includes(method) && response.status === 403 && store.profile && !retried) {
		await load_session();
		if (!store.profile) {
			sign_out_locally();
			throw new ApiError("انتهت الجلسة. سجّل الدخول مرة أخرى.");
		}
	}
	const error = new ApiError(message_of(body) || "حدث خطأ غير متوقع. أعد المحاولة.");
	error.status = response.status;
	throw error;
}

const LOGIN = "ratings.ratings.mobile.login";
const PASSKEY = "ratings.ratings.passkey.";
// A wrong password or fingerprint is a 401 that must not read as an expired session.
const LOGINS = [LOGIN, PASSKEY + "login"];

// ---------- fingerprint / passkey (WebAuthn): the phone keeps the key, the server its public half
const can_passkey = !!window.PublicKeyCredential && isSecureContext;
const from64 = (text) => Uint8Array.from(atob(text.replace(/-/g, "+").replace(/_/g, "/")), (c) => c.charCodeAt(0)).buffer;
const to64 = (buffer) => btoa(String.fromCharCode(...new Uint8Array(buffer))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");

function credential_json(credential) {
	const r = credential.response;
	const response = { clientDataJSON: to64(r.clientDataJSON) };
	if (r.attestationObject) Object.assign(response, { attestationObject: to64(r.attestationObject), transports: r.getTransports?.() || [] });
	else Object.assign(response, { authenticatorData: to64(r.authenticatorData), signature: to64(r.signature), userHandle: r.userHandle && to64(r.userHandle) });
	return { id: credential.id, rawId: to64(credential.rawId), type: credential.type, response, clientExtensionResults: credential.getClientExtensionResults() };
}

function passkey_error(error) {
	// Cancelled, timed out, or no passkey for this site on the device.
	if (error.name === "NotAllowedError") return "لم يكتمل التحقق بالبصمة.";
	if (error.name === "InvalidStateError") return "هذه البصمة مضافة لحسابك من قبل.";
	return error.message;
}

async function passkey_sign_in() {
	const { token, options } = await api(PASSKEY + "login_options", { post: {} });
	options.challenge = from64(options.challenge);
	const credential = await navigator.credentials.get({ publicKey: options });
	return api(PASSKEY + "login", { post: { token, credential: credential_json(credential) } });
}

async function passkey_add() {
	const options = await api(PASSKEY + "registration_options", { post: {} });
	options.challenge = from64(options.challenge);
	options.user.id = from64(options.user.id);
	for (const row of options.excludeCredentials || []) row.id = from64(row.id);
	const credential = await navigator.credentials.create({ publicKey: options });
	return api(PASSKEY + "register", { post: { credential: credential_json(credential) } });
}

function use_session(session) {
	csrf = session.csrf_token || "";
	store.profile = session.profile || null;
	return session;
}

async function load_session() {
	const session = use_session(await api("ratings.ratings.mobile.get_session"));
	// Signed in to the site with an account that is not a soldier instructor, such as a prison guard.
	store.stranger = !!session.csrf_token && !session.profile;
	return session;
}

function sign_out_locally() {
	csrf = "";
	forget_unsaved();
	store.profile = store.home = store.jail = null;
	location.hash = "";
}

async function sign_out() {
	try {
		await api("logout", { post: {} });
	} catch (error) {
		if (store.profile || store.stranger) return toast(error.message, true);
	}
	store.stranger = false;
	sign_out_locally();
	await load_session().catch(() => {});
}

let toast_timer;
function toast(text, error) {
	store.toast = { text, error };
	clearTimeout(toast_timer);
	toast_timer = setTimeout(() => (store.toast = null), 5000);
}

// ---------- installing
let install_event = null;
const installed = () => matchMedia("(display-mode: standalone)").matches || navigator.standalone;
const is_ios = /iphone|ipad|ipod/i.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
const can_install = ref(false);
// Where the install guide sends the user: Android and desktop browsers install directly; iPhone adds to the
// home screen by hand; a browser inside another app (WhatsApp, Facebook…) cannot install at all.
const in_app_browser = /FBAN|FBAV|Instagram|Line\/|Snapchat|TikTok|musical_ly|; wv\)/i.test(navigator.userAgent);
const platform = in_app_browser ? "in-app" : is_ios ? "ios" : /android/i.test(navigator.userAgent) ? "android" : "desktop";
addEventListener("beforeinstallprompt", (event) => {
	event.preventDefault();
	install_event = event;
	can_install.value = true;
});
addEventListener("appinstalled", () => {
	store.install = false;
	can_install.value = false;
});

function offer_install_once() {
	if (installed() || localStorage.getItem("install_offered")) return;
	store.install = true;
	localStorage.setItem("install_offered", "1");
}

async function install() {
	if (!install_event) return;
	store.install = false;
	install_event.prompt();
	await install_event.userChoice;
	install_event = null;
	can_install.value = false;
}

// ---------- helpers
const ascii_digits = (text) => text.replace(/[٠-٩]/g, (d) => "٠١٢٣٤٥٦٧٨٩".indexOf(d)).replace(/[۰-۹]/g, (d) => "۰۱۲۳۴۵۶۷۸۹".indexOf(d));
// A phone typed on an Arabic keyboard; any other password is left exactly as typed.
const clean_password = (text) => (/^[٠-٩۰-۹+\s]+$/.test(text) ? ascii_digits(text).replace(/\s/g, "") : text);
const number_of = (text) => Number(ascii_digits(String(text)).replace(/[٫,]/g, "."));
const percent = (value) => Math.round((value || 0) * 100) / 100 + "%";
const date_text = (date) => new Intl.DateTimeFormat("ar-LY-u-nu-latn", { dateStyle: "medium" }).format(new Date(date + "T12:00"));
const status_text = { Present: "حاضر", Absent: "غائب", "In Jail": "في السجن" };
const type_text = { Individual: "فردي", Group: "جماعي" };
const go = (path) => (location.hash = path);

const PATHS = {
	share: "M12 2 7.5 6.5l1.4 1.4L11 5.8V15h2V5.8l2.1 2.1 1.4-1.4zM5 10v10a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V10h-3v2h1v8H7v-8h1v-2z",
	add_home: "M5 3h14a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2zm0 2v14h14V5zm6 3h2v3h3v2h-3v3h-2v-3H8v-2h3z",
	dots: "M12 4a2 2 0 1 1 0 4 2 2 0 0 1 0-4zm0 6a2 2 0 1 1 0 4 2 2 0 0 1 0-4zm0 6a2 2 0 1 1 0 4 2 2 0 0 1 0-4z",
	download: "M11 3h2v9.2l3.3-3.3 1.4 1.4L12 16l-5.7-5.7 1.4-1.4 3.3 3.3zM5 18h14v2H5z",
	filter: "M3 5h18l-7 8.2V19l-4 2v-7.8z",
	evaluate: "M9 16.2 4.8 12l-1.4 1.4L9 19 21 7l-1.4-1.4z",
	records: "M13 3a9 9 0 0 0-9 9H1l4 4 4-4H6a7 7 0 1 1 2 4.9l-1.4 1.5A9 9 0 1 0 13 3zm-1 5v5l4.3 2.5.7-1.2-3.5-2.1V8z",
	profile: "M12 12a5 5 0 1 0 0-10 5 5 0 0 0 0 10zm0 2c-4 0-9 2-9 5v2h18v-2c0-3-5-5-9-5z",
	back: "M12 4l-1.4 1.4L16.2 11H4v2h12.2l-5.6 5.6L12 20l8-8z",
	eye: "M12 5C7 5 2.7 8.1 1 12c1.7 3.9 6 7 11 7s9.3-3.1 11-7c-1.7-3.9-6-7-11-7zm0 12a5 5 0 1 1 0-10 5 5 0 0 1 0 10zm0-8a3 3 0 1 0 0 6 3 3 0 0 0 0-6z",
};
const Icon = { props: ["name"], setup: (props) => () => Vue.h("svg", { viewBox: "0 0 24 24", "aria-hidden": "true" }, [Vue.h("path", { d: PATHS[props.name] })]) };

const PasswordField = {
	props: ["modelValue", "label", "autocomplete"],
	emits: ["update:modelValue"],
	components: { Icon },
	setup: () => ({ shown: ref(false) }),
	template: `<label class="field pass"><span>{{ label }}</span>
		<input :type="shown ? 'text' : 'password'" :value="modelValue" @input="$emit('update:modelValue', $event.target.value)" :autocomplete="autocomplete" dir="ltr" required>
		<button type="button" @click.prevent="shown = !shown" :aria-label="shown ? 'إخفاء كلمة المرور' : 'إظهار كلمة المرور'" :aria-pressed="shown"><Icon name="eye"/></button></label>`,
};

// ---------- sign in
const Login = {
	components: { PasswordField },
	setup() {
		const form = reactive({ usr: "", pwd: "", busy: false, error: "" });
		async function submit() {
			if (form.busy) return;
			form.busy = true;
			form.error = "";
			try {
				signed_in(await api(LOGIN, { post: { usr: ascii_digits(form.usr.trim()), pwd: clean_password(form.pwd) } }));
			} catch (error) {
				form.error = error.status === 401 ? "رقم المستخدم أو كلمة المرور غير صحيحة." : error.message;
			} finally {
				form.busy = false;
			}
		}
		function signed_in(session) {
			use_session(session);
			form.pwd = "";
			go("/evaluate");
			if (!store.profile.must_change_password) offer_install_once();
		}
		async function fingerprint() {
			if (form.busy) return;
			form.busy = true;
			form.error = "";
			try {
				signed_in(await passkey_sign_in());
			} catch (error) {
				form.error = passkey_error(error);
			} finally {
				form.busy = false;
			}
		}
		return { form, submit, fingerprint, can_passkey };
	},
	template: `<div class="login">
	<header class="hero"><img src="/assets/ratings/brand/brigade-emblem.svg" alt="شعار اللواء 444 قتال">
		<b>شعبة التوجيه المعنوي</b></header>
	<form @submit.prevent="submit">
		<p class="over">منظومة التقييمات</p>
		<h1>تسجيل <em>الدخول</em></h1><span class="rule" aria-hidden="true"></span>
		<label class="field"><span>الرقم العسكري أو اسم المستخدم</span>
			<input v-model="form.usr" autocomplete="username" autocapitalize="none" spellcheck="false" dir="ltr" required></label>
		<PasswordField v-model="form.pwd" label="كلمة المرور" autocomplete="current-password"/>
		<p v-if="form.error" class="note error" role="alert">{{ form.error }}</p>
		<button class="btn" :disabled="form.busy">{{ form.busy ? "جارٍ الدخول…" : "تسجيل الدخول" }}</button>
		<button v-if="can_passkey" type="button" class="btn tonal" :disabled="form.busy" @click="fingerprint">الدخول بالبصمة</button>
	</form>
	<p>اللواء 444 قتال · منطقة طرابلس العسكرية</p></div>`,
};

// ---------- evaluate
// kind: "Soldier" (by Alsiriya) or "Prisoner" (by camp and rooms, from the jail app).
const draft = reactive({ kind: "", template: "", category: "", alsiriyas: [], camp: "", scope: "Full Jail", rooms: [], date: "", picked_date: false, entry: null });

// ---------- unsaved marks: kept on this phone as they are typed, until the server confirms the save.
// A reload, a dropped connection or a closed app loses nothing; sign out and two days clear them.
const UNSAVED_DAYS = 2;
const unsaved_key = () => store.profile && "ratings-unsaved:" + store.profile.name;
function read_unsaved() {
	try {
		const value = JSON.parse(localStorage.getItem(unsaved_key()) || "null");
		if (value && Date.now() - value.at < UNSAVED_DAYS * 864e5) return value;
	} catch {}
	forget_unsaved();
	return null;
}
function write_unsaved(value) {
	try {
		localStorage.setItem(unsaved_key(), JSON.stringify({ ...value, at: Date.now() }));
	} catch {} // storage full or blocked: the screen keeps working, only the safety copy is missing
}
function forget_unsaved() {
	const key = unsaved_key();
	if (key) localStorage.removeItem(key);
}

// Opens the entry screen with a fresh list from the server. Offline, `fallback` (the list saved with
// the marks) is used instead; a server refusal is shown, never hidden behind an old list.
async function open_entry(kind, loaded, fallback) {
	const method = kind === "Prisoner" ? "jail.evaluation.get_entry_data" : "ratings.ratings.evaluation.get_entry_data";
	let data;
	try {
		data = await api(method, loaded);
	} catch (error) {
		if (!fallback || error.status) throw error;
		data = fallback;
		toast("لا يوجد اتصال: تُعرض القائمة المحفوظة على الجهاز، واحفظ عند عودة الاتصال.");
	}
	draft.entry = { kind, loaded, data };
	go("/entry");
}

const Evaluate = {
	setup() {
		const state = reactive({ error: "", busy: false, search: "" });
		const kinds = computed(() => store.profile?.kinds || []);
		if (!kinds.value.includes(draft.kind)) draft.kind = kinds.value[0] || "Soldier";
		const prisoners = computed(() => draft.kind === "Prisoner");
		const home = computed(() => (prisoners.value ? store.jail : store.home));
		async function load() {
			state.error = "";
			try {
				if (prisoners.value) {
					store.jail = await api("jail.evaluation.get_home");
					if (!store.jail.camps.includes(draft.camp)) draft.camp = store.jail.camp || store.jail.camps[0] || "";
				} else {
					store.home = await api("ratings.ratings.mobile.get_home");
				}
				// An installed app stays open for days; only a date the instructor picked is kept.
				if (!draft.picked_date) draft.date = home.value.date;
			} catch (error) {
				state.error = error.message;
			}
		}
		function switch_kind(kind) {
			if (kind === draft.kind) return;
			Object.assign(draft, { kind, template: "", category: "", alsiriyas: [], rooms: [] });
			load();
		}
		onMounted(load);
		const on_return = () => document.visibilityState === "visible" && load();
		document.addEventListener("visibilitychange", on_return);
		onUnmounted(() => document.removeEventListener("visibilitychange", on_return));
		const template = computed(() => home.value?.templates.find((row) => row.name === draft.template));
		const rooms = computed(() => (store.jail?.rooms || []).filter((row) => row.camp === draft.camp));
		const toggle_room = (name) => (draft.rooms = draft.rooms.includes(name) ? draft.rooms.filter((row) => row !== name) : [...draft.rooms, name]);
		const shown = computed(() =>
			(store.home?.alsiriyas || []).filter(
				(row) => draft.alsiriyas.includes(row.name) || `${row.alsiriya_name} ${row.battalion_name || ""}`.includes(state.search.trim())
			)
		);
		function pick(name) {
			draft.template = name;
			const { categories, evaluation_type } = template.value;
			if (!categories.includes(draft.category)) draft.category = categories[0];
			if (evaluation_type === "Individual") draft.alsiriyas = draft.alsiriyas.slice(0, 1);
		}
		function toggle(name) {
			if (draft.alsiriyas.includes(name)) draft.alsiriyas = draft.alsiriyas.filter((row) => row !== name);
			else if (template.value?.evaluation_type === "Individual") draft.alsiriyas = [name];
			else draft.alsiriyas = [...draft.alsiriyas, name];
		}
		const unit_ready = computed(() =>
			prisoners.value ? draft.camp && (draft.scope === "Full Jail" || draft.rooms.length) : draft.alsiriyas.length
		);
		const ready = computed(() => template.value && draft.category && draft.date && unit_ready.value);
		async function start() {
			if (state.busy) return;
			state.busy = true;
			try {
				if (prisoners.value) {
					await open_entry("Prisoner", { template: draft.template, category: draft.category, camp: draft.camp, date: draft.date, scope: draft.scope, rooms: draft.scope === "Full Jail" ? [] : [...draft.rooms] });
				} else {
					await open_entry("Soldier", { template_name: draft.template, category: draft.category, alsiriya_names: [...draft.alsiriyas], date: draft.date });
				}
			} catch (error) {
				toast(error.message, true);
			} finally {
				state.busy = false;
			}
		}
		const unsaved = ref(read_unsaved());
		async function resume() {
			if (state.busy) return;
			state.busy = true;
			try {
				await open_entry(unsaved.value.kind, unsaved.value.loaded, unsaved.value.data);
			} catch (error) {
				toast(error.message, true);
			} finally {
				state.busy = false;
			}
		}
		function discard() {
			if (!confirm("حذف الدرجات التي لم تُحفظ؟")) return;
			forget_unsaved();
			unsaved.value = null;
		}
		return { store, state, draft, kinds, prisoners, home, switch_kind, template, shown, rooms, toggle_room, pick, toggle, ready, start, load, type_text, unsaved, resume, discard, date_text };
	},
	template: `<header class="bar"><h1>تقييم جديد</h1></header>
	<main class="page">
		<section v-if="unsaved" class="resume" role="status">
			<div><b>لديك تقييم لم يُحفظ</b>
				<p class="muted">{{ unsaved.data.template.evaluation_name }} · {{ date_text(unsaved.loaded.date) }}</p></div>
			<div class="resume__actions">
				<button class="btn tonal" :disabled="state.busy" @click="discard">تجاهل</button>
				<button class="btn" :disabled="state.busy" @click="resume">متابعة</button></div>
		</section>
		<div v-if="kinds.length > 1" class="segmented segmented--2" role="group" aria-label="من تقيّم">
			<button :class="{ on: !prisoners }" :aria-pressed="!prisoners" @click="switch_kind('Soldier')">الجنود</button>
			<button :class="{ on: prisoners }" :aria-pressed="prisoners" @click="switch_kind('Prisoner')">السجناء</button></div>
		<div v-if="state.error" class="center"><p>{{ state.error }}</p><button class="btn tonal" @click="load">إعادة المحاولة</button></div>
		<div v-else-if="!home" class="center"><div class="spin" role="status" aria-label="جارٍ التحميل"></div></div>
		<div v-else-if="!home.templates.length" class="center"><p>لا توجد نماذج تقييم متاحة لك حاليًا.</p></div>
		<template v-else>
			<label class="field"><span>نموذج التقييم</span>
				<select :value="draft.template" @change="pick($event.target.value)"><option value="" disabled>اختر النموذج</option>
					<option v-for="row in home.templates" :key="row.name" :value="row.name">{{ row.evaluation_name }} · {{ type_text[row.evaluation_type] }}</option></select></label>
			<template v-if="template">
				<div><p class="muted">الفئة</p><div class="chips" role="group" aria-label="الفئة">
					<button v-for="name in template.categories" :key="name" class="chip" :class="{ on: draft.category === name }" :aria-pressed="draft.category === name" @click="draft.category = name">{{ (home.labels || {})[name] || name }}</button></div></div>
				<label class="field"><span>التاريخ</span><input type="date" v-model="draft.date" @change="draft.picked_date = true" :max="home.date"></label>
				<template v-if="prisoners">
					<label v-if="home.camps.length > 1" class="field"><span>المعسكر</span><select v-model="draft.camp" @change="draft.rooms = []">
						<option v-for="name in home.camps" :key="name" :value="name">{{ name }}</option></select></label>
					<div><p class="muted">النطاق</p><div class="segmented segmented--2" role="group" aria-label="النطاق">
						<button :class="{ on: draft.scope === 'Full Jail' }" :aria-pressed="draft.scope === 'Full Jail'" @click="draft.scope = 'Full Jail'">كامل السجن</button>
						<button :class="{ on: draft.scope === 'Selected Rooms' }" :aria-pressed="draft.scope === 'Selected Rooms'" @click="draft.scope = 'Selected Rooms'">غرف محددة</button></div></div>
					<div v-if="draft.scope === 'Selected Rooms'"><p class="muted">الغرف</p><div class="chips" role="group" aria-label="الغرف">
						<button v-for="row in rooms" :key="row.name" class="chip" :class="{ on: draft.rooms.includes(row.name) }" :aria-pressed="draft.rooms.includes(row.name)" @click="toggle_room(row.name)">{{ row.room_name }}</button></div>
						<p v-if="!rooms.length" class="note">لا توجد غرف في هذا المعسكر.</p></div>
				</template>
				<div v-else><p class="muted">السرية <span v-if="template.evaluation_type === 'Individual'">(واحدة فقط)</span></p>
					<input v-if="store.home.alsiriyas.length > 8" v-model="state.search" type="search" placeholder="البحث عن سرية" aria-label="البحث عن سرية" style="margin-bottom:8px">
					<div class="chips" role="group" aria-label="السرية">
						<button v-for="row in shown" :key="row.name" class="chip" :class="{ on: draft.alsiriyas.includes(row.name) }" :aria-pressed="draft.alsiriyas.includes(row.name)" @click="toggle(row.name)">{{ row.alsiriya_name }}<small>{{ row.battalion_name }}</small></button></div>
					<p v-if="!store.home.alsiriyas.length" class="note">لا توجد سرايا في معسكرك.</p></div>
				<button class="btn" :disabled="!ready || state.busy" @click="start">{{ state.busy ? "جارٍ التحميل…" : "بدء التقييم" }}</button>
			</template>
		</template>
	</main>`,
};

const Entry = {
	components: { Icon },
	setup() {
		const { data, loaded, kind } = draft.entry;
		const prisoner = kind === "Prisoner";
		const { template } = data;
		// Soldiers and prisoners share this screen: each person has a name, a label and a line under it.
		const soldiers = (prisoner ? data.prisoners : data.soldiers).map((row) =>
			prisoner ? { ...row, label: row.prisoner_name, sub: row.room_name || "" } : { ...row, label: row.soldier_name, sub: row.name }
		);
		const group = template.evaluation_type === "Group";
		const count_only = prisoner ? !!template.count_only : group && template.attendance_mode === "Count Only";
		const maximum = (item) => (template.calculation_method === "Sum" ? item.maximum_score : 100);
		const blank = () => Object.fromEntries(template.items.map((item) => [item.name, ""]));
		const form = reactive({
			group: blank(),
			people: soldiers.map((row) => ({ ...row, status: row.forced_status || "Present", scores: blank() })),
			strength: prisoner ? soldiers.length + data.already_recorded.length : data.total_strength,
			absent: 0,
			excused: data.excused_count,
			search: "",
			busy: false,
			checked: false,
		});
		// Put back marks typed before a reload, matched by person (the list may have changed since).
		const unsaved = read_unsaved();
		if (unsaved && unsaved.kind === kind && JSON.stringify(unsaved.loaded) === JSON.stringify(loaded)) {
			const keep = (values) => Object.fromEntries(template.items.map((item) => [item.name, values?.[item.name] ?? ""]));
			form.group = keep(unsaved.form.group);
			let restored = 0;
			for (const person of form.people) {
				const saved = unsaved.form.people[person.name];
				if (!saved) continue;
				restored++;
				if (!person.forced_status) person.status = saved.status;
				person.scores = keep(saved.scores);
			}
			Object.assign(form, { strength: unsaved.form.strength, absent: unsaved.form.absent, excused: unsaved.form.excused });
			const gone = Object.keys(unsaved.form.people).length - restored;
			toast(gone > 0 ? `تمت استعادة الدرجات غير المحفوظة. ${gone} لم يعودوا في القائمة.` : "تمت استعادة الدرجات غير المحفوظة.");
		}
		watch(
			() => [form.group, form.people.map((person) => [person.status, person.scores]), form.strength, form.absent, form.excused],
			() => write_unsaved({
				kind,
				loaded,
				data,
				form: {
					group: form.group,
					people: Object.fromEntries(form.people.map((person) => [person.name, { status: person.status, scores: person.scores }])),
					strength: form.strength,
					absent: form.absent,
					excused: form.excused,
				},
			}),
			{ deep: true }
		);
		const bad = (value, item) => {
			const score = number_of(value);
			return value === "" || !Number.isFinite(score) || score < 0 || score > maximum(item);
		};
		const person_bad = (person) => !group && person.status === "Present" && template.items.some((item) => bad(person.scores[item.name], item));
		const done = computed(() => form.people.filter((person) => !person_bad(person)).length);
		const shown = computed(() => {
			const text = ascii_digits(form.search.trim());
			return form.people.filter((person) => `${person.label} ${person.name} ${person.sub}`.includes(text));
		});
		// Prisoners already scored today are left out of the list; the rest can still be saved.
		const blocked = (!prisoner && data.already_recorded.length) || (!count_only && !soldiers.length);
		const scores = (values) => template.items.map((item) => ({ evaluation_item: item.name, score: number_of(values[item.name]) }));
		async function save() {
			if (form.busy || blocked) return;
			form.checked = true;
			store.toast = null;
			if (form.people.some(person_bad) || (group && template.items.some((item) => bad(form.group[item.name], item)))) {
				form.search = "";
				toast("أكمل الدرجات المحددة بالأحمر قبل الحفظ.", true);
				await nextTick();
				document.querySelector("input.invalid")?.scrollIntoView({ block: "center", behavior: "smooth" });
				return;
			}
			form.busy = true;
			const person_key = prisoner ? "prisoner" : "soldier";
			const payload = {
				evaluation_template: template.name,
				category: loaded.category,
				date: loaded.date,
				...(prisoner ? { camp: loaded.camp, scope: loaded.scope, rooms: loaded.rooms } : { alsiriyas: loaded.alsiriya_names }),
				group_scores: group ? scores(form.group) : [],
				attendees: count_only
					? []
					: form.people.map((person) => ({ [person_key]: person.name, status: person.status, item_scores: group || person.status !== "Present" ? [] : scores(person.scores) })),
			};
			if (count_only) Object.assign(payload, { total_strength: number_of(form.strength), absent_count: number_of(form.absent), ...(prisoner ? {} : { excused_count: number_of(form.excused) }) });
			try {
				const result = await api(prisoner ? "jail.evaluation.save_evaluation" : "ratings.ratings.evaluation.save_evaluation", { post: { payload } });
				forget_unsaved(); // only now: a failed save keeps the copy
				draft.entry = null;
				draft.alsiriyas = [];
				draft.picked_date = false;
				if (!store.toast) toast("تم حفظ التقييم.");
				location.replace("#/record/" + encodeURIComponent(result.name));
			} catch (error) {
				toast(error.message, true);
			} finally {
				form.busy = false;
			}
		}
		const leave = () => history.back();
		return { data, loaded, prisoner, template, group, count_only, maximum, form, bad, person_bad, done, shown, blocked, save, leave, status_text, date_text, labels: store.home?.labels || {} };
	},
	template: `<header class="bar"><button class="icon" aria-label="رجوع" @click="leave"><Icon name="back"/></button><h1>{{ template.evaluation_name }}</h1></header>
	<main class="page actions">
		<p class="muted">{{ labels[loaded.category] || loaded.category }} · {{ date_text(loaded.date) }}</p>
		<p v-if="data.already_recorded.length" class="note">تم تسجيل التقييم مسبقًا لـ: {{ data.already_recorded.join("، ") }}</p>
		<p v-if="blocked && !data.already_recorded.length" class="note">{{ prisoner ? "لا يوجد سجناء من هذه الفئة لتقييمهم." : "لا يوجد أفراد من هذه الفئة في السرية المحددة." }}</p>
		<template v-if="!blocked">
			<section v-if="count_only" class="card"><h3>القوة</h3><div class="grid">
				<label class="field"><span>إجمالي القوة</span><input v-model="form.strength" inputmode="numeric"></label>
				<label class="field"><span>عدد الغائبين</span><input v-model="form.absent" inputmode="numeric"></label>
				<label v-if="!prisoner" class="field"><span>في السجن</span><input v-model="form.excused" inputmode="numeric"></label></div></section>
			<section v-if="group" class="card"><h3>درجات المجموعة</h3><div class="grid">
				<label v-for="item in template.items" :key="item.name" class="field"><span>{{ item.item_name }} <span class="num">({{ maximum(item) }})</span></span>
					<input v-model="form.group[item.name]" inputmode="decimal" :class="{ invalid: (form.checked || form.group[item.name] !== '') && bad(form.group[item.name], item) }"></label></div></section>
			<template v-if="!count_only">
				<input v-if="form.people.length > 8" v-model="form.search" type="search" placeholder="البحث بالاسم أو الرقم العسكري" aria-label="البحث عن فرد">
				<section v-for="person in shown" :key="person.name" class="card">
					<div class="row"><div class="grow"><h3>{{ person.label }}</h3><span class="muted num">{{ person.sub }}</span></div>
						<span v-if="person.forced_status" class="tag warn">{{ status_text[person.forced_status] || person.forced_status }}</span>
						<div v-else class="seg" role="group" :aria-label="'حضور ' + person.label">
							<button :class="{ on: person.status === 'Present' }" :aria-pressed="person.status === 'Present'" @click="person.status = 'Present'">حاضر</button>
							<button class="no" :class="{ on: person.status === 'Absent' }" :aria-pressed="person.status === 'Absent'" @click="person.status = 'Absent'">غائب</button></div></div>
					<div v-if="!group && person.status === 'Present'" class="grid">
						<label v-for="item in template.items" :key="item.name" class="field"><span>{{ item.item_name }} <span class="num">({{ maximum(item) }})</span></span>
							<input v-model="person.scores[item.name]" inputmode="decimal" :class="{ invalid: (form.checked || person.scores[item.name] !== '') && bad(person.scores[item.name], item) }"></label></div>
				</section>
			</template>
		</template>
	</main>
	<div class="foot"><button class="btn" :disabled="!!blocked || form.busy" @click="save">{{ form.busy ? "جارٍ الحفظ…" : group ? "حفظ التقييم" : "حفظ التقييم (" + done + "/" + form.people.length + ")" }}</button></div>`,
};

// ---------- records
const Records = {
	components: { Icon },
	setup() {
		const state = reactive({ rows: [], more: false, busy: false, loaded: false, error: "" });
		const DEFAULT_DAYS = 7;
		const filter = reactive({ open: false, days: DEFAULT_DAYS, template: "", alsiriya: "", templates: [], alsiriyas: [] });
		const periods = [[1, "اليوم"], [7, "آخر 7 أيام"], [30, "آخر 30 يوماً"], [0, "الكل"]];
		let asked = 0; // a reply to an older filter must not land in the list
		async function load(fresh) {
			if (state.busy && !fresh) return;
			const ask = ++asked;
			state.busy = true;
			state.error = "";
			if (fresh) Object.assign(state, { rows: [], more: false, loaded: false });
			try {
				const { days, template, alsiriya } = filter;
				const result = await api("ratings.ratings.mobile.get_records", { start: state.rows.length, days, template, alsiriya });
				if (ask !== asked) return;
				if (result.templates) Object.assign(filter, { templates: result.templates, alsiriyas: result.alsiriyas });
				state.rows.push(...result.records);
				state.more = result.more;
				state.loaded = true;
			} catch (error) {
				if (ask === asked) state.error = error.message;
			} finally {
				if (ask === asked) state.busy = false;
			}
		}
		onMounted(() => load(true));
		watch(() => [filter.days, filter.template, filter.alsiriya], () => load(true));
		const filtered = computed(() => filter.days !== 0 || filter.template || filter.alsiriya);
		// Changed from the defaults, for the badge on the filter button.
		const changed = computed(() => [filter.days !== DEFAULT_DAYS, filter.template, filter.alsiriya].filter(Boolean).length);
		const summary = computed(() => [
			periods.find(([days]) => days === filter.days)[1],
			filter.template || "كل التقييمات",
			filter.alsiriyas.find((row) => row.name === filter.alsiriya)?.label || "كل السرايا",
		].join(" · "));
		const reset = () => Object.assign(filter, { days: DEFAULT_DAYS, template: "", alsiriya: "" });
		return { state, filter, periods, filtered, changed, summary, reset, load, go, percent, date_text, type_text };
	},
	template: `<header class="bar"><h1>سجلاتي</h1>
		<button class="icon filter-toggle" :class="{ on: filter.open }" :aria-expanded="filter.open" aria-controls="record-filters" aria-label="الفلاتر" @click="filter.open = !filter.open">
			<Icon name="filter"/><span v-if="changed" class="filter-toggle__badge num">{{ changed }}</span></button></header>
	<main class="page">
		<button v-if="!filter.open" class="filter-summary" @click="filter.open = true"><Icon name="filter"/><span>{{ summary }}</span></button>
		<section v-else id="record-filters" class="filter-panel">
			<div><p class="filter-panel__label">الفترة</p>
				<div class="segmented" role="group" aria-label="الفترة">
					<button v-for="[days, label] in periods" :key="days" :class="{ on: filter.days === days }" :aria-pressed="filter.days === days" @click="filter.days = days">{{ label }}</button></div></div>
			<label class="field"><span>التقييم</span><select v-model="filter.template"><option value="">كل التقييمات</option>
				<option v-for="name in filter.templates" :key="name" :value="name">{{ name }}</option></select></label>
			<label v-if="filter.alsiriyas.length" class="field"><span>السرية</span><select v-model="filter.alsiriya"><option value="">كل السرايا</option>
				<option v-for="row in filter.alsiriyas" :key="row.name" :value="row.name">{{ row.label }}</option></select></label>
			<div class="filter-panel__actions">
				<button class="btn tonal" :disabled="!changed" @click="reset">إعادة ضبط</button>
				<button class="btn" @click="filter.open = false">تم</button></div>
		</section>
		<button v-for="row in state.rows" :key="row.name" class="card" @click="go('/record/' + encodeURIComponent(row.name))">
			<div class="row"><div class="grow"><h3>{{ row.evaluation_template }}</h3>
				<p class="muted">{{ date_text(row.date) }} · {{ row.category }} · {{ type_text[row.evaluation_type] }}</p>
				<p class="muted">{{ row.units.join("، ") }} · الحضور <span class="num">{{ row.present_count }}/{{ row.total_strength }}</span></p></div>
				<span v-if="row.docstatus === 2" class="tag bad">ملغى</span><span v-else class="score num">{{ percent(row.final_percentage) }}</span></div></button>
		<div v-if="state.busy" class="center"><div class="spin" role="status" aria-label="جارٍ التحميل"></div></div>
		<div v-else-if="state.error" class="center"><p>{{ state.error }}</p><button class="btn tonal" @click="load()">إعادة المحاولة</button></div>
		<button v-else-if="state.more" class="btn tonal" @click="load()">عرض المزيد</button>
		<div v-else-if="state.loaded && !state.rows.length" class="center"><p>{{ filtered ? "لا توجد تقييمات بهذه الفلاتر." : "لم تسجّل أي تقييم بعد." }}</p></div>
	</main>`,
};

const Record = {
	props: ["name"],
	components: { Icon },
	setup(props) {
		const state = reactive({ record: null, error: "" });
		onMounted(async () => {
			try {
				state.record = await api("ratings.ratings.mobile.get_record", { name: props.name });
			} catch (error) {
				state.error = error.message;
			}
		});
		return { state, go, percent, date_text, type_text, status_text };
	},
	template: `<header class="bar"><button class="icon" aria-label="رجوع" @click="go('/records')"><Icon name="back"/></button><h1>{{ state.record ? state.record.evaluation_template : "السجل" }}</h1></header>
	<main class="page">
		<p v-if="state.error" class="note error">{{ state.error }}</p>
		<div v-else-if="!state.record" class="center"><div class="spin" role="status" aria-label="جارٍ التحميل"></div></div>
		<template v-else>
			<section class="card list">
				<div><span class="muted">النتيجة</span><b class="score num">{{ percent(state.record.final_percentage) }}</b></div>
				<div v-if="state.record.cancelled"><span class="muted">الحالة</span><b class="tag bad">ملغى</b></div>
				<div><span class="muted">التاريخ</span><b>{{ date_text(state.record.date) }}</b></div>
				<div><span class="muted">النوع</span><b>{{ type_text[state.record.evaluation_type] }}</b></div>
				<div><span class="muted">الفئة</span><b>{{ state.record.category }}</b></div>
				<div><span class="muted">{{ state.record.unit_label }}</span><b>{{ state.record.units.join("، ") }}</b></div>
				<div><span class="muted">الحضور</span><b class="num">{{ state.record.present_count }}/{{ state.record.total_strength }}</b></div>
				<div v-if="state.record.absent_count"><span class="muted">الغياب</span><b class="num">{{ state.record.absent_count }}</b></div>
				<div v-if="state.record.excused_count"><span class="muted">في السجن</span><b class="num">{{ state.record.excused_count }}</b></div>
			</section>
			<section v-if="state.record.group_scores.length" class="card list"><h3>درجات المجموعة</h3>
				<div v-for="row in state.record.group_scores"><span>{{ row.item_name }}</span><b class="num">{{ row.score }}/{{ row.maximum_score }}</b></div></section>
			<section v-for="row in state.record.attendees" :key="row.person" class="card">
				<div class="row"><div class="grow"><h3>{{ row.person_name }}</h3><span class="muted num">{{ row.person }}</span></div>
					<span v-if="row.status !== 'Present'" class="tag" :class="row.status === 'Absent' ? 'bad' : 'warn'">{{ status_text[row.status] || row.status }}</span>
					<span v-else class="tag ok num">{{ row.scores.length ? percent(row.percentage) : "حاضر" }}</span></div>
				<p v-if="row.scores.length" class="muted"><span v-for="(score, index) in row.scores">{{ index ? " · " : "" }}{{ score.item_name }} <span class="num">{{ score.score }}/{{ score.maximum_score }}</span></span></p>
			</section>
		</template>
	</main>`,
};

// ---------- profile
const PasswordForm = {
	components: { PasswordField },
	// first: the first login, where the phone was just used to sign in and is not asked for again.
	props: { first: Boolean },
	emits: ["done"],
	setup(props, { emit }) {
		const form = reactive({ old: "", first: "", second: "", busy: false, error: "" });
		async function change() {
			if (form.busy) return;
			form.error = form.first !== form.second ? "كلمتا المرور الجديدتان غير متطابقتين." : "";
			if (form.error) return;
			form.busy = true;
			try {
				const post = { new_password: clean_password(form.first) };
				if (!props.first) post.old_password = clean_password(form.old);
				await api("ratings.ratings.mobile.change_password", { post });
				if (store.profile) store.profile.must_change_password = 0;
				toast("تم تغيير كلمة المرور.");
				emit("done");
			} catch (error) {
				form.error = error.message;
			} finally {
				form.busy = false;
			}
		}
		return { form, change };
	},
	template: `<form class="sheet" @submit.prevent="change"><h2>تغيير كلمة المرور</h2>
		<PasswordField v-if="!first" v-model="form.old" label="كلمة المرور الحالية" autocomplete="current-password"/>
		<PasswordField v-model="form.first" label="كلمة المرور الجديدة (8 أحرف على الأقل)" autocomplete="new-password"/>
		<PasswordField v-model="form.second" label="تأكيد كلمة المرور الجديدة" autocomplete="new-password"/>
		<p v-if="form.error" class="note error" role="alert">{{ form.error }}</p>
		<button class="btn" :disabled="form.busy">{{ form.busy ? "جارٍ الحفظ…" : "حفظ" }}</button><slot/></form>`,
};

const Profile = {
	components: { PasswordForm },
	setup() {
		const form = reactive({ open: false });
		const keys = reactive({ list: [], busy: false, error: "" });
		async function keys_do(action) {
			keys.busy = true;
			keys.error = "";
			try {
				keys.list = await action();
			} catch (error) {
				keys.error = passkey_error(error);
			} finally {
				keys.busy = false;
			}
		}
		const add_key = () => keys_do(async () => {
			const list = await passkey_add();
			toast("تمت إضافة البصمة. يمكنك الدخول بها من الآن.");
			return list;
		});
		const remove_key = (name) => confirm("حذف هذه البصمة من حسابك؟") && keys_do(() => api(PASSKEY + "remove_passkey", { post: { name } }));
		if (can_passkey) keys_do(() => api(PASSKEY + "get_passkeys"));
		return { store, form, keys, add_key, remove_key, can_passkey, sign_out, is_installed: installed() };
	},
	template: `<header class="bar"><h1>حسابي</h1></header>
	<main class="page">
		<div class="center" style="padding:8px"><div class="avatar"><img class="avatar__emblem" src="/assets/ratings/brand/brigade-emblem.svg" alt="">
			<div class="avatar__inner"><img v-if="store.profile.photo" :src="store.profile.photo" alt=""><span v-else>{{ store.profile.instructor_name.slice(0, 1) }}</span></div></div>
			<h2>{{ store.profile.instructor_name }}</h2></div>
		<section class="card list">
			<div><span class="muted">الرقم العسكري</span><b class="num">{{ store.profile.name }}</b></div>
			<div><span class="muted">المعسكر</span><b>{{ store.profile.camp }}</b></div>
			<div><span class="muted">الفئات</span><b>{{ store.profile.categories.join("، ") }}</b></div>
			<div v-if="store.profile.phone"><span class="muted">رقم الهاتف</span><b class="num" dir="ltr">{{ store.profile.phone }}</b></div>
			<div v-if="store.profile.blood_group"><span class="muted">فصيلة الدم</span><b class="num" dir="ltr">{{ store.profile.blood_group }}</b></div>
		</section>
		<section v-if="can_passkey" class="card list">
			<div><b>الدخول بالبصمة</b></div>
			<div v-for="key in keys.list" :key="key.name"><span>{{ key.device_name }} <span class="muted num">{{ key.creation.slice(0, 10) }}</span></span>
				<button class="btn text" style="width:auto;min-height:40px" :disabled="keys.busy" @click="remove_key(key.name)">حذف</button></div>
			<p v-if="!keys.list.length" class="muted">لم تُضف بصمة بعد.</p>
			<p v-if="keys.error" class="note error" role="alert">{{ keys.error }}</p>
		</section>
		<button v-if="can_passkey" class="btn tonal" :disabled="keys.busy" @click="add_key">إضافة بصمة لهذا الجهاز</button>
		<button class="btn tonal" @click="form.open = true">تغيير كلمة المرور</button>
		<button v-if="!is_installed" class="btn tonal" @click="store.install = true">تثبيت التطبيق</button>
		<button class="btn danger" @click="sign_out">تسجيل الخروج</button>
	</main>
	<div v-if="form.open" class="scrim" @click.self="form.open = false" @keydown.esc="form.open = false">
		<PasswordForm role="dialog" aria-modal="true" aria-label="تغيير كلمة المرور" @done="form.open = false">
			<button type="button" class="btn text" @click="form.open = false">إلغاء</button></PasswordForm></div>`,
};

// ---------- install guide
const InstallGuide = {
	components: { Icon },
	setup() {
		const link = location.origin + "/instructor-app";
		async function copy() {
			try {
				await navigator.clipboard.writeText(link);
				toast("تم نسخ الرابط.");
			} catch {
				prompt("انسخ الرابط:", link);
			}
		}
		const close = () => (store.install = false);
		return { store, platform, can_install, install, copy, close, link };
	},
	template: `<div class="scrim" @click.self="close" @keydown.esc="close"><div class="sheet install" role="dialog" aria-modal="true" aria-label="تثبيت التطبيق">
		<img src="/assets/ratings/mobile/icon-192.png" alt="" class="install__icon"><h2>ثبّت التطبيق على هاتفك</h2>
		<p class="muted">يفتح من الشاشة الرئيسية كتطبيق مستقل، ويحفظ عملك على الهاتف، ويتحدّث تلقائيًا.</p>
		<template v-if="can_install">
			<button class="btn" @click="install"><Icon name="download"/>تثبيت التطبيق</button>
		</template>
		<ol v-else-if="platform === 'ios'" class="steps">
			<li><i><Icon name="share"/></i><span>اضغط زر <b>المشاركة</b><small>أسفل الشاشة في Safari، أو بجانب شريط العنوان</small></span></li>
			<li><i><Icon name="add_home"/></i><span>مرّر للأسفل واختر <b>«إضافة إلى الشاشة الرئيسية»</b></span></li>
			<li><i><Icon name="evaluate"/></i><span>اضغط <b>«إضافة»</b> في أعلى الشاشة<small>ثم افتح التطبيق من أيقونته على الشاشة الرئيسية</small></span></li>
		</ol>
		<template v-else-if="platform === 'in-app'">
			<p class="note">هذا المتصفح داخل تطبيق آخر ولا يسمح بالتثبيت. افتح الرابط في <b>Safari</b> على الآيفون أو <b>Chrome</b> على الأندرويد.</p>
			<p class="install__link num" dir="ltr">{{ link }}</p>
			<button class="btn tonal" @click="copy">نسخ الرابط</button>
		</template>
		<ol v-else class="steps">
			<li><i><Icon name="dots"/></i><span>اضغط زر <b>القائمة ⋮</b> في المتصفح</span></li>
			<li><i><Icon name="download"/></i><span>اختر <b>«تثبيت التطبيق»</b> أو <b>«إضافة إلى الشاشة الرئيسية»</b></span></li>
			<li><i><Icon name="evaluate"/></i><span>اضغط <b>«تثبيت»</b> للتأكيد</span></li>
		</ol>
		<button class="btn text" @click="close">لاحقًا</button></div></div>`,
};

// ---------- shell
const App = {
	components: { Login, PasswordForm, Evaluate, Entry, Records, Record, Profile, Icon, InstallGuide },
	setup() {
		const path = ref(location.hash.slice(1));
		addEventListener("hashchange", () => {
			path.value = location.hash.slice(1);
			scrollTo(0, 0);
		});
		const route = computed(() => {
			const [, view, name] = path.value.split("/");
			if (view === "entry" && !draft.entry) return { view: "evaluate" };
			return { view: ["evaluate", "entry", "records", "record", "profile"].includes(view) ? view : "evaluate", name: name && decodeURIComponent(name) };
		});
		async function begin() {
			store.offline = false;
			store.ready = false;
			try {
				await load_session();
			} catch {
				store.offline = true;
			}
			store.ready = true;
		}
		begin();
		// Nothing of one account may stay for the next.
		watch(() => store.profile?.name, () => Object.assign(draft, { kind: "", template: "", category: "", alsiriyas: [], camp: "", scope: "Full Jail", rooms: [], date: "", picked_date: false, entry: null }));
		const tabs = [["evaluate", "التقييم"], ["records", "سجلاتي"], ["profile", "حسابي"]];
		const tab = computed(() => (route.value.view === "record" ? "records" : route.value.view));
		async function keep_phone() {
			try {
				await api("ratings.ratings.mobile.keep_phone_password", { post: {} });
				store.profile.must_change_password = 0;
				offer_install_once();
			} catch (error) {
				toast(error.message, true);
			}
		}
		return { store, route, tab, tabs, go, begin, sign_out, keep_phone, offer_install_once, can_install, install, is_ios };
	},
	template: `
	<div v-if="!store.ready" class="center" style="min-height:100dvh"><div class="spin" role="status" aria-label="جارٍ التحميل"></div></div>
	<div v-else-if="store.offline" class="center" style="min-height:100dvh"><h2>لا يوجد اتصال</h2><p class="muted">تحقق من الشبكة ثم أعد المحاولة.</p><button class="btn" @click="begin">إعادة المحاولة</button></div>
	<div v-else-if="store.stranger" class="center" style="min-height:100dvh"><h2>لا يمكن لهذا الحساب استخدام التطبيق</h2><button class="btn" @click="sign_out">تسجيل الخروج</button></div>
	<Login v-else-if="!store.profile"/>
	<div v-else-if="store.profile.must_change_password" class="login"><header class="hero"><img src="/assets/ratings/brand/brigade-emblem.svg" alt="شعار اللواء 444 قتال"><b>شعبة التوجيه المعنوي</b></header><PasswordForm first @done="offer_install_once">
		<p class="muted">اختر كلمة مرور خاصة بك، أو أبقِ رقم هاتفك كلمةً للمرور.</p>
		<button type="button" class="btn tonal" @click="keep_phone">الإبقاء على رقم الهاتف ككلمة مرور</button>
		<button type="button" class="btn text" @click="sign_out">تسجيل الخروج</button></PasswordForm></div>
	<template v-else>
		<Evaluate v-if="route.view === 'evaluate'"/><Entry v-else-if="route.view === 'entry'"/><Records v-else-if="route.view === 'records'"/>
		<Record v-else-if="route.view === 'record'" :name="route.name" :key="route.name"/><Profile v-else/>
		<nav v-if="route.view !== 'entry'" class="nav" aria-label="التنقل">
			<button v-for="[name, label] in tabs" :key="name" :class="{ on: tab === name }" :aria-current="tab === name ? 'page' : null" @click="go('/' + name)"><i><Icon :name="name"/></i>{{ label }}</button></nav>
		<InstallGuide v-if="store.install"/>
	</template>
	<div v-if="store.toast" class="toast" :class="{ error: store.toast.error }" role="status" @click="store.toast = null">{{ store.toast.text }}</div>`,
};

if ("serviceWorker" in navigator) navigator.serviceWorker.register("/instructor-sw.js", { scope: "/instructor-app" }).catch(() => {});
createApp(App).mount("#app");
