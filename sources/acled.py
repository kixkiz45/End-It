"""ACLED (Armed Conflict Location & Event Data) - vetted, geocoded conflict events.

Free for non-commercial / humanitarian use after registering at acleddata.com.
Set ACLED_EMAIL and ACLED_PASSWORD (your myACLED login). ACLED uses OAuth:
https://acleddata.com/api-documentation/getting-started  (check this page if the
endpoint changes).
"""
import json
import os
import urllib.parse
import urllib.request
from datetime import date, timedelta

from . import config
from .base import Source

TOKEN_URL = "https://acleddata.com/oauth/token"
READ_URL = "https://acleddata.com/api/acled/read"
COUNTRIES = ["Nigeria", "Niger", "Burkina Faso", "Mali", "Benin", "Cameroon", "Chad"]


class AcledSource(Source):
    name = "acled"

    def __init__(self, countries=None, days_back=None, cfg=None):
        super().__init__()
        ac = (cfg or config.load()).get("acled") or {}
        self.countries = countries or ac.get("countries") or ["Nigeria"]
        self.days_back = days_back or ac.get("days_back", 30)

    def _token(self):
        body = urllib.parse.urlencode({"username": os.environ["ACLED_EMAIL"], "password": os.environ["ACLED_PASSWORD"],
                                       "grant_type": "password", "client_id": "acled"}).encode()
        with urllib.request.urlopen(urllib.request.Request(TOKEN_URL, data=body), timeout=30) as r:
            return json.load(r)["access_token"]

    def fetch(self):
        if not (os.environ.get("ACLED_EMAIL") and os.environ.get("ACLED_PASSWORD")):
            self.stats = {"note": "skipped: set ACLED_EMAIL and ACLED_PASSWORD to enable (free at acleddata.com)"}
            return []
        tok = self._token()
        since = self.load_cursor(default=(date.today() - timedelta(days=self.days_back)).isoformat())
        posts = []
        for c in self.countries:
            q = urllib.parse.urlencode({"_format": "json", "country": c, "event_date": f"{since}|{date.today()}",
                                        "event_date_where": "BETWEEN", "limit": 5000})
            req = urllib.request.Request(f"{READ_URL}?{q}", headers={"Authorization": f"Bearer {tok}"})
            with urllib.request.urlopen(req, timeout=60) as r:
                for e in json.load(r).get("data", []):
                    posts.append({
                        "id": f'acled:{e["event_id_cnty"]}', "date": e["event_date"] + "T12:00:00",
                        "text": f'{e["event_type"]} / {e["sub_event_type"]}: {e.get("notes","")} '
                                f'[{e.get("admin2","")} LGA, {e.get("admin1","")} State] Fatalities: {e.get("fatalities")}',
                        "source": "acled", "url": e.get("source"),
                        "hint_state": e.get("admin1"), "hint_lga": e.get("admin2"), "hint_country": e.get("country", c),
                        "hint_lat": float(e["latitude"]), "hint_lon": float(e["longitude"]),
                    })
        self.save_cursor(date.today().isoformat())
        self.stats = {"note": f"{len(posts)} events from {len(self.countries)} countries since {since}"}
        return posts
