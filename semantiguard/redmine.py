"""The Redmine lab for capture.py: lab, scripted visitors and teardown. The other steps are capture.py's.

    python -m semantiguard.capture lab --app redmine

Redmine and its MySQL run on a private network with the site bound to 127.0.0.1:8086; a separate PHP container on
127.0.0.1:8087 holds the unsafe page that capture.py writes. Visitors are scripted: an administrator through the
REST API and the web pages, and anonymous readers of the public projects.
"""
import http.cookiejar
import json
import os
import random
import re
import secrets
import time
import urllib.error
import urllib.request
from urllib.parse import urlencode

from . import capture

APP, APP_NAME = "http://127.0.0.1:8086", "sqli-red-app"
IMAGE, PAGE_IMAGE = "redmine:latest", "wordpress:php8.3-apache"
SETUP = """
admin = User.find_by_login('admin')
admin.password = admin.password_confirmation = ENV['LAB_ADMIN']
admin.must_change_passwd = false
admin.save!
Setting.rest_api_enabled = '1'
puts "KEY=#{admin.api_key}"
"""


def lab():
    os.makedirs(capture.OUT, exist_ok=True)
    state = {k: secrets.token_urlsafe(16) for k in ("db", "lab", "admin", "secret")}
    capture.docker("network", "create", capture.NET)
    capture.docker("run", "-d", "--name", capture.DB, "--network", capture.NET, "-e", "MYSQL_ALLOW_EMPTY_PASSWORD=yes",
                   "mysql:8.0", "--transaction-isolation=READ-COMMITTED")
    capture.wait(lambda: capture.docker("exec", capture.DB, "mysql", "-uroot", "-h127.0.0.1", "--protocol=tcp",
                                        "-e", "SELECT 1"), "mysql")
    capture.sql(f"CREATE DATABASE redmine CHARACTER SET utf8mb4;"
                f"CREATE USER redmine IDENTIFIED BY '{state['db']}'; GRANT ALL ON redmine.* TO redmine;"
                f"CREATE USER labweb IDENTIFIED BY '{state['lab']}'; GRANT SELECT ON redmine.* TO labweb;"
                "SET GLOBAL max_execution_time = 4000;")
    capture.docker("run", "-d", "--name", APP_NAME, "--network", capture.NET, "-p", "127.0.0.1:8086:3000",
                   "-e", f"REDMINE_DB_MYSQL={capture.DB}", "-e", "REDMINE_DB_USERNAME=redmine",
                   "-e", f"REDMINE_DB_PASSWORD={state['db']}", "-e", "REDMINE_DB_DATABASE=redmine",
                   "-e", f"SECRET_KEY_BASE={state['secret']}", IMAGE)
    capture.docker("run", "-d", "--name", capture.WEB, "--network", capture.NET, "-p", "127.0.0.1:8087:80",
                   "--entrypoint", "apache2-foreground", PAGE_IMAGE)
    capture.wait(lambda: Client().call("GET", "/login", strict=True), "redmine", 600)

    def rails(*command):
        return capture.docker("exec", "-u", "redmine", "-e", "REDMINE_LANG=en", "-e", f"LAB_ADMIN={state['admin']}",
                              APP_NAME, *command)

    rails("bundle", "exec", "rake", "redmine:load_default_data")
    state["key"] = re.search(r"KEY=(\w+)", rails("bin/rails", "runner", SETUP)).group(1)
    with open(capture.STATE, "w") as f:
        json.dump(state, f)
    assert Client(state["key"]).json("GET", "/users/current.json")["user"]["login"] == "admin", "REST API not ready"
    print("lab ready at", APP)


class Client:
    def __init__(self, key=None):
        self.key = key
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self.statuses = {}

    def call(self, method, path, body=None, form=None, strict=False):
        headers = {"User-Agent": "Mozilla/5.0"}
        if self.key:
            headers["X-Redmine-API-Key"] = self.key
        data = urlencode(form).encode() if form is not None else None
        if body is not None:
            data, headers["Content-Type"] = json.dumps(body).encode(), "application/json"
        try:
            request = urllib.request.Request(APP + path, data, headers, method=method)
            with self.opener.open(request, timeout=90) as reply:
                status, text = reply.status, reply.read().decode(errors="replace")
        except urllib.error.HTTPError as error:  # refused requests still ran their queries
            if strict:
                raise
            status, text = error.code, error.read().decode(errors="replace")
        self.statuses[status // 100] = self.statuses.get(status // 100, 0) + 1
        return text

    def json(self, method, path, body=None):
        text = self.call(method, path, body)
        try:
            return json.loads(text)
        except ValueError:  # empty reply of an update or delete, or an error page
            return {}

    def sign_in(self, password):
        token = re.search(r'name="authenticity_token" value="([^"]+)"', self.call("GET", "/login")).group(1)
        page = self.call("POST", "/login", form={"authenticity_token": token, "username": "admin",
                                                 "password": password})
        assert "/logout" in page, "admin sign-in failed"


def browse(actions=3000, seed=0):
    rng = random.Random(seed)
    phrase, text, names = capture.phraser(rng)
    with open(capture.STATE) as f:
        state = json.load(f)
    capture.sql("SET GLOBAL log_output = 'TABLE'; TRUNCATE mysql.general_log; SET GLOBAL general_log = 1;")
    api, admin, public = Client(state["key"]), Client(), Client()
    admin.sign_in(state["admin"])
    ids = {k: [] for k in ("projects", "users", "groups", "issues", "versions", "categories", "times",
                           "memberships", "relations", "pages")}

    def create(kind, path, name, fields):
        made = api.json("POST", path, {name: fields}).get(name)
        if made:
            ids[kind].append(made["id"])
        return made

    def pick(kind):
        return rng.choice(ids[kind]) if ids[kind] else 1

    def take(kind):
        return ids[kind].pop(rng.randrange(len(ids[kind]))) if ids[kind] else 0

    def listed(path, name):
        return [item["id"] for item in api.json("GET", path)[name]]

    priorities = listed("/enumerations/issue_priorities.json", "issue_priorities")
    activities = listed("/enumerations/time_entry_activities.json", "time_entry_activities")
    roles = listed("/roles.json", "roles")
    serial = iter(range(1, 10**6))
    word = lambda: re.sub(r"[^a-z]", "", phrase().split()[0].lower()) or "item"
    day = lambda: f"2026-{rng.randint(1, 12):02d}-{rng.randint(1, 28):02d}"
    page = lambda: {"limit": rng.randint(1, 50), "offset": rng.choice([0, 0, 0, 25, 50])}
    sort = lambda columns: rng.choice(columns) + rng.choice(["", ":desc"])

    def new_user():
        n = next(serial)
        create("users", "/users.json", "user", {"login": f"member{n}", "firstname": phrase()[:30],
                                                "lastname": rng.choice(names[:8]), "mail": f"member{n}@example.test",
                                                "password": state["admin"]})

    def new_group():
        create("groups", "/groups.json", "group", {"name": f"{phrase()[:40]} {next(serial)}",
                                                   "user_ids": rng.sample(ids["users"], min(3, len(ids["users"])))})

    def new_project():
        n = next(serial)
        create("projects", "/projects.json", "project", {
            "name": f"{phrase()[:40]} {n}", "identifier": f"{word()[:20]}-{n}", "description": rng.choice(text),
            "is_public": rng.random() < 0.7, "tracker_ids": [1, 2, 3],
            "enabled_module_names": ["issue_tracking", "time_tracking", "news", "wiki", "calendar", "gantt"]})

    def new_issue():
        create("issues", "/issues.json", "issue", {
            "project_id": pick("projects"), "tracker_id": rng.randint(1, 3), "priority_id": rng.choice(priorities),
            "subject": phrase()[:200], "description": " ".join(rng.sample(text, 2)), "start_date": day(),
            "assigned_to_id": rng.choice([None, 1, pick("users")]),
            "parent_issue_id": rng.choice([None] * 5 + [pick("issues") if ids["issues"] else None])})

    def new_version():
        create("versions", f"/projects/{pick('projects')}/versions.json", "version",
               {"name": f"{word()} {next(serial)}", "status": "open", "due_date": day(), "description": phrase()[:100]})

    def new_category():
        create("categories", f"/projects/{pick('projects')}/issue_categories.json", "issue_category",
               {"name": f"{phrase()[:30]} {next(serial)}"})

    def new_time():
        create("times", "/time_entries.json", "time_entry", {"issue_id": pick("issues"), "spent_on": day(),
                                                             "hours": rng.choice([0.25, 0.5, 1, 2, 8]),
                                                             "activity_id": rng.choice(activities),
                                                             "comments": phrase()[:200]})

    def new_member():
        create("memberships", f"/projects/{pick('projects')}/memberships.json", "membership",
               {"user_id": pick("users"), "role_ids": [rng.choice(roles)]})

    def new_relation():
        create("relations", f"/issues/{pick('issues')}/relations.json", "relation",
               {"issue_to_id": pick("issues"), "relation_type": rng.choice(["relates", "blocks", "precedes"])})

    def wiki():
        if not ids["pages"] or rng.random() < 0.6:
            ids["pages"].append((pick("projects"), f"{word().title()}_{next(serial)}"))
        project, title = rng.choice(ids["pages"])
        api.call("PUT", f"/projects/{project}/wiki/{title}.json", {"wiki_page": {
            "text": " ".join(rng.sample(text, 3)), "comments": phrase()[:100]}})

    def drop_wiki():
        if ids["pages"]:
            project, title = ids["pages"].pop(rng.randrange(len(ids["pages"])))
            api.call("DELETE", f"/projects/{project}/wiki/{title}.json")

    for _ in range(12):
        new_user()
    for _ in range(3):
        new_group()
    for _ in range(10):
        new_project()
    for _ in range(25):
        new_member(), new_version(), new_category()
    for _ in range(150):
        new_issue()
    for _ in range(40):
        new_time(), wiki(), new_relation()
    assert min(len(ids[k]) for k in ids) > 0, {k: len(v) for k, v in ids.items()}

    def issue_filter():
        chosen = rng.sample([
            ("project_id", pick("projects")), ("status_id", rng.choice(["*", "open", "closed", 2])),
            ("tracker_id", rng.randint(1, 3)), ("priority_id", rng.choice(priorities)),
            ("assigned_to_id", rng.choice(["me", pick("users")])), ("author_id", 1), ("subject", "~" + word()),
            ("created_on", ">=" + day()), ("updated_on", "<=" + day()), ("category_id", pick("categories")),
            ("fixed_version_id", pick("versions")), ("start_date", day())], rng.randint(1, 4))
        return urlencode({**dict(chosen), **page(),
                          "sort": sort(["id", "subject", "priority", "status", "updated_on", "assigned_to"])})

    def web_filter():
        field, value = rng.choice([("subject", word()), ("description", word()), ("subject", rng.choice(names))])
        return urlencode([("set_filter", 1), ("f[]", field), (f"op[{field}]", rng.choice(["~", "!~", "="])),
                          (f"v[{field}][]", value), ("group_by", rng.choice(["", "status", "tracker", "priority"]))])

    def search(who, ending):
        query = {"q": phrase(), "all_words": rng.choice([0, 1]), "titles_only": rng.choice([0, 1])}
        scope = rng.choice(["", f"/projects/{pick('projects')}"])
        who.call("GET", f"{scope}/search{ending}?{urlencode(query)}")

    def update_issue():
        change = rng.choice([{"notes": " ".join(rng.sample(text, 2))}, {"status_id": rng.randint(1, 6)},
                             {"done_ratio": rng.randrange(0, 101, 10)}, {"assigned_to_id": pick("users")},
                             {"subject": phrase()[:200]}, {"fixed_version_id": pick("versions")},
                             {"category_id": pick("categories")}, {"priority_id": rng.choice(priorities)},
                             {"project_id": pick("projects")}])
        api.call("PUT", f"/issues/{pick('issues')}.json", {"issue": change})

    web = lambda path: admin.call("GET", path)
    visits = [
        (8, lambda: search(api, ".json")),
        (6, lambda: search(public, "")),
        (10, lambda: api.call("GET", "/issues.json?" + issue_filter())),
        (4, lambda: web("/issues?" + web_filter())),
        (7, lambda: api.call("GET", f"/issues/{pick('issues')}.json?include=journals,children,attachments,"
                                    "relations,watchers,changesets")),
        (3, lambda: web(f"/issues/{pick('issues')}")),
        (3, lambda: public.call("GET", f"/projects/{pick('projects')}/issues?" + urlencode({"sort": "id"}))),
        (2, lambda: public.call("GET", f"/projects/{pick('projects')}")),
        (2, lambda: public.call("GET", f"/projects/{pick('projects')}/activity")),
        (2, lambda: web(f"/projects/{pick('projects')}/roadmap")),
        (1, lambda: web(f"/projects/{pick('projects')}/issues/gantt")),
        (1, lambda: web(f"/projects/{pick('projects')}/issues/calendar")),
        (1, lambda: web(f"/projects/{pick('projects')}/settings")),
        (1, lambda: web("/my/page")),
        (2, lambda: web("/users?" + urlencode({"set_filter": 1, "f[]": "name", "op[name]": "~",
                                               "v[name][]": rng.choice(names[:8])}))),
        (2, lambda: web("/admin/projects?" + urlencode({"set_filter": 1, "f[]": "name", "op[name]": "~",
                                                        "v[name][]": word()}))),
        (2, lambda: web("/time_entries/report?" + urlencode({"columns": rng.choice(["year", "month", "week", "day"]),
                                                             "criteria[]": rng.choice(["user", "project", "issue",
                                                                                       "activity", "tracker"])}))),
        (3, lambda: api.call("GET", "/users.json?" + urlencode({"name": rng.choice(names), **page()}))),
        (2, lambda: api.call("GET", "/projects.json?" + urlencode(page()))),
        (3, lambda: api.call("GET", "/time_entries.json?" + urlencode(
            {"project_id": pick("projects"), "user_id": pick("users"), "from": day(), **page()}))),
        (1, lambda: api.call("GET", f"/projects/{pick('projects')}/wiki/index.json")),
        (1, lambda: api.call("GET", f"/projects/{pick('projects')}/memberships.json")),
        (1, lambda: api.call("GET", f"/users/{pick('users')}.json?include=memberships,groups")),
        (5, new_issue),
        (8, update_issue),
        (2, lambda: api.call("DELETE", f"/issues/{take('issues')}.json")),
        (3, new_time),
        (2, lambda: api.call("PUT", f"/time_entries/{pick('times')}.json",
                             {"time_entry": {"hours": rng.randint(1, 6), "comments": phrase()[:200]}})),
        (1, lambda: api.call("DELETE", f"/time_entries/{take('times')}.json")),
        (3, wiki),
        (1, drop_wiki),
        (1, new_version),
        (1, lambda: api.call("PUT", f"/versions/{pick('versions')}.json",
                             {"version": {"status": rng.choice(["open", "locked", "closed"]), "name": phrase()[:50]}})),
        (1, lambda: api.call("DELETE", f"/versions/{take('versions')}.json")),
        (1, new_category),
        (1, lambda: api.call("DELETE", f"/issue_categories/{take('categories')}.json")),
        (1, new_member),
        (1, lambda: api.call("PUT", f"/memberships/{pick('memberships')}.json",
                             {"membership": {"role_ids": [rng.choice(roles)]}})),
        (1, lambda: api.call("DELETE", f"/memberships/{take('memberships')}.json")),
        (1, new_relation),
        (1, lambda: api.call("DELETE", f"/relations/{take('relations')}.json")),
        (2, lambda: api.call("POST", f"/issues/{pick('issues')}/watchers.json", {"user_id": pick("users")})),
        (1, lambda: api.call("DELETE", f"/issues/{pick('issues')}/watchers/{pick('users')}.json")),
        (0.6, new_user),
        (0.6, lambda: api.call("PUT", f"/users/{pick('users')}.json", {"user": {"lastname": rng.choice(names[:8])}})),
        (0.3, lambda: api.call("DELETE", f"/users/{take('users')}.json")),
        (0.3, new_group),
        (0.4, lambda: api.call("POST", f"/groups/{pick('groups')}/users.json", {"user_id": pick("users")})),
        (0.3, lambda: api.call("DELETE", f"/groups/{pick('groups')}/users/{pick('users')}.json")),
        (0.2, lambda: api.call("DELETE", f"/groups/{take('groups')}.json")),
        (0.3, new_project),
        (0.4, lambda: api.call("PUT", f"/projects/{pick('projects')}.json", {"project": {"name": phrase()[:60]}})),
        (0.2, lambda: api.call("PUT", f"/projects/{pick('projects')}/{rng.choice(['archive', 'unarchive'])}.json")),
        (0.15, lambda: api.call("DELETE", f"/projects/{take('projects')}.json")),
    ]
    weights, calls = zip(*visits)
    start = time.time()
    for i in range(actions):
        rng.choices(calls, weights)[0]()
        if i % 250 == 249:
            print(f"{i + 1}/{actions} actions, {capture.sql('SELECT COUNT(*) FROM mysql.general_log').strip()} "
                  f"log rows, {time.time() - start:.0f}s", flush=True)
    for name, who in (("api", api), ("admin pages", admin), ("anonymous", public)):
        print(name, "replies by status class:", dict(sorted(who.statuses.items())))
    print("command types:", capture.sql("SELECT command_type, COUNT(*) FROM mysql.general_log "
                                        "WHERE user_host LIKE 'redmine[%' GROUP BY command_type").split("\n"))


def down():
    for name in (APP_NAME, capture.WEB, capture.DB):
        capture.docker("rm", "-f", "-v", name)
    capture.docker("network", "rm", capture.NET)
