"""The decision log the proxy and the API write and the dashboard reads: one `decisions` table.

Proxy statements are stored with their literals removed (--log-raw keeps them). Rows older than the retention
period are deleted. A "false positive" mark only queues a row for a person; nothing is ever allowed automatically.
"""
import datetime
import logging
import queue
import re
import threading

from sqlalchemy import Boolean, Column, DateTime, Float, Integer, String, create_engine, delete, select, update
from sqlalchemy.orm import declarative_base

log = logging.getLogger("semantiguard.events")
Base = declarative_base()
REVIEWS = (None, "false_positive")
# One left-to-right pass, so a quote inside a comment or a name cannot shift what counts as a literal.
LITERAL = re.compile(r"""(?P<value>'(?:\\.|''|[^'\\])*'|"(?:\\.|""|[^"\\])*"|\b0x[0-9a-f]+\b|\b\d+(?:\.\d+)?\b)
    |(?P<name>`(?:``|[^`])*`)
    |(?P<block>/\*.*?(?:\*/|$))
    |(?P<line>\#|--(?=[\x00-\x20\x7f]|$))[^\n]*
    |(?P<open>['"`].*)""", re.IGNORECASE | re.DOTALL | re.VERBOSE)
# /*! and /*+ are code to some servers and comments to others, so where a literal starts depends on the server
CODE_COMMENT = re.compile(r"/\*(?:M?!|\+)", re.IGNORECASE)


def redact(sql: str) -> str:
    """`sql` without its literals and comment text; only "?" when that cannot be told apart safely."""
    if CODE_COMMENT.search(sql) or any(match["open"] for match in LITERAL.finditer(sql)):
        return "?"

    def hide(match):
        if match["name"]:
            return match["name"]
        if match["block"]:
            return "/*?*/"
        if match["line"]:
            return match["line"] + " ?"
        return "?"

    # ponytail: NO_BACKSLASH_ESCAPES can still shift quoting that ends up balanced; that needs the server's sql_mode
    return LITERAL.sub(hide, sql)


def utcnow():
    """Naive UTC, which is what the decisions table has always held."""
    return datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)


class Decision(Base):
    __tablename__ = "decisions"
    __table_args__ = {"sqlite_autoincrement": True}  # a purged id must not come back: readers keep their place by it

    id = Column(Integer, primary_key=True)
    timestamp = Column(DateTime, default=utcnow, index=True)
    source = Column(String, default="api")  # api | proxy
    query = Column(String)
    verdict = Column(Integer, default=0)  # 1 = judged an attack
    blocked = Column(Boolean, default=False)  # what was actually done
    decided_by = Column(String, default="model")
    mode = Column(String, default="block")
    probability = Column(Float)
    confidence = Column(Float)
    risk_level = Column(String)
    attack_type = Column(String)
    endpoint = Column(String)
    source_ip = Column(String)
    model_version = Column(String)
    latency_ms = Column(Float)
    review = Column(String)

    def to_dict(self):
        out = {c.name: getattr(self, c.name) for c in self.__table__.columns}
        out["timestamp"] = self.timestamp.strftime("%Y-%m-%dT%H:%M:%SZ")
        out["prediction"] = self.verdict
        return out


class Store:
    def __init__(self, url, retention_days=30):
        args = {"check_same_thread": False, "timeout": 5} if url.startswith("sqlite") else {}
        # hide_parameters: a database error must not copy statements into the server log
        self.engine, self.retention = create_engine(url, connect_args=args, hide_parameters=True), retention_days
        Base.metadata.create_all(self.engine)

    def write(self, rows):
        """Inserts the rows and returns their ids."""
        with self.engine.begin() as db:
            return [db.execute(Decision.__table__.insert().values(**row)).inserted_primary_key[0] for row in rows]

    def _read(self, statement):
        with self.engine.connect() as db:
            return [Decision(**row._mapping).to_dict() for row in db.execute(statement)]

    def latest(self, limit=100, verdict=None, source=None):
        statement = select(Decision.__table__).order_by(Decision.id.desc()).limit(limit)
        if verdict is not None:
            statement = statement.where(Decision.verdict == verdict)
        if source:
            statement = statement.where(Decision.source == source)
        return self._read(statement)

    def get(self, row_id):
        rows = self._read(select(Decision.__table__).where(Decision.id == row_id))
        return rows[0] if rows else None

    def after(self, last_id, limit=200):
        return self._read(select(Decision.__table__).where(Decision.id > last_id).order_by(Decision.id).limit(limit))

    def review(self, row_id, mark):
        if mark not in REVIEWS:
            raise ValueError(f"review must be one of {REVIEWS}")
        with self.engine.begin() as db:
            return db.execute(update(Decision).where(Decision.id == row_id).values(review=mark)).rowcount

    def purge(self):
        cutoff = utcnow() - datetime.timedelta(days=self.retention)
        with self.engine.begin() as db:
            db.execute(delete(Decision).where(Decision.timestamp < cutoff))

    def close(self):
        self.engine.dispose()


class DecisionLog:
    """The proxy's side: never holds up a statement. A full queue drops the event and counts it."""

    def __init__(self, store, keep_raw=False, capacity=10000, start=True):
        self.store, self.keep_raw, self.dropped = store, keep_raw, 0
        self.queue = queue.Queue(capacity)
        if start:
            threading.Thread(target=self.run, daemon=True).start()

    def record(self, **row):
        if not self.keep_raw:
            row["query"] = redact(row.get("query", ""))
        row["query"] = row.get("query", "")[:4000]
        row.setdefault("source", "proxy")
        row.setdefault("timestamp", utcnow())
        try:
            self.queue.put_nowait(row)
        except queue.Full:
            self.dropped += 1

    def flush(self, first=None):
        rows = [first] if first else []
        while len(rows) < 200 and not self.queue.empty():
            rows.append(self.queue.get_nowait())
        if rows:
            try:
                self.store.write(rows)
            except Exception:
                self.dropped += len(rows)
                log.warning("decision log unavailable, %d events lost", len(rows), exc_info=True)

    def run(self):
        purged = None
        while True:
            try:
                first = self.queue.get(timeout=60)
            except queue.Empty:
                first = None
            self.flush(first)
            if purged != datetime.date.today():
                purged = datetime.date.today()
                try:
                    self.store.purge()
                except Exception:
                    log.warning("could not purge old decisions", exc_info=True)
