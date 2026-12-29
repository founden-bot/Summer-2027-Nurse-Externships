#!/usr/bin/env python3
"""Rebuilds a public list of nurse jobs from the file NursingJobs.Now publishes: README.md, one page per state, per
start and per employer, and the same rows as data. Standard library only.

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
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser

SOURCE = os.environ.get("SOURCE", "https://nursingjobs.now/new-grad-nurse-jobs.json")
SITE = "https://nursingjobs.now"
OWNER = "founden-bot"
OUTAGE_LIST = f"https://github.com/{OWNER}/icims-outage-hospitals"
LAWS = f"https://raw.githubusercontent.com/{OWNER}/us-nurse-contract-laws/main/laws.json"
ROOT = os.environ.get("ROOT", os.path.dirname(os.path.abspath(__file__)))

FEWEST = 100        # fewer rows than this is a broken file, not a list
DATES_SHOWN = 12    # the README holds the nearest application dates; application-dates.md holds every one
README_ROWS = 400   # GitHub stops drawing a README past about 500 KB; the state pages hold every row
GROUP_MIN = 5       # an employer or a start has its own page from this many jobs

LISTS = {
    "externships": {
        "repo": "Summer-2027-Nurse-Externships",
        "rows": "students",
        "count": "student_jobs",
        "tag": "utm_source=github&utm_medium=nurse-externship-list",
        "title": "Nurse Externships and Student Nurse Jobs, Summer 2027",
        "what": "nurse extern, nurse intern and student nurse jobs",
        "group": "Nurse externships and student nurse jobs",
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
        "page": "/new-grad-nurse-jobs",
        "dates": "/nurse-residency-deadlines",
        "calendar": "/api/nurse-residencies/dates.ics",
        "dates_title": "Nurse Residency Application Dates 2027",
        "intro": "Open jobs for new nurses at US hospitals: nurse residencies, new grad RN jobs and graduate nurse (GN) jobs. "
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


def apply_words(window, today):
    """When to apply, from a window whose first or last day may be missing."""
    opens, closes = window.get("opens"), window.get("closes")
    if not closes:
        return f"from {day(opens, year=True)}"
    if not opens:
        return f"by {day(closes, year=True)}"
    if opens == closes:
        return f"on {day(closes, year=True)}, that day only"
    return f"open now, until {day(closes, year=True)}" if opens <= today else f"{day(opens, year=True)} to {day(closes, year=True)}"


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
    p = job.get("pay")
    if not p:
        return ""
    return f"{money(p['low'])}/hr" if p["low"] == p["high"] else f"{money(p['low'])} to {money(p['high'])}/hr"


def where(job):
    places = job.get("places") or []
    if not places:
        return ", ".join(job.get("states") or [])
    more = len(places) - 1
    return text(places[0]) + (f" and {more} more place{'s' if more > 1 else ''}" if more else "")


def names(items, n):
    return ", ".join(items[:n]) + (" and others" if len(items) > n else "")


def slug(label):
    return re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-")


def states_with_contract_law():
    """The states whose own rules on money back our open table holds; none when it cannot be read, so the list still goes out."""
    try:
        with urllib.request.urlopen(LAWS, timeout=30) as r:
            return {law["state_code"] for law in json.load(r)["laws"]} - {"US"}
    except (OSError, ValueError, KeyError) as e:
        print("contract laws not read:", e)
        return set()


# The site's rss/jobs.xml filteredFeed owns job selection, rates and alert settings.
# This companion is separate from the jobs that explicitly accept new graduates.
OPENINGS = "licensed-nurse-jobs.md"
FEEDS = {
    "rn": ("Registered nurses", "occupation=registered-nurse"),
    "lpn": ("LPNs and LVNs", "occupation=licensed-practical-nurse"),
    "np": ("Nurse practitioners", "occupation=nurse-practitioner"),
    "travel": ("Travel nurses", "kind=nurses&list=travel"),
}


class FeedDescription(HTMLParser):
    def __init__(self, value):
        super().__init__()
        self.alert, self.rate = None, None
        self.feed(value)
        self.close()

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self.alert = dict(attrs).get("href")

    def handle_data(self, data):
        # Ignore the employer's typical band when this particular job gives no pay.
        _, marker, tail = data.partition("Posted pay: ")
        if marker:
            self.rate = text(tail.split(". Full job description")[0])


def tracked(url, expected, group, action):
    parts = urllib.parse.urlsplit(url)
    if (parts.scheme != "https" or parts.netloc != urllib.parse.urlsplit(SITE).netloc
            or not parts.path.startswith(expected) or not re.fullmatch(r"/[a-zA-Z0-9._%/-]+", parts.path)
            or ".." in parts.path or parts.fragment):
        raise ValueError(f"Unexpected {action} destination")
    params = {k: v for k, v in urllib.parse.parse_qsl(parts.query) if not k.startswith("utm_")}
    params.update(utm_source="github", utm_medium="nurse-openings",
                  utm_campaign="jobs-by-license", utm_content=f"{group}-{action}")
    return f"{SITE}{parts.path}?{urllib.parse.urlencode(params)}"


def licensed_jobs():
    entries, sections = {}, []
    for key, (label, query) in FEEDS.items():
        feed_url = f"{SITE}/rss/jobs.xml?{query}&source=github"
        request = urllib.request.Request(feed_url, headers={"User-Agent": "nursingjobsnow-public-list/1.0"})
        with urllib.request.urlopen(request, timeout=30) as response:
            channel = ET.parse(response).find("channel")
        if channel is None or not channel.findall("item"):
            raise ValueError(f"No {key} items in feed")
        hub = tracked(channel.findtext("link"), "/travel-healthcare-jobs" if key == "travel" else "/occupations/", key, "all")
        rows, alert = [], None
        for item in channel.findall("item"):
            job = tracked(item.findtext("link"), "/jobs/", key, "job")
            title = text(item.findtext("title"))
            posted = parsedate_to_datetime(item.findtext("pubDate")).date()
            description = FeedDescription(item.findtext("description"))
            if not title or not description.alert:
                raise ValueError(f"Incomplete {key} item")
            alert = tracked(description.alert, "/job-alerts", key, "alert")
            identity = urllib.parse.urlsplit(job).path
            if identity in entries:
                continue
            entries[identity] = key
            amount = f" · {description.rate}" if description.rate else ""
            rows.append(f"- [{title}]({job}){amount} · Posted {posted:%b %d, %Y}")
        sections.extend([f"## {label}", "",
                         f"[All openings]({hub}) · [Weekly email]({alert}) · [Follow by RSS]({feed_url})", "",
                         *(rows or ["All current matches also appear above."]), ""])
    now = dt.datetime.now(dt.timezone.utc).date()
    month = now.replace(day=1)
    following = (month + dt.timedelta(days=32)).replace(day=1)
    starts = []
    for m in (month, following):
        address = f"{SITE}/travel-healthcare-jobs/starting-{m:%B-%Y}".lower()
        starts.append(f"[{m:%B %Y}]({tracked(address, '/travel-healthcare-jobs/starting-', 'travel', 'start')})")
    return [f"**{len(entries)} distinct job pages** from the four NursingJobs.Now feeds, read {now:%B %d, %Y} (UTC).",
            "", "Browse by travel contract start date · " + " · ".join(starts), "",
            "The dates below are posting dates. Pay appears only when the listing gives a rate. "
            "A job in several feeds appears once. Check experience requirements before applying.", "",
            "Looking for your first position? [See new graduate jobs and residencies](README.md).", "",
            " · ".join(f"[{label}](#{slug(label)})" for label, _ in FEEDS.values()), "", *sections]


def served(path):
    try:
        with urllib.request.urlopen(urllib.request.Request(SITE + path, headers={"User-Agent": "nursingjobsnow-public-list/1.0"}), timeout=30) as r:
            return r.status == 200
    except OSError:
        return False


def main():
    kind = os.environ.get("LIST")
    if kind not in LISTS:
        sys.exit(f"LIST must be one of {', '.join(LISTS)}")
    me = dict(LISTS[kind])
    # The deadline pages are new (29 Dec 2026). A link goes to one only once the site serves it.
    if not served(me["dates"]):
        me["dates"] = {"externships": "/nurse-externship-programs", "residencies": "/nurse-residency-programs"}[kind] + "#application-dates"

    def link(url):
        base, _, section = (url if url.startswith("http") else SITE + url).partition("#")
        return f"{base}{'&' if '?' in base else '?'}{me['tag']}{'#' + section if section else ''}"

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
    by_state, by_hospital, by_start = {}, {}, {}
    for j in jobs:
        by_hospital.setdefault(j["employer_slug"], []).append(j)
        for code in j["states"]:
            if code in states:
                by_state.setdefault(code, []).append(j)
        if j.get("start"):
            by_start.setdefault((j["start"]["order"], j["start"]["label"]), []).append(j)
    big = [(k, v) for k, v in sorted(by_hospital.items(), key=lambda x: (-len(x[1]), x[1][0]["employer"])) if len(v) >= GROUP_MIN]
    ranked = sorted(by_state.items(), key=lambda x: (-len(x[1]), states[x[0]]["name"]))
    starts = [(label, v) for (_, label), v in sorted(by_start.items()) if len(v) >= GROUP_MIN]

    def rows(some):
        out = ["| Employer | Job | Where | Pay in the posting | Posted |", "|---|---|---|---|---|"]
        for j in some:
            out.append(f"| {text(j['employer'])} | [{text(j['title'])}]({link(j['url'])}) | {where(j)} | {pay(j)} | {day(j['posted'])} |")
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

    related = [f"[Working as an LPN or LVN while in school? Browse current openings]"
               f"(https://github.com/{OWNER}/{LISTS['residencies']['repo']}/blob/main/{OPENINGS}#lpns-and-lvns)", ""]
    if kind == "residencies":
        try:
            page(OPENINGS, "US nursing jobs by license and travel assignment",
                 "Recent RN, LPN, LVN, nurse practitioner and travel jobs with dates, posted pay and weekly alerts.",
                 licensed_jobs())
        except (OSError, ValueError, TypeError, ET.ParseError) as error:
            # Keep today's graduate list usable even if an independent role feed is unavailable.
            print(f"::warning::Nursing feeds unavailable: {error}", file=sys.stderr)
            page(OPENINGS, "US nursing jobs by license and travel assignment", "Nursing job feeds",
                 ["The latest openings are temporarily unavailable here. [Browse current nursing jobs](%s)." % link("/")])
        related = [f"[Already licensed? Browse RN, LPN, LVN, nurse practitioner and travel jobs]({OPENINGS})", ""]

    back = f"[All {me['what']}](../README.md)"
    down = [key for key in by_hospital if hospitals[key]["job_site_down"]]
    at_down = sum(len(by_hospital[key]) for key in down)
    outage = [f"{at_down} of these jobs are at {len(down)} employers whose own job sites are down since the iCIMS outage of December 17, 2026. "
              f"They stay here as last read, and [this list]({OUTAGE_LIST}) says how to apply meanwhile.", ""] if down else []

    lawful = states_with_contract_law()
    for code, some in ranked:
        s = states[code]
        who = employers_of(some)
        n = len(some)
        sign = [f"Before you sign: [what {s['name']} law lets an employer ask back from a nurse who leaves](https://{OWNER}.github.io/us-nurse-contract-laws/states/{s['slug']}.html).", ""] if code in lawful else []
        more = f" [{s['name']} on NursingJobs.Now]({link(s['url'])}) has the same jobs with pay and filters." if s["url"] else ""
        page(f"states/{s['slug']}.md", f"{me['group']} in {s['name']} (2027)",
             f"{n} open {me['what']} in {s['name']}, at {names(who, 3)}. Updated every day.",
             [f"**{n} open at {len(who)} employer{'s' if len(who) != 1 else ''}, newest first. Updated {updated}.**", "",
              f"Read from the hospitals' own job sites.{more}", "", *sign, f"{back} · [Other states](../README.md#by-state)", ""] + rows(some))
    for key, some in big:
        name = some[0]["employer"]
        n = len(some)
        page(f"employers/{key}.md", f"{name}: {me['what']} (2027)",
             f"{n} open {me['what']} at {name}. Updated every day.",
             [f"**{n} open, newest first. Updated {updated}.**", "",
              f"Read from its own job site. [{text(name)} on NursingJobs.Now]({link(hospitals[key]['url'])}).", "",
              *([f"Its job site is down since the iCIMS outage of December 17, 2026, so these are the jobs it last listed. [How to apply meanwhile]({OUTAGE_LIST}).", ""] if key in down else []),
              f"{back} · [Other employers](../README.md#by-employer)", ""] + rows(some))
    for label, some in starts:
        who = employers_of(some)
        page(f"starts/{slug(label)}.md", f"{me['group']} starting {label}",
             f"{len(some)} open {me['what']} whose title names {label}, at {names(who, 3)}. Updated every day.",
             [f"**{len(some)} open at {len(who)} employer{'s' if len(who) != 1 else ''}, newest first. Updated {updated}.**", "",
              "Only jobs whose title names this start are here. Many postings leave the date out of the title.", "", f"{back} · [Other start dates](../README.md#by-start-date)", ""] + rows(some))

    # Every window still ahead for these readers: from the hospitals' program pages, and the last day their postings state.
    dates = [w for w in doc["application_dates"]["windows"] if w.get("for", "new_graduates") == me["rows"]]
    url_of = {e["name"]: e["url"] for e in doc["employers"]}

    def page_of(w):
        some = w.get("jobs") or []
        return some[0]["url"] if len(some) == 1 else w.get("url") or url_of.get(w["hospital"]) or me["dates"]

    def place_of(w):
        return f", {text(w['place'])}" if w.get("place") else ""

    if dates:
        months = {}
        for w in dates:
            opened = not w.get("opens") or w["opens"] <= read
            months.setdefault("Open now" if opened else dt.date.fromisoformat(w["opens"]).strftime("Opening in %B %Y"), []).append(w)
        shortest = min((dt.date.fromisoformat(w["closes"]) - dt.date.fromisoformat(w["opens"])).days + 1 for w in dates if w.get("opens") and w.get("closes"))
        often = [w["hospital"] for w in dates]
        lines = [f"**{len(dates)} application windows at {len({w['hospital'] for w in dates})} hospitals and health systems, the first and last day to apply. "
                 f"Read on their own program pages and postings, last checked {day(doc['application_dates']['checked'], year=True)}.**", "",
                 f"The shortest is open for {'a single day' if shortest == 1 else f'{shortest} days'}. Confirm the day and the hour on the hospital's own page before you count on it.", "",
                 f"[Add these dates to your calendar]({link(me['calendar'])}) · [The same dates on NursingJobs.Now]({link(me['dates'])}) · [All {me['what']}](README.md)", "",
                 f"[Get each week's dates by email]({link(me['dates'])}), free, on Sundays, Tuesdays and Fridays: what opens or closes in the next 7 days.", "",
                 f"Dates that hospitals publish later come into your calendar by themselves if you subscribe instead: give your calendar app this address (in Google Calendar, Other calendars, From URL): `{SITE}{me['calendar']}`", ""]
        for month, some in months.items():
            lines += [f"## {month}", ""]
            for w in some:
                begins = f" Starts {text(w['start'])}." if w.get("start") else ""
                words = apply_words(w, read)
                lines.append(f"- **[{text(w['hospital'])}]({link(page_of(w))})**{place_of(w)}: {words[0].upper() + words[1:]}.{begins} {text(w['note'])}")
            lines.append("")
        page("application-dates.md", me["dates_title"],
             f"When {names(sorted(set(often), key=lambda n: (-often.count(n), n)), 3)} take applications: {len(dates)} windows with first day, last day and start date.", lines)

    other_kind, other_words = me["other"]
    other = LISTS[other_kind]
    with_pay = sum(1 for j in jobs if j.get("pay"))
    readme = [
        f"# {me['title']}", "", me["intro"], "",
        f"**{len(jobs):,} open jobs at {len(by_hospital)} hospitals and care companies in {len(by_state)} states. Updated {updated}.**", "",
        f"[NursingJobs.Now]({link(me['page'])}) reads the hospitals' own job sites every night and this list follows once a day. A job is "
        f"added when the hospital posts it and taken off when the hospital takes it down. Pay is shown only where the posting states it ({with_pay:,} of them do).", "",
        me["before"], "", *outage, *related,
        f"- {other_words}: [{other['title']}](https://github.com/{OWNER}/{other['repo']})",
        *([f"- When hospitals take applications: [{me['dates_title']}](application-dates.md), {len(dates)} windows"] if dates else []),
        f"- Meet the people who hire: [Nurse hiring events and job fairs](https://github.com/{OWNER}/Nurse-Hiring-Events), the days hospitals interview nurses, in person and online",
        f"- New jobs by email, once a week: [nursingjobs.now/alerts]({link('/alerts')})",
        f"- Practice questions with answers, as PDF, Word, Canvas, Moodle and Anki files: [dosage calculation, NCLEX-RN and CNA](https://github.com/{OWNER}/nursing-practice-questions)",
        f"- Before you sign: [what a contract can make a nurse pay back, state by state](https://github.com/{OWNER}/us-nurse-contract-laws)",
        f"- Trained outside the United States: [recruiters that sponsor you, and nurse jobs that offer a visa](https://github.com/{OWNER}/USA-Nurse-Jobs-Visa-Sponsorship)",
        "- The same list as data: [data/jobs.json](data/jobs.json), free to reuse with credit (CC BY 4.0)", "",
    ]
    if starts:
        readme += ["## By start date", "", ", ".join(f"[{label}](starts/{slug(label)}.md) ({len(some)})" for label, some in starts), "",
                   "Only the jobs whose title names a start are counted here.", ""]
    readme += ["## By state", "", ", ".join(f"[{states[c]['name']}](states/{states[c]['slug']}.md) ({len(some)})" for c, some in ranked), "",
               "## By employer", "", ", ".join(f"[{text(some[0]['employer'])}](employers/{key}.md) ({len(some)})" for key, some in big), ""]
    if dates:
        readme += ["## Application dates ahead", "", f"The nearest {DATES_SHOWN} of {len(dates)}. [Every date, with what each program asks](application-dates.md)." if len(dates) > DATES_SHOWN
                   else "[What each program asks](application-dates.md).", "", "| Hospital | Apply | Starts |", "|---|---|---|"]
        for w in dates[:DATES_SHOWN]:
            readme.append(f"| [{text(w['hospital'])}]({link(page_of(w))}){place_of(w)} | {apply_words(w, read)} | {text(w['start'] or '')} |")
        readme.append("")
    readme += ["## Guides", ""] + [f"- [{label}]({link(path)})" for label, path in me["guides"]] + [""]
    shown = jobs[:README_ROWS]
    readme += [f"## {'The newest ' + str(len(shown)) if len(shown) < len(jobs) else 'All ' + str(len(jobs))} jobs", ""]
    if len(shown) < len(jobs):
        readme += ["The state pages above hold the rest.", ""]
    readme += rows(shown) + ["", "## Missing a hospital, or is a job closed?", "",
                             "Write to hello@nursingjobs.now with the hospital or the job, and we look at it.", ""]
    written["README.md"] = "\n".join(readme)

    apply_by = {j["url"]: w["closes"] for w in dates for j in w.get("jobs") or []}
    written["data/jobs.json"] = json.dumps({
        "source": "NursingJobs.Now (https://nursingjobs.now)", "license": "CC BY 4.0", "updated": read,
        "jobs": [{"hospital": j["employer"], "title": j["title"], "places": j["places"], "states": j["states"], "pay_per_hour": j["pay"],
                  "start": j["start"]["label"] if j.get("start") else None, "apply_by": apply_by.get(j["url"]), "posted": j["posted"], "url": link(j["url"])} for j in jobs],
    }, indent=1, ensure_ascii=False) + "\n"
    pages = f"https://{OWNER}.github.io/{me['repo']}/"
    written["data/pages.txt"] = "\n".join([pages] + sorted(pages + p[:-3] + ".html" for p in written if p.endswith(".md") and p != "README.md")) + "\n"

    for path, body in written.items():
        full = os.path.join(ROOT, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w") as f:
            f.write(body)
    # An employer or a start that no longer has enough jobs has no page: an old one would show closed jobs as open.
    for folder in ("states", "employers", "starts"):
        full = os.path.join(ROOT, folder)
        for name in os.listdir(full) if os.path.isdir(full) else []:
            if name.endswith(".md") and f"{folder}/{name}" not in written:
                os.remove(os.path.join(full, name))
    print(f"{len(jobs)} jobs, {len(by_hospital)} employers, {len(ranked)} state pages, {len(big)} hospital pages, {len(starts)} start pages, "
          f"README {len(written['README.md']) // 1024} KB")


if __name__ == "__main__":
    main()
