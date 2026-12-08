"""Project-scoped log ingestion. Producers have no read access."""
from contextlib import closing
import hashlib
import hmac
import json
import os
import secrets

SCHEMA = """
CREATE TABLE IF NOT EXISTS log_sources(project TEXT, name TEXT, digest TEXT UNIQUE NOT NULL,
  PRIMARY KEY(project,name));
CREATE TABLE IF NOT EXISTS log_events(id INTEGER PRIMARY KEY, project TEXT NOT NULL,
  source TEXT NOT NULL, service TEXT NOT NULL, level TEXT NOT NULL, message TEXT NOT NULL,
  timestamp TEXT NOT NULL, received TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, event_key TEXT,
  UNIQUE(project,source,event_key));
CREATE INDEX IF NOT EXISTS logs_by_project ON log_events(project,id);
"""
PATHS = {"/v1/logs", "/loki/api/v1/push", "/webhooks/sentry", "/otlp/v1/logs"}
MAX_BYTES = 1024 * 1024
MAX_EVENTS = 200
MAX_STORED = 10000


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def issue_key(db, project, source):
    key = secrets.token_urlsafe(32)
    db.execute("""INSERT INTO log_sources VALUES(?,?,?) ON CONFLICT(project,name)
               DO UPDATE SET digest=excluded.digest""", (field(project), field(source), token_hash(key)))
    return key


def field(value, limit=256):
    if not isinstance(value, str) or not value.strip() or len(value) > limit or "\x00" in value:
        raise ValueError("Missing or oversized log field")
    return value.strip()


def event(service, level, message, stamp="", key=None):
    return (field(service), field(level, 32).lower(), field(message, 16384),
            field(stamp, 80) if stamp else "", field(key) if key is not None else None)


def normalize(path, body):
    if path == "/v1/logs":
        rows = body["events"]
        if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_EVENTS:
            raise ValueError("Expected 1–200 events")
        for row in rows:
            yield event(row["service"], row.get("level", "info"), row["message"],
                        row.get("timestamp", ""), row.get("id"))
    elif path == "/loki/api/v1/push":
        for stream in body["streams"]:
            labels = stream["stream"]
            service = labels.get("service_name") or labels.get("job") or "loki"
            for row in stream["values"]:
                stamp, line = row[:2]
                if not isinstance(stamp, str) or not stamp.isascii() or not stamp.isdigit() or len(stamp)>20:
                    raise ValueError("Expected a nanosecond timestamp")
                yield event(service, labels.get("level", "info"), line, stamp)
    elif path == "/otlp/v1/logs":
        for resource in body["resourceLogs"]:
            service = "unknown_service"
            for attr in resource.get("resource", {}).get("attributes", []):
                if attr.get("key") == "service.name":
                    service = attr["value"]["stringValue"]
            for scope in resource.get("scopeLogs", []):
                for record in scope.get("logRecords", []):
                    value = record.get("body", {})
                    message = value.get("stringValue") if "stringValue" in value else json.dumps(value, ensure_ascii=False)
                    severity = record.get("severityNumber", 0)
                    if type(severity) is not int or not 0 <= severity <= 24:
                        raise ValueError("Invalid severity")
                    level = record.get("severityText") or ("unspecified" if not severity else
                        ("trace", "debug", "info", "warn", "error", "fatal")[(severity-1)//4])
                    yield event(service, level, message, str(record.get("timeUnixNano", "")))
    else:
        issue = body["data"]["issue"]
        project = issue["project"]
        yield event(project["slug"], issue.get("level", "error"),
                    f"{field(body['action'])}: {field(issue['title'], 16000)}", issue.get("lastSeen") or "")


def ingest(handler, connect):
    path = handler.path
    try:
        if handler.headers.get_content_type() != "application/json" or handler.headers.get("Content-Encoding", "identity") != "identity":
            return handler.reply(415, {"error": "Expected uncompressed application/json"})
        size = int(handler.headers.get("Content-Length", 0))
        if not 0 < size <= MAX_BYTES:
            return handler.reply(413, {"error": "Expected a JSON body of at most 1 MiB"})
        with closing(connect()) as db:
            if path == "/webhooks/sentry":
                secret = os.environ.get("NEXO_SENTRY_SECRET")
                project = os.environ.get("NEXO_SENTRY_PROJECT")
                if not secret or not project:
                    return handler.reply(404, {"error": "Sentry ingestion is disabled"})
                raw = handler.rfile.read(size)
                signature = hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
                supplied = handler.headers.get("Sentry-Hook-Signature", "").encode()
                if not hmac.compare_digest(signature.encode(), supplied):
                    return handler.reply(401, {"error": "Invalid signature"})
                source = "sentry:issues"
                if handler.headers.get("Sentry-Hook-Resource") != "issue":
                    return handler.reply(200, {"ignored": True})
            else:
                auth = handler.headers.get("Authorization", "")
                source_row = db.execute("SELECT project,name FROM log_sources WHERE digest=?",
                                        (token_hash(auth[7:]),)).fetchone()
                if not auth.startswith("Bearer ") or not source_row:
                    return handler.reply(401, {"error": "Invalid ingestion key"})
                project, source = source_row
                raw = handler.rfile.read(size)
            rows = []
            for item in normalize(path, json.loads(raw)):
                rows.append((project, source, *item))
                if len(rows) > MAX_EVENTS:
                    raise ValueError("At most 200 events per request")
            if not rows and path != "/otlp/v1/logs":
                raise ValueError("Empty batch")
            with db:
                db.executemany("""INSERT INTO log_events(project,source,service,level,message,timestamp,event_key)
                    VALUES(?,?,?,?,?,?,?) ON CONFLICT(project,source,event_key) DO NOTHING""", rows)
                count = db.total_changes
                db.execute("""DELETE FROM log_events WHERE project=? AND id <=
                    (SELECT id FROM log_events WHERE project=? ORDER BY id DESC LIMIT 1 OFFSET ?)""",
                           (project, project, MAX_STORED))
        if path == "/loki/api/v1/push":
            handler.send_response(204)
            handler.end_headers()
        else:
            handler.reply(200, {} if path == "/otlp/v1/logs" else {"inserted": count})
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError, IndexError):
        handler.reply(400, {"error": "Invalid log batch; check the endpoint schema and field limits"})


def search(db, project, query):
    rows = db.execute("""SELECT id,source,service,level,substr(message,1,1500) AS message,timestamp,received
        FROM log_events WHERE project=? AND (?='*' OR instr(lower(service),lower(?)) OR
        instr(lower(level),lower(?)) OR instr(lower(message),lower(?)))
        ORDER BY id DESC LIMIT 50""", (project, query, query, query, query))
    return {"events": [dict(row) for row in rows]}
