#!/usr/bin/env python3
"""Rebuilds a public list of nurse jobs from the file NursingJobs.Now publishes: README.md, one page per state, per
start, employer and license requirement, and the same rows as data. Standard library only.

    LIST=externships python3 update.py     jobs for nursing students (externs, interns, student nurses)
    LIST=residencies python3 update.py     jobs for new graduates (new grad RN and GN jobs, nurse residencies)

Which jobs are on the list, the start a title names, the wage a posting states and every address come from that file
(https://nursingjobs.now/new-grad-nurse-jobs.json). This script only lays them out, and it writes nothing when the
file looks broken, so the last good list stays.
"""
import datetime as dt
import json
import os
import re
import sys
import urllib.request
from urllib.parse import urlencode

SOURCE = os.environ.get("SOURCE", "https://nursingjobs.now/new-grad-nurse-jobs.json")
SITE = "https://nursingjobs.now"
OWNER = "founden-bot"
OUTAGE_LIST = f"https://github.com/{OWNER}/icims-outage-hospitals"
LAWS = f"https://raw.githubusercontent.com/{OWNER}/us-nurse-contract-laws/main/laws.json"
ROOT = os.environ.get("ROOT", os.path.dirname(os.path.abspath(__file__)))

FEWEST = 100        # fewer rows than this is a broken file, not a list
DATES_SHOWN = 12    # the README holds the nearest application dates; application-dates.md holds every one
README_CHARS = 90_000   # an AI assistant reads a page's first 100,000 characters and no more; the state pages hold every row
README_PER_EMPLOYER = 5  # and the front page's newest jobs are not one hospital's
GROUP_MIN = 5       # an employer or a start has its own page from this many jobs
CITY_MIN = 3        # and a city, which people ask for by name
YEAR_MIN = 3        # and a class year, which a student asks for first

LISTS = {
    "externships": {
        "repo": "Summer-2027-Nurse-Externships",
        "rows": "students",
        "count": "student_jobs",
        "tag": "utm_source=github&utm_medium=nurse-externship-list",
        "title": "Nurse Externships and Student Nurse Jobs, Summer 2027",
        "what": "nurse extern, nurse intern and student nurse jobs",
        "group": "Nurse externships and student nurse jobs",
        "area": "Nurse externships and student nurse jobs",
        "page": "/nurse-externship-programs",
        "dates": "/nurse-externship-deadlines",
        "calendar": "/api/nurse-residencies/dates.ics?kind=externship",
        "dates_title": "Nurse Externship Application Dates for Summer 2027",
        "intro": "Paid jobs for nursing students at US hospitals: nurse externships, nurse internships and student nurse "
                 "positions. You work on a hospital unit beside a registered nurse, most often in the summer before your last year.",
        "before": "Read the job page before you apply: which clinical courses you must have finished, whether you need a CNA "
                  "certificate or a CPR card, and the date the program starts.",
        "guides": [
            ("Nurse externship programs, hospital by hospital", "/nurse-externship-programs"),
            ("Hospitals that help pay for nursing school", "/tuition-reimbursement-and-student-loan-help"),
            ("Hospitals hiring nursing assistants, a common first job in nursing school", "/hospitals-hiring-cnas"),
            ("Free NCLEX-RN practice questions with sourced answers", "/nclex-practice-questions"),
            ("216 dosage calculation practice problems, solved step by step", "/dosage-calculation-practice"),
            ("Nursing note examples for clinical paperwork, with blank versions", "/nursing-note-examples"),
        ],
        "other": ("residencies", "Graduating in 2027? New grad RN jobs and nurse residencies have their own list"),
    },
    "residencies": {
        "repo": "2027-New-Grad-Nurse-Jobs",
        "rows": "new_graduates",
        "count": "new_graduate_jobs",
        "tag": "utm_source=github&utm_medium=new-grad-nurse-list",
        "title": "New Grad Nurse Jobs and Nurse Residencies, 2027",
        "what": "new grad nurse jobs and nurse residencies",
        "group": "New grad nurse jobs and residencies",
        "area": "New grad RN jobs and nurse residencies",
        "page": "/new-grad-nurse-jobs",
        "dates": "/nurse-residency-deadlines",
        "calendar": "/api/nurse-residencies/dates.ics",
        "dates_title": "Nurse Residency Application Dates 2027",
        "intro": "Jobs for new nurses at US hospitals include nurse residencies, new grad RN jobs and graduate nurse (GN) jobs. "
                 "A residency is a normal paid nursing job whose first six to twelve months include classes and a preceptor.",
        "before": "Read the job page before you apply: by when you must hold your license, whether the hospital asks for a BSN, "
                  "and which start date the posting is for.",
        "guides": [
            ("Nurse residency programs, hospital by hospital", "/nurse-residency-programs"),
            ("Compare 2027 new-grad sign-on bonuses & hospital clawbacks", "/sign-on-bonus-comparison?track=new-grad-rn"),
            ("New grad jobs that take an associate degree (ADN)", "/adn-new-grad-nurse-jobs"),
            ("Nurse interview questions, with answers", "/nurse-interview-questions"),
            ("Free NCLEX-RN practice questions with sourced answers", "/nclex-practice-questions"),
            ("What the NCLEX and a license cost in each state", "/nclex-cost"),
            ("Nursing note examples by situation, with blank versions", "/nursing-note-examples"),
        ],
        "other": ("externships", "Still in nursing school? Externships and student nurse jobs have their own list"),
    },
}


def text(value):
    """A title or a name as one plain table cell: no table, link, emphasis or template marks of its own."""
    value = re.sub(r"\s+", " ", str(value or "")).strip()
    value = value.replace("|", "/").replace("[", "(").replace("]", ")").replace("{", "(").replace("}", ")")
    value = value.replace("<", "").replace(">", "").replace("`", "'")
    return re.sub(r"([*_~#\\])", r"\\\1", value)


def day(iso, year=False):
    d = dt.date.fromisoformat(iso)
    # A job that has been up for most of a year says which year it went up in.
    year = year or (dt.date.today() - d).days > 300
    return f"{d.strftime('%b')} {d.day}{', ' + str(d.year) if year else ''}"


def money(n):
    return f"${n:,.0f}" if float(n).is_integer() else f"${n:,.2f}"


def pay(job):
    terms = job.get("graduate_pay")
    p = job.get("pay")
    parts = []
    if p:
        rate = f"{money(p['low'])}/hr" if p["low"] == p["high"] else f"{money(p['low'])} to {money(p['high'])}/hr"
        parts.append(f"Posted pay {rate}" if terms else rate)
    if terms:
        if terms.get("minimum"):
            parts.append(f"{text(terms['minimum'])} minimum hiring rate")
        parts.append(f"{text(terms['incentive'])} new grad incentive ({text(terms['condition'])})")
    return ". ".join(parts)


def where(job, state=None, city=None):
    # State and city pages use the same structured towns that admitted the
    # opening. The first location on a multistate posting can be elsewhere.
    if city and state:
        return text(f"{city}, {state}")
    towns = dict.fromkeys(f"{t['name']}, {t['state']}" for t in job.get("towns", [])
                          if not state or t["state"] == state)
    if towns:
        # A campus name alone does not tell a nurse which city to choose.
        # Preserve every location for exact city filtering, even on national lists.
        if not state:
            named = {t["state"] for t in job["towns"]}
            towns.update(dict.fromkeys(code for code in job["states"] if code not in named))
        return text("; ".join(towns))
    if state and len(job["states"]) > 1:
        return text(state)
    places = job.get("places") or []
    if not places:
        return ", ".join(job.get("states") or [])
    more = len(places) - 1
    label = text(places[0]) + (f" and {more} more place{'s' if more > 1 else ''}" if more else "")
    codes = job.get("states") or []
    if len(codes) == 1 and not (label == codes[0] or label.endswith(", " + codes[0])):
        return f"{label}, {codes[0]}"
    return label


def names(items, n):
    return ", ".join(items[:n]) + (" and others" if len(items) > n else "")


def slug(label):
    return re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-")


def first_rn_link(current, source, code=None, city=None):
    """The website selects a town only if it still has jobs, otherwise the whole state.
    Never promise a local opening or transfer the graduate pay campaign to a student."""
    local = current.get(code)
    base, _, anchor = (local or "/new-grad-nurse-jobs#applications").partition("#")
    content = "-".join(part for part in (source, slug(city) if city else None, code) if part)
    params = {"utm_campaign": "student-to-rn", "utm_content": content}
    if local and city:
        params["firstPlace"] = f"{city}, {code}"
    return f"{base}{'&' if '?' in base else '?'}{urlencode(params)}#{anchor}"


def states_with_contract_law():
    """The states whose own rules on money back our open table holds; none when it cannot be read, so the list still goes out."""
    try:
        with urllib.request.urlopen(LAWS, timeout=30) as r:
            return {law["state_code"] for law in json.load(r)["laws"]} - {"US"}
    except (OSError, ValueError, KeyError) as e:
        print("contract laws not read:", e)
        return set()


# Where the email form stands on a page of the site (apps/app/src/components/EmailJump.tsx): a link that offers the dates
# by email lands on it, not five phone screens above it.
EMAIL_FORM = "#program-alert"

# Who already has a license is served by the lists of their own work (jobs.py): this page only says which one is whose.
OPENINGS = "licensed-nurse-jobs.md"
LICENSED = [
    ("Registered nurses (RN)", "Registered-Nurse-Jobs-2027", "by state and by specialty", "/occupations/registered-nurse"),
    ("Nurse practitioners (NP)", "Nurse-Practitioner-Jobs-2027", "family, psychiatric, acute care and more, by state", "/occupations/nurse-practitioner"),
    ("LPNs and LVNs", "LPN-LVN-Jobs-2027", "nursing homes, clinics, hospitals and home health, by state", "/occupations/licensed-practical-nurse"),
    ("Travel nurses", "Travel-Nurse-Jobs-2027", "contracts by state, specialty, agency and start month", "/travel-healthcare-jobs"),
    ("Nursing assistants and patient care technicians", "CNA-and-Patient-Care-Tech-Jobs-2027", "hospitals, nursing homes, hospice and home care, by state", "/occupations/certified-nursing-assistant"),
    ("Nurses changing units", "RN-Specialty-Training-Programs-2027", "paid programs that train you for the operating room (Periop 101), ICU, ER and more", "/paid-training-healthcare-jobs/nurses"),
    ("People who want to become a nursing assistant", "Paid-CNA-Training-by-State-2027", "jobs that hire you and train you, with each state's hours, exam and fee", "/paid-training-healthcare-jobs/nursing-assistants"),
    ("Remote nursing jobs", "Remote-Nursing-Jobs", "case management, telephone triage, utilization review and virtual care", "/remote-healthcare-jobs"),
]


def main():
    kind = os.environ.get("LIST")
    if kind not in LISTS:
        sys.exit(f"LIST must be one of {', '.join(LISTS)}")
    me = dict(LISTS[kind])
    def link(url):
        base, _, section = (url if url.startswith("http") else SITE + url).partition("#")
        return f"{base}{'&' if '?' in base else '?'}{me['tag']}{'#' + section if section else ''}"

    def job_alert(code=None):
        # Publish only choices supported by the website serving this snapshot.
        target = (doc.get("job_alerts") or {}).get(me["rows"])
        rn = kind == "residencies"
        if target:
            title = "Get new graduate nurse jobs" if rn else "Get student nurse jobs"
        else:
            title = "Get RN jobs" if rn else "Get nursing jobs"
            target = "/job-alerts?alert=registered-nurse%2Frole" if rn else "/job-alerts"
        if code:
            title += f" in {states[code]['name']}"
            target += ("&" if "?" in target else "?") + f"state={code}"
        title += " by email"
        if rn and not (doc.get("job_alerts") or {}).get(me["rows"]):
            title += " (all experience levels)"
        target += ("&" if "?" in target else "?") + "utm_campaign=job-alerts"
        return f"[{title}]({link(target)})"

    if SOURCE.startswith("http"):
        req = urllib.request.Request(SOURCE, headers={"User-Agent": "nursingjobsnow-public-list/1.0", "Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=90) as r:
            doc = json.load(r)
    else:
        with open(SOURCE) as f:
            doc = json.load(f)
    jobs = sorted(doc[me["rows"]], key=lambda j: (j["posted"], j["employer"], j["title"]), reverse=True)
    data_file = os.path.join(ROOT, "data", "jobs.json")
    before = 0
    if os.path.exists(data_file):
        with open(data_file) as f:
            before = len(json.load(f)["jobs"])
    if len(jobs) < FEWEST or len(jobs) < before / 2:
        sys.exit(f"{len(jobs)} jobs read, {before} on the last list: keeping the last list")

    read = doc["read"]
    updated = day(read, year=True)
    states = {s["code"]: s for s in doc["states"]}
    hospitals = {e["slug"]: e for e in doc["employers"]}
    # Only current, in-state application routes from the US graduate directory.
    # This file never carries feed postings, partner URLs or a second job count.
    current = {
        row["state"]: row["url"] for row in doc.get("graduate_applications", [])
        if row["state"] in states
    }
    applications = current if kind == "residencies" else {}
    pay_links = {row["state"]: row["pay"] for row in doc.get("graduate_applications", [])
                 if row["state"] in applications and row.get("pay")}

    def compare_applications(codes, source, city=None):
        # Students on local lists may be about to graduate. Keep this path
        # separate from both the student job alert and graduate pay comparison.
        if kind == "externships":
            if source not in ("city", "state") or len(codes) != 1 or not current:
                return []
            code = codes[0]
            url = link(first_rn_link(current, source, code, city))
            if code not in current:
                return [f"**Open to relocating after graduation?** [Find first RN jobs by state]({url}) and check when you need your license.", ""]
            return [f"**Graduating soon?** [Find new grad RN jobs in {states[code]['name']}]({url}) and check when each employer requires a license.", ""]
        labels = []
        for code in sorted(set(codes).intersection(applications), key=lambda c: states[c]["name"]):
            base, _, anchor = applications[code].partition("#")
            tag = f"utm_campaign=graduate-applications&utm_content={source}"
            url = link(f"{base}{'&' if '?' in base else '?'}{tag}#{anchor}")
            labels.append(f"[{states[code]['name']}]({url})")
        if not labels:
            return []
        return ["**Compare graduate RN openings across employers by posted location** in " + ", ".join(labels) + ".", ""]

    by_state, by_hospital, by_start, by_specialty, by_city = {}, {}, {}, {}, {}
    for j in jobs:
        by_hospital.setdefault(j["employer_slug"], []).append(j)
        for code in j["states"]:
            if code in states:
                by_state.setdefault(code, []).append(j)
        if j.get("specialty"):
            by_specialty.setdefault((j["specialty"]["slug"], j["specialty"]["name"]), []).append(j)
        for town in j.get("towns") or []:
            if town["state"] in states:
                by_city.setdefault((town["name"], town["state"]), []).append(j)
        if j.get("start"):
            by_start.setdefault((j["start"]["order"], j["start"]["label"]), []).append(j)
    big = [(k, v) for k, v in sorted(by_hospital.items(), key=lambda x: (-len(x[1]), x[1][0]["employer"])) if len(v) >= GROUP_MIN]
    # New graduates ask for a unit ("new grad cardiac nurse residency"), so the units are the pages, as on the site. A salary
    # specialty keeps a page of its own only where most of its jobs name no unit (LPN, a clinic).
    units = {u["slug"]: u for u in doc.get("units") or []}
    if units:
        by_specialty = {k: v for k, v in by_specialty.items() if 2 * sum(any(u in units for u in j["units"]) for j in v) <= len(v)}
        by_specialty.update({(u["slug"], u["name"] + (" nurse" if kind == "residencies" else "")): [j for j in jobs if u["slug"] in j["units"]] for u in units.values()})

    def pay_slug(key, some):
        if key not in units:
            return key
        named = [j["specialty"]["slug"] for j in some if j.get("specialty")]
        most = max(set(named), key=named.count, default=None)
        return most if most and 2 * named.count(most) > len(some) else None

    ranked = sorted(by_state.items(), key=lambda x: (-len(x[1]), states[x[0]]["name"]))
    specialties = [(k, v) for k, v in sorted(by_specialty.items(), key=lambda x: (-len(x[1]), x[0][1])) if len(v) >= GROUP_MIN]
    cities = [(k, v) for k, v in sorted(by_city.items(), key=lambda x: (-len(x[1]), x[0])) if len(v) >= CITY_MIN]
    starts = [(label, v) for (_, label), v in sorted(by_start.items()) if len(v) >= GROUP_MIN]

    # A posting's last day to apply, where it gives one. It stands apart from the day the job went up, which an assistant took
    # for a deadline when it was the only date in the row.
    apply_by = {j["url"]: j["student"]["apply_by"] for j in jobs if (j.get("student") or {}).get("apply_by")}
    apply_by.update({j["url"]: w["closes"] for w in doc["application_dates"]["windows"] if w.get("closes") for j in w.get("jobs") or []})
    # The class years a student job is open to this season, as we read its posting (the site's lib/student-openings.ts).
    by_year = [(one, many, [j for j in jobs if one in ((j.get("student") or {}).get("class_years") or [])])
               for one, many in (("freshman", "Freshmen"), ("sophomore", "Sophomores"), ("junior", "Juniors"), ("senior", "Seniors"))]
    by_year = [(one, many, some) for one, many, some in by_year if len(some) >= YEAR_MIN]
    note = '"Posted on" is the publication date. "Apply by" is the deadline when the posting gives one.'
    down = {key for key in by_hospital if hospitals[key]["job_site_down"]}
    if down:
        note += ' Listings marked “Check availability” come from a hospital whose application site was unavailable at our last check.'

    def hospital_label(j):
        name = text(j["employer"])
        return name + (" (Check availability)" if j["employer_slug"] in down else "")

    def rows(some, state=None, city=None):
        out = ["| Employer | Job | Where | Pay in the posting | Apply by | Posted on |", "|---|---|---|---|---|---|"]
        for j in some:
            last = apply_by.get(j["url"])
            out.append(f"| {hospital_label(j)} | [{text(j['title'])}]({link(j['url'])}) | {where(j, state, city)} | {pay(j)} | {'**' + day(last) + '**' if last else ''} | {day(j['posted'])} |")
        return out

    def employers_of(some):
        count = {}
        for j in some:
            count[j["employer"]] = count.get(j["employer"], 0) + 1
        return sorted(count, key=lambda n: (-count[n], n))

    written = {}

    def page(path, title, description, lines):
        head = ["---", f"title: {json.dumps(title)}", f"description: {json.dumps(description)}", "---", "", f"# {title}", ""]
        written[path] = "\n".join(head + lines + [""])

    # Keep one hospital job per link. The general hourly range can include
    # experienced staff and is never the new graduate's minimum.
    by_pay = {}
    pay_intro = []
    if kind == "residencies":
        offers = [j for j in jobs if j.get("graduate_pay") and j["employer_slug"] not in down]
        for j in offers:
            if len(j["states"]) == 1 and j["states"][0] in states:
                by_pay.setdefault(j["states"][0], []).append(j)
        codes = sorted(by_pay, key=lambda c: (not any(j["graduate_pay"].get("minimum") for j in by_pay[c]), states[c]["name"]))
        lines = [f"Updated {updated}. [All graduate openings](README.md)", "",
                 "Compare the hiring rate separately from extra shift pay and incentives. Ask which hours qualify, when the bonus pays out and what you would owe if you leave early.", "",
                 "Only openings with terms stated for new graduates appear here. If no minimum is shown, ask the recruiter which rate applies to a new graduate.", ""]
        if by_pay:
            count = sum(map(len, by_pay.values()))
            pay_intro = [f"**[Compare new grad hiring rates, shift pay and incentives](starting-pay.md)** across {count} openings.", ""]
            lines += [" · ".join(f"[{states[c]['name']} ({len(by_pay[c])})](#{states[c]['slug']})" for c in codes), ""]
        else:
            lines += ["No current openings have confirmed graduate pay details. Check the state lists for posted hourly ranges.", ""]
        for code in codes:
            lines += [f"## {states[code]['name']}", ""]
            routes = pay_links.get(code, {})
            choices = []
            for key, label in [("minimum", "Minimum hiring rate"), ("incentive", "New grad incentive")]:
                if key in routes:
                    base, _, anchor = routes[key].partition("#")
                    url = link(f"{base}&utm_campaign=graduate-pay&utm_content={key}#{anchor}")
                    choices.append(f"[{label}]({url})")
            if choices:
                lines += ["Filter applications by " + " or ".join(choices) + ".", ""]
            for j in by_pay[code]:
                terms = j["graduate_pay"]
                url = link(j["url"]) + "&utm_campaign=graduate-pay"
                lines += [f"### [{text(j['title'])}]({url})", "", f"{hospital_label(j)} · {where(j)}", ""]
                if terms.get("minimum"):
                    lines.append(f"- Minimum hiring rate **{text(terms['minimum'])}**")
                if terms.get("differential"):
                    lines.append(f"- Shift differential · {text(terms['differential'])}")
                lines += [f"- New grad incentive **{text(terms['incentive'])}** · {text(terms['condition'])}", ""]
                if j.get("licensure"):
                    lines += [text(j["licensure"]["note"]), ""]
            lines += [f"[All graduate jobs in {states[code]['name']}](states/{states[code]['slug']}.md)", ""]
        page("starting-pay.md", "New grad RN hiring rates, shift pay and incentives",
             "Graduate nurse pay terms by opening, including shift restrictions and eligibility for hiring incentives.", lines)

    related = [f"[Working as an LPN or LVN while in school? Browse current openings]"
               f"(https://github.com/{OWNER}/LPN-LVN-Jobs-2027)"
               f" · [Jobs that train you as a nursing assistant](https://github.com/{OWNER}/Paid-CNA-Training-by-State-2027)", ""]
    if kind == "residencies":
        page(OPENINGS, "US nursing jobs by license and travel assignment", "Lists of open RN, LPN, LVN, CNA, travel and remote nursing jobs in every US state, with posted pay. Updated every day.",
             ["Each kind of work has a list of its own, read every day from the employers' own job sites, with the pay each posting states.", "",
              *[f"- **{who}:** [{repo.replace('-', ' ')}](https://github.com/{OWNER}/{repo}), {what} · [on NursingJobs.Now]({link(path)})" for who, repo, what, path in LICENSED], "",
              "Looking for your first position? [New graduate jobs and residencies](README.md)."])
        related = [f"[Already licensed? Browse RN, LPN, LVN, nurse practitioner and travel jobs]({OPENINGS})", ""]

    back = f"[All {me['what']}](../README.md)"
    # The board reads and checks each posting. A license at hire does not establish
    # whether the hospital will take an application before graduation.
    guide = doc.get("licensure") if kind == "residencies" else None
    reviewed = [j for j in jobs if j.get("licensure")] if guide else []
    by_license = []
    if guide:
        for key, label in guide["labels"].items():
            some = [j for j in reviewed if j["licensure"]["kind"] == key]
            if not some:
                continue
            filename = f"licensure/{slug(key)}.md"
            by_license.append(f"- [{text(label)}]({filename}) ({len(some)})")
            base, _, anchor = guide["url"].partition("#")
            browse = link(f"{base}?licensure={key}#{anchor}")
            count = len(employers_of(some))
            lines = [f"**{len(some)} {'opening' if len(some) == 1 else 'openings'} at {count} {'employer' if count == 1 else 'employers'}. Updated {updated}.**", "",
                     f"[Filter by state on NursingJobs.Now]({browse}) · {back}", "",
                     "Each note describes the linked posting. A deadline to get licensed does not tell you how early you can apply.", ""]
            last = None
            for j in sorted(some, key=lambda row: (row["states"], row["employer"], row["title"])):
                place = ", ".join(states.get(code, {}).get("name", code) for code in j["states"]) or "State unspecified"
                if place != last:
                    lines += ["", f"## {text(place)}", ""]
                    last = place
                site = f" · {where(j)}" if where(j) else ""
                lines += [f"- **[{text(j['title'])}]({link(j['url'])})** · {hospital_label(j)}{site}. {text(j['licensure']['note'])}"]
            page(filename, f"New grad nursing jobs: {text(label)}",
                 f"{len(some)} nursing openings with the hiring requirements from each posting, organized by state.", lines)
    if by_license:
        related = ["## Applying before graduation or the NCLEX", "",
                   f"[Compare the requirements by state]({link(guide['url'])}). Each opening appears under one requirement. Check the note for other conditions.", "",
                   *by_license, "", "## More ways to find a job", "", *related]
    at_down = sum(len(by_hospital[key]) for key in down)
    outage = [f"At our last check, {len(down)} employers with {at_down} listings had application sites affected by the iCIMS outage. "
              f"[Check the latest status and other ways to apply]({OUTAGE_LIST}).", ""] if down else []

    lawful = states_with_contract_law()
    # The cities with a page of their own on the site, by the towns their jobs are in ("TX/sugar-land").
    areas = (doc.get("areas") or {}).get(me["rows"]) or []
    area_of = {town: a for a in areas for town in a["towns"]}

    # Every window still ahead for these readers: from the hospitals' program pages, and the last day their postings state.
    dates = [w for w in doc["application_dates"]["windows"] if w["for"] == me["rows"]]
    # The site accounts for local time, posted cutoffs and multi-state programs. The job scrape day can be older.
    if any(not {"apply", "open", "states", "id"} <= w.keys() for w in dates):
        sys.exit("Calendar feed missing state or time details. Keeping the last list.")
    url_of = {e["name"]: e["url"] for e in doc["employers"]}

    # Older snapshots give the availability check on the employer only.
    availability = {e["url"]: not e["job_site_down"] for e in doc["employers"]}
    for w in dates:
        # A calendar alone cannot confirm that a hospital is accepting applications today.
        available = availability.get(w.get("url") or url_of.get(w["hospital"]))
        w["check_access"] = w.get("job_site_down", available is False or (available is None and w["open"]))
        if w["check_access"] and "job_site_down" not in w:
            span = " to ".join(day(d, year=True) for d in dict.fromkeys((w["opens"], w["closes"])) if d)
            label = "Published deadline" if not w["opens"] else "Scheduled for"
            w["apply"] = f"{label} {span}. Check application availability"

    def page_of(w):
        if w["check_access"]:
            return w.get("url") or url_of.get(w["hospital"]) or f"{me['dates']}#{w['id']}"
        some = w.get("jobs") or []
        return some[0]["url"] if len(some) == 1 else w.get("url") or url_of.get(w["hospital"]) or f"{me['dates']}#{w['id']}"

    def place_of(w):
        return f", {text(w['place'])}" if w.get("place") else ""

    def dates_in(code):
        return f"{me['dates']}?state={code}"

    def local_dates(code, name):
        selected = [w for w in dates if code in w["states"]]
        if not selected:
            return []
        page_url = dates_in(code)
        calendar = me["calendar"] + ("&" if "?" in me["calendar"] else "?") + f"state={code}"
        lines = [f"## When to apply in {name}", "",
                 f"[{name} deadlines]({link(page_url)}) · [Get {name} dates by email]({link(page_url + EMAIL_FORM)}) · [Save {name} dates to your calendar]({link(calendar)})", ""]
        for w in selected:
            start = f" Starts {text(w['start'])}." if w.get("start") else ""
            url = link(page_url + "#" + w["id"])
            lines.append(f"- **[{text(w['hospital'])}]({url})**{place_of(w)}. {text(w['apply'])}.{start}")
        return lines + ["", "## Jobs", ""]

    for code, some in ranked:
        s = states[code]
        who = employers_of(some)
        n = len(some)
        sign = [f"Before you sign: [what {s['name']} law lets an employer ask back from a nurse who leaves](https://{OWNER}.github.io/us-nurse-contract-laws/states/{s['slug']}.html).", ""] if code in lawful else []
        more = f" [{s['name']} on NursingJobs.Now]({link(s['url'])}) has the same jobs with pay and filters." if s["url"] else ""
        near = [a for a in areas if any(town.startswith(code + "/") for town in a["towns"])]
        near = ["**City by city, with the hospitals, units and pay side by side:** " + ", ".join(f"[{a['name']}]({link(a['url'])})" for a in near) + ".", ""] if near else []
        local_licenses = []
        if guide and any(j.get("licensure") for j in some):
            base, _, anchor = guide["url"].partition("#")
            compare = link(f"{base}?gradState={code}#{anchor}")
            local_licenses = [f"[When {s['name']} employers require a license and who can apply before the NCLEX]({compare})", ""]
        page(f"states/{s['slug']}.md", f"{me['group']} in {s['name']} (2027)",
             f"{n} {me['what']} in {s['name']}, at {names(who, 3)}. Updated every day.",
             [f"**{n} listings at {len(who)} employer{'s' if len(who) != 1 else ''}, newest first. Updated {updated}.**", "",
              f"Read from the hospitals' own job sites.{'' if code in applications else more}", "",
              *([f"[Compare new grad pay and incentives in {s['name']}](../starting-pay.md#{s['slug']})", ""] if code in by_pay else []),
              *compare_applications([code], "state"), job_alert(code), "", *local_licenses, *near, *local_dates(code, s["name"]), note, "", *sign, f"{back} · [Other states](../README.md#by-state)", ""] + rows(some, code))
    for key, some in big:
        name = some[0]["employer"]
        # Also include states with a published residency application window
        # for this exact program, even between postings.
        local = {c for j in some for c in j["states"]}
        local.update(c for w in dates if w.get("url") and w["url"] == hospitals[key]["url"] for c in w["states"])
        n = len(some)
        page(f"employers/{key}.md", f"{name}: {me['what']} (2027)",
             f"{n} {me['what']} at {name}. Updated every day.",
             [f"**{n} listings, newest first. Updated {updated}.**", "",
              f"Read from its own job site. [{text(name)} on NursingJobs.Now]({link(hospitals[key]['url'])}).", "",
              *([f"We could not confirm that {name} is taking applications through its site. These are its last listed jobs. [Check current options]({OUTAGE_LIST}).", ""] if key in down else []),
              *compare_applications(local, "hospital"),
              note, "", f"{back} · [Other employers](../README.md#by-employer)", ""] + rows(some))
    for (city, code), some in cities:
        who = employers_of(some)
        a = area_of.get(f"{code}/{next(t['slug'] for t in some[0]['towns'] if (t['name'], t['state']) == (city, code))}")
        whole = [f"**[{me['area']} in the {a['name']} area]({link(a['url'])})** on NursingJobs.Now: {a['employers']} employers side by side, with their units, start dates and pay.", ""] if a else []
        page(f"cities/{slug(city)}-{code.lower()}.md", f"{me['group']} in {city}, {code} (2027)",
             f"{len(some)} {me['what']} in {city}, {states[code]['name']}, at {names(who, 3)}. Updated every day.",
             [f"**{len(some)} listings at {len(who)} employer{'s' if len(who) != 1 else ''}, newest first. Updated {updated}.**", "", *whole, note, "",
              *compare_applications([code], "city", city), job_alert(code), "", f"{back} · [All of {states[code]['name']}](../states/{states[code]['slug']}.md) · [Other cities](../README.md#by-city)", ""] + rows(some, code, city))
    for (key, name), some in specialties:
        who = employers_of(some)
        u = units.get(key)
        after = "" if kind == "residencies" else "Where you could work next: "
        whole = [f"{after}**[New grad {u['name']} nurse jobs and residencies]({link(u['url'])})** on NursingJobs.Now: {u['employers']} employers side by side, with their pay, start dates and states.", ""] if u else []
        paid = pay_slug(key, some)
        pay_page = [f"[{name[0].upper() + name[1:]} pay, state by state]({link('/salaries/' + paid)})", ""] if paid else []
        n, titled = len(some), re.sub(r"(?<![A-Za-z])(?!and |of )[a-z]", lambda m: m.group().upper(), name)
        page(f"specialties/{key}.md", f"New Grad {titled} Jobs and Residencies (2027)" if kind == "residencies" else f"{me['group']}: {name} (2027)",
             f"{n} {me['what']} {'for a new ' + name if kind == 'residencies' else 'whose title names ' + name}, at {names(who, 3)}. Updated every day.",
             [f"**{n} listings at {len(who)} employer{'s' if len(who) != 1 else ''} in {len({c for j in some for c in j['states']})} states, newest first. Updated {updated}.**", "",
              ("Only jobs whose title names the unit or the license are here. Many hospitals hire new nurses into one residency and place them on a unit later" if kind == "residencies"
               else "Only jobs whose title names the unit are here. Many hospitals hire a student first and choose the unit later") + ", so read [your state](../README.md#by-state) too.", "",
              *whole, note, "", *pay_page,
              f"{back} · [Other specialties](../README.md#by-specialty)", ""] + rows(some))
    for label, some in starts:
        who = employers_of(some)
        start_page = (doc.get("start_pages") or {}).get(label) if kind == "residencies" else None
        whole = [f"**[{label} nurse residency programs, hospital by hospital]({link(start_page)})** on NursingJobs.Now, with units, pay and states.", ""] if start_page else []
        page(f"starts/{slug(label)}.md", f"{me['group']} starting {label}",
             f"{len(some)} {me['what']} whose title names {label}, at {names(who, 3)}. Updated every day.",
             [f"**{len(some)} listings at {len(who)} employer{'s' if len(who) != 1 else ''}, newest first. Updated {updated}.**", "",
              *whole, "Only jobs whose title names this start are here. Many postings leave the date out of the title.", "", note, "", f"{back} · [Other start dates](../README.md#by-start-date)", ""] + rows(some))

    def said(j):
        """One job for a student deciding whether to open it: who it takes, when it runs, by when, as its posting says."""
        s, last = j["student"], apply_by.get(j["url"])
        facts = [s["who_can_apply"], s["runs"] and (s["runs"] if s["runs"].startswith(("Starts", "Until")) else f"Runs {s['runs']}"), pay(j)]
        due = f" **Apply by {day(last, year=True)}.**" if last else ""
        return f"- **[{text(j['title'])}]({link(j['url'])})**, {hospital_label(j)}, {where(j)}.{due} " + " ".join(f"{text(f).rstrip('.')}." for f in facts if f)

    for one, many, some in by_year:
        # A last day comes first, then one job of each hospital before anyone's second, so forty openings of one hospital hide nobody.
        some = sorted(some, key=lambda j: apply_by.get(j["url"]) or "9999")
        nth, seen_at = {}, {}
        for j in some:
            nth[j["url"]] = seen_at[j["employer_slug"]] = seen_at.get(j["employer_slug"], 0) + 1
        some.sort(key=lambda j: (not apply_by.get(j["url"]), nth[j["url"]] if not apply_by.get(j["url"]) else 0))
        who = employers_of(some)
        dated = sum(1 for j in some if apply_by.get(j["url"]))
        page(f"class-year/{many.lower()}.md", f"Nurse externships and student nurse jobs for {many.lower()} (2027)",
             f"{len(some)} nurse externships and student nurse jobs that take nursing {many.lower()}, at {names(who, 3)}: who can apply, dates and pay.",
             [f"**{len(some)} listings at {len(who)} employer{'s' if len(who) != 1 else ''}. Updated {updated}.**", "",
              f"Your class year now, in the 2026-27 school year. Hospitals say it in many ways (\"completed two clinical semesters\", \"graduating in May 2028\"), so we read each posting whole and put it under the years it leaves open. "
              f"{'The ones with a last day to apply come first. ' if dated else ''}Read the posting before you count on it.", "",
              *([f"**Finishing your last clinical rotation?** [Find first RN jobs by state]({link(first_rn_link(current, 'seniors'))}) and check when you need your license.", ""]
                if kind == "externships" and one == "senior" and current else []),
              f"[The same jobs by class year on NursingJobs.Now]({link('/nurse-externship-programs#your-year')})", "",
              f"{back} · [Other class years](../README.md#by-class-year)", ""] + [said(j) for j in some])

    if dates:
        months = {}
        for w in dates:
            group = ("Check application availability" if w["check_access"] else
                     "Open now" if w["open"] else dt.date.fromisoformat(w["opens"]).strftime("Opening in %B %Y"))
            months.setdefault(group, []).append(w)
        often = [w["hospital"] for w in dates]
        lines = [f"**{len(dates)} application windows at {len({w['hospital'] for w in dates})} hospitals and health systems, the first and last day to apply. "
                 f"Read on their own program pages and postings, last checked {day(doc['application_dates']['checked'], year=True)}.**", "",
                 "Check the hospital’s page before applying. Some programs close early once they have enough applicants.", "",
                 f"[Add these dates to your calendar]({link(me['calendar'])}) · [The same dates on NursingJobs.Now]({link(me['dates'])}) · [All {me['what']}](README.md)", "",
                 f"[Get upcoming deadlines by email]({link(me['dates'] + EMAIL_FORM)}) for free. Each update covers the next seven days or the next available dates.", "",
                 f"Dates that hospitals publish later come into your calendar by themselves if you subscribe instead: give your calendar app this address (in Google Calendar, Other calendars, From URL): `{SITE}{me['calendar']}`", ""]
        # Include every state with dates, even before there is an open job there.
        places = sorted({code for w in dates for code in w["states"]})
        if places:
            lines += ["## Dates, calendars and email alerts by state", "",
                      " · ".join(f"[{states.get(code, {}).get('name', code)}]({link(dates_in(code))})" for code in places), ""]
        for month, some in months.items():
            lines += [f"## {month}", ""]
            for w in some:
                begins = f" Starts {text(w['start'])}." if w.get("start") else ""
                words = text(w["apply"]).rstrip(".")
                lines.append(f"- **[{text(w['hospital'])}]({link(page_of(w))})**{place_of(w)}: {words}.{begins} {text(w['note'])}")
            lines.append("")
        page("application-dates.md", me["dates_title"],
             f"When {names(sorted(set(often), key=lambda n: (-often.count(n), n)), 3)} take applications: {len(dates)} windows with first day, last day and start date.", lines)
    else:
        page("application-dates.md", me["dates_title"], "Upcoming hospital application dates.", [
            "No upcoming application dates are published yet.", "",
            f"[Get dates by email]({link(me['dates'] + EMAIL_FORM)}) · [Browse open jobs](README.md)", "",
        ])

    # A residency can open, close and start on three different days. Lead with
    # the last day to apply, including short windows that have yet to open.
    soon = []
    if kind == "residencies" and dates:
        checked = doc["application_dates"]["checked"]
        through = (dt.date.fromisoformat(checked) + dt.timedelta(days=15)).isoformat()
        due = sorted((w for w in dates if not w["check_access"] and checked <= (w.get("closes") or "") <= through),
                     key=lambda w: (w["closes"], w["hospital"], w["id"]))
        if due:
            soon = [f"## Residency deadlines through {day(through, year=True)}", "",
                    f"Checked {day(checked, year=True)}. These are application deadlines. Some hospitals open applications for only a few days.", ""]
            for w in due:
                target = page_of(w)
                base, _, anchor = target.partition("#")
                tagged = base + ("&" if "?" in base else "?") + "utm_campaign=residency-deadlines"
                href = link(tagged + ("#" + anchor if anchor else ""))
                dates_text = text(w["apply"])
                location = place_of(w) or (", " + ", ".join(w["states"]) if w["states"] else "")
                soon.append(f"- **[{text(w['hospital'])}]({href})**{location}. {dates_text}.")
            soon += ["", f"[All application windows](application-dates.md) · [Get these dates by email]({link(me['dates'] + EMAIL_FORM)}) · "
                     f"[Add dates to your calendar]({link(me['calendar'])})", ""]

    other_kind, other_words = me["other"]
    other = LISTS[other_kind]
    with_pay = sum(1 for j in jobs if j.get("pay") or (j.get("graduate_pay") or {}).get("minimum"))
    readme = [
        f"# {me['title']}", "", me["intro"], "",
        f"**{len(jobs):,} listings at {len(by_hospital)} hospitals and care companies in {len(by_state)} states. Updated {updated}.**", "",
        f"[NursingJobs.Now]({link(me['page'])}) reads the hospitals' own job sites every night and this list updates twice a day. A job is "
        f"added when the hospital posts it and taken off when the hospital takes it down. {with_pay:,} listings state an hourly rate or hiring minimum.", "",
        *pay_intro,
        f"> {note}", "", me["before"], "", *compare_applications(applications, "overview"), *soon, *outage, *related,
        f"- {other_words}: [{other['title']}](https://github.com/{OWNER}/{other['repo']})",
        *([f"- When hospitals take applications: [{me['dates_title']}](application-dates.md), {len(dates)} windows"] if dates else []),
        f"- Meet the people who hire: [Nurse hiring events and job fairs](https://github.com/{OWNER}/Nurse-Hiring-Events), the days hospitals interview nurses, in person and online",
        f"- {job_alert()}",
        f"- Practice questions with answers, as PDF, Word, Canvas, Moodle and Anki files: [dosage calculation, NCLEX-RN and CNA](https://github.com/{OWNER}/nursing-practice-questions)",
        f"- Before you sign: [what a contract can make a nurse pay back, state by state](https://github.com/{OWNER}/us-nurse-contract-laws)",
        f"- Trained outside the United States: [recruiters that sponsor you, and nurse jobs that offer a visa](https://github.com/{OWNER}/USA-Nurse-Jobs-Visa-Sponsorship)",
        "- The same list as data: [data/jobs.json](data/jobs.json), free to reuse with credit (CC BY 4.0)", "",
    ]
    if specialties:
        readme += ["## By specialty", "", ", ".join(f"[{name[0].upper() + name[1:]}](specialties/{key}.md) ({len(some)})" for (key, name), some in specialties), "",
                   "Only the jobs whose title names a unit or a license are counted here.", ""]
    if by_year:
        readme += ["## By class year", "", ", ".join(f"[{many}](class-year/{many.lower()}.md) ({len(some)})" for _, many, some in by_year), "",
                   "What each posting asks of a student, the dates it runs and its last day to apply. A job can take more than one year, and one that names none is only in the lists below.", ""]
    if starts:
        readme += ["## By start date", "", ", ".join(f"[{label}](starts/{slug(label)}.md) ({len(some)})" for label, some in starts), "",
                   "Only the jobs whose title names a start are counted here.", ""]
    readme += ["## By state", "", ", ".join(f"[{states[c]['name']}](states/{states[c]['slug']}.md) ({len(some)})" for c, some in ranked), "",
               *(["## By city", "", ", ".join(f"[{city}, {code}](cities/{slug(city)}-{code.lower()}.md) ({len(some)})" for (city, code), some in cities), ""] if cities else []),
               "## By employer", "", ", ".join(f"[{text(some[0]['employer'])}](employers/{key}.md) ({len(some)})" for key, some in big), ""]
    if dates:
        readme += ["## Application dates ahead", "", f"The nearest {DATES_SHOWN} of {len(dates)}. [Every date, with what each program asks](application-dates.md)." if len(dates) > DATES_SHOWN
                   else "[What each program asks](application-dates.md).", "", "| Hospital | Apply | Starts |", "|---|---|---|"]
        for w in dates[:DATES_SHOWN]:
            readme.append(f"| [{text(w['hospital'])}]({link(page_of(w))}){place_of(w)} | {text(w['apply'])} | {text(w['start'] or '')} |")
        readme.append("")
    readme += ["## Guides", ""] + [f"- [{label}]({link(path)})" for label, path in me["guides"]] + [""]
    foot = ["", "## Missing a hospital, or is a job closed?", "", "Write to hello@nursingjobs.now with the hospital or the job, and we look at it.", ""]
    few, seen = [], {}
    for j in jobs:
        seen[j["employer_slug"]] = seen.get(j["employer_slug"], 0) + 1
        if seen[j["employer_slug"]] <= README_PER_EMPLOYER:
            few.append(j)
    # As many of them as the page has room for.
    room = README_CHARS - len("\n".join(readme + foot)) - 400
    shown, used = [], 0
    for line, j in zip(rows(few)[2:], few):
        used += len(line) + 1
        if used > room:
            break
        shown.append(j)
    readme += [f"## {'The newest ' + str(len(shown)) if len(shown) < len(jobs) else 'All ' + str(len(jobs))} jobs", ""]
    if len(shown) < len(jobs):
        readme += [f"At most {README_PER_EMPLOYER} of one employer. The state pages above hold all {len(jobs):,}.", ""]
    readme += rows(shown) + foot
    written["README.md"] = "\n".join(readme)

    written["data/jobs.json"] = json.dumps({
        "source": "NursingJobs.Now (https://nursingjobs.now)", "license": "CC BY 4.0", "updated": read, "note": note,
        "jobs": [{"hospital": j["employer"], "job_site_down": j["employer_slug"] in down, "title": j["title"], "places": j["places"], "states": j["states"], "pay_per_hour": j["pay"], "specialty": (j.get("specialty") or {}).get("name"), "units": [units[u]["name"] for u in j.get("units") or [] if u in units],
                  "start": j["start"]["label"] if j.get("start") else None, "apply_by": apply_by.get(j["url"]),
                  **({"licensure": j["licensure"]} if j.get("licensure") else {}),
                  **({"graduate_pay": j["graduate_pay"]} if j.get("graduate_pay") else {}),
                  **({k: j["student"][k] for k in ("who_can_apply", "class_years", "runs")} if j.get("student") else {}), "posted_on": j["posted"], "url": link(j["url"])} for j in jobs],
    }, indent=1, ensure_ascii=False) + "\n"
    pages = f"https://{OWNER}.github.io/{me['repo']}/"
    written["data/pages.txt"] = "\n".join([pages] + sorted(pages + p[:-3] + ".html" for p in written if p.endswith(".md") and p != "README.md")) + "\n"

    for path, body in written.items():
        full = os.path.join(ROOT, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w") as f:
            f.write(body)
    # An employer or a start that no longer has enough jobs has no page: an old one would show closed jobs as open.
    for folder in ("states", "employers", "starts", "specialties", "cities", "class-year", "licensure"):
        full = os.path.join(ROOT, folder)
        for name in os.listdir(full) if os.path.isdir(full) else []:
            if name.endswith(".md") and f"{folder}/{name}" not in written:
                os.remove(os.path.join(full, name))
    print(f"{len(jobs)} jobs, {len(by_hospital)} employers, {len(ranked)} state pages, {len(big)} hospital pages, {len(starts)} start pages, {len(specialties)} specialty pages, {len(cities)} city pages, "
          f"{len(shown)} jobs on the front page of {len(written['README.md'])} characters")


if __name__ == "__main__":
    main()
