"""Optional, local read-only bridge to the GMA v2 review archive.

Possession and identity remain in the personal catalog. No GMA imports,
writes, external searches, or model calls.
"""
from collections import defaultdict
from contextlib import closing
from dataclasses import dataclass, field
from datetime import date
import json
from pathlib import Path
import re
import sqlite3

from agents import games_db as catalog

GENERAL = frozenset(("description", "genre", "franchise"))
FIELDS = {
    "title": "Titolo alternativo approvato",
    "alternate_title": "Alias",
    "genre": "Genere",
    "language": "Lingue (disponibilità, ambito non specificato)",
    "description": "Descrizione",
    "franchise": "Serie",
    "release_date_iso": "Data pubblicazione",
    "release_year": "Anno pubblicazione",
    "publisher": "Editore",
    "developer": "Sviluppatore",
    "region": "Regione",
    "serial": "Seriale esterno",
}
# Multi-valued fields accept strings and flat arrays of strings only.
MULTI = {"alternate_title", "genre", "language", "franchise", "publisher",
         "developer", "region", "serial"}
# Dates and edition-specific descriptions require separate conflict analysis;
# do not surface these as unconfirmed guesses in this first bridge.
PENDING_FIELDS = {"genre", "language", "franchise", "publisher", "developer", "region"}
ORIGINALS = ("row_no", "personal_id_raw", "code_raw", "platform_raw",
             "title_en_raw", "title_ja_raw", "genre_raw", "languages_raw")
EXTERNAL = ("row_no", "item_id", "codice_original", "console_original",
            "title_en_original", "title_jp_original", "genre_original", "languages_original")


def strict_json(value):
    def reject_constant(_):
        raise ValueError("Invalid JSON constant")
    return json.loads(value, parse_constant=reject_constant)


def clean_text(value):
    if not isinstance(value, str) or not value.strip() or "\x00" in value:
        raise ValueError("Invalid text")
    return value.strip()


def normalize_release_date(value):
    """Return a sortable ISO date and the actual precision, never invent a fact."""
    value = clean_text(value)
    if re.fullmatch(r"[1-9][0-9]{3}", value):
        normalized, precision = value + "-01-01", "year"
    elif re.fullmatch(r"[1-9][0-9]{3}-[0-9]{2}", value):
        normalized, precision = value + "-01", "month"
    elif re.fullmatch(r"[1-9][0-9]{3}-[0-9]{2}-[0-9]{2}", value):
        normalized, precision = value, "day"
    else:
        raise ValueError("Invalid date")
    date.fromisoformat(normalized)
    return normalized, precision


def decode(key, raw):
    value = strict_json(raw)
    if key == "release_year":
        if type(value) is int:
            value = str(value)
        if not isinstance(value, str) or not re.fullmatch(r"[1-9][0-9]{3}", value):
            raise ValueError("Invalid year")
        return value
    if key == "release_date_iso":
        return normalize_release_date(value)[0]
    if key in MULTI and isinstance(value, list):
        if not value:
            raise ValueError("Empty list")
        return tuple(clean_text(v) for v in value)
    return clean_text(value)


def scope_allowed(scope, key):
    return scope == "exact_edition" or (scope == "same_game_general_only" and key in GENERAL)


@dataclass(frozen=True)
class Metadata:
    value: str | tuple[str, ...]
    origin: str
    provider: str | None
    source_name: str | None
    external_id: str | None
    scope: str | None
    revision: int | None
    precision: str | None = None
    original_value: str | None = None

    @property
    def values(self):
        return self.value if isinstance(self.value, tuple) else (self.value,)

    @property
    def text(self):
        value = ", ".join(self.values)
        if self.precision == "year":
            return f"{value} (data convenzionale; noto solo l'anno {self.original_value})"
        if self.precision == "month":
            return f"{value} (data convenzionale; noto solo il mese {self.original_value})"
        return value

    @property
    def source(self):
        if self.origin == "user":
            return "manuale"
        # Provider is a schema enum; source_name/external_id remain available
        # structurally but are not rendered verbatim (may include paths).
        provider = {"launchbox": "LaunchBox", "libretro": "Libretro"}.get(self.provider, "fonte esterna")
        scope = "edizione esatta" if self.scope == "exact_edition" else "stesso gioco, dati generali"
        return f"{provider}; {scope}"


@dataclass
class Snapshot:
    status: str
    effective: dict = field(default_factory=dict)
    pending: dict = field(default_factory=dict)
    invalid_fields: dict = field(default_factory=dict)
    revision: int | None = None

    def get(self, item, key):
        return self.effective.get(item, {}).get(key)

    def aliases(self):
        result = {}
        for item, fields in self.effective.items():
            aliases = [catalog.norm(v) for key in ("title", "alternate_title")
                       if key in fields for v in fields[key].values]
            if aliases:
                result[item] = aliases
        return result

    @property
    def notice(self):
        if self.status == "disabled":
            return ""
        if self.status == "unavailable":
            return "Archivio metadati non disponibile o incompatibile; uso solo il catalogo originale."
        return ""

    def notice_for(self, *selections):
        """Show only invalid fields relevant to this result or filter scope.

        Each selection is (item_ids, field_keys), with None meaning all fields.
        The diagnostic dict retains item ID, field and reason without raw values.
        """
        if self.notice:
            return self.notice
        relevant = {(item, key) for items, keys in selections for item in items
                    for key in self.invalid_fields.get(item, {})
                    if keys is None or key in keys}
        if not relevant:
            return ""
        fields = ", ".join(sorted({FIELDS[key] for _, key in relevant}))
        unit = "campo" if len(relevant) == 1 else "campi"
        return f"Metadati non validi ignorati per questa richiesta ({len(relevant)} {unit}: {fields})."


def _inventory_hash(con):
    runs = con.execute("SELECT run_id, inputs_json, schema_version FROM import_runs").fetchall()
    if len(runs) != 1 or runs[0]["schema_version"] != 1:
        raise ValueError("Unexpected import")
    inputs = strict_json(runs[0]["inputs_json"])
    if not isinstance(inputs, list) or not all(isinstance(x, dict) for x in inputs):
        raise ValueError("Unexpected manifest")
    hashes = [x.get("sha256") for x in inputs if x.get("logical_name") == "inventory"]
    if len(hashes) != 1 or not isinstance(hashes[0], str) or not re.fullmatch(r"[0-9a-f]{64}", hashes[0]):
        raise ValueError("Unexpected inventory hash")
    return runs[0]["run_id"], hashes[0]


def _mapping(con, root, run_id, digest):
    """Match the original batch SHA and every raw column; never guess by ID."""
    with catalog.connect(root) as db:
        db.execute("BEGIN")
        batches = db.execute("SELECT id, row_count FROM import_batches WHERE sha256=?", (digest,)).fetchall()
        if len(batches) != 1:
            raise ValueError("Different inventory")
        batch, expected = batches[0]
        all_raw = db.execute("SELECT " + ",".join(ORIGINALS) +
                             " FROM import_rows WHERE batch_id=?", (batch,)).fetchall()
        review_rows = con.execute("SELECT " + ",".join(EXTERNAL) +
                                  " FROM collection_items WHERE run_id=?", (run_id,)).fetchall()
        # A partial/different set with the same claimed SHA is incompatible.
        if len(all_raw) != expected or len(review_rows) != expected or con.execute(
                "SELECT count(*) FROM collection_items").fetchone()[0] != expected:
            raise ValueError("Different inventory size")
        originals = {r["personal_id_raw"]: tuple(r) for r in all_raw}
        reviewed = {r["item_id"]: tuple(r) for r in review_rows}
        if originals.keys() != reviewed.keys():
            raise ValueError("Different inventory IDs")
        if originals != reviewed:
            raise ValueError("Different inventory rows")
        # Only currently owned rows from THAT import, not later batches/new items.
        rows = db.execute("""SELECT i.id, r.personal_id_raw
                             FROM collection_items i JOIN import_rows r
                             ON r.batch_id=i.initial_batch_id AND r.row_no=i.initial_row_no
                             WHERE i.state='owned' AND r.batch_id=?""", (batch,))
        return {r["personal_id_raw"]: r["id"] for r in rows}


def _metadata(row, value, origin, revision):
    precision = original = None
    if row["field_key"] == "release_date_iso":
        original = clean_text(strict_json(row["value_json"]))
        _, precision = normalize_release_date(original)
    return Metadata(value, origin, row["provider"], row["source_name"],
                    row["external_id"], row["decision_scope"], revision,
                    precision=precision, original_value=original)


def _pending(con, mapping, occupied, revision):
    # All candidates for each field (not only accepted) are examined to detect
    # competing unresolved values. Reject any conflicting/unknown candidate.
    grouped = defaultdict(list)
    for r in con.execute("""
        SELECT sr.item_id, mp.field_key, mp.value_json, mp.decision_status AS proposal_status,
               sr.provider, sc.source_name, sc.external_id, cd.decision_status AS candidate_status,
               cd.decision_scope, cd.revision AS candidate_revision
        FROM metadata_proposals mp
        JOIN source_candidates sc USING(candidate_id)
        JOIN source_results sr USING(result_id)
        LEFT JOIN candidate_decisions cd ON cd.candidate_id=sc.candidate_id AND cd.item_id=sr.item_id
        WHERE mp.decision_status!='rejected' AND coalesce(cd.decision_status,'pending')!='rejected'
          AND NOT (sr.provider='launchbox' AND sc.candidate_role='review' AND sc.external_id='')
        ORDER BY mp.proposal_id
    """):
        if r["item_id"] in mapping and r["field_key"] in PENDING_FIELDS:
            grouped[(r["item_id"], r["field_key"])].append(r)
    conflicts = defaultdict(list)
    for r in con.execute("SELECT sr.item_id,c.field_key,c.severity,c.conflict_scope FROM conflicts c JOIN source_results sr USING(result_id)"):
        conflicts[r["item_id"]].append(r)
    result = {}
    for (external_id, key), rows in grouped.items():
        item = mapping[external_id]
        if (item, key) in occupied:
            continue
        if any(c["field_key"] == key or c["severity"] == "error" or
               c["conflict_scope"] in ("serial_vs_platform", "serial_vs_title")
               for c in conflicts[external_id]):
            continue
        eligible = [r for r in rows if r["proposal_status"] == "pending" and
                    r["candidate_status"] == "accepted" and scope_allowed(r["decision_scope"], key)
                    and 1 <= r["candidate_revision"] <= revision]
        if not eligible:
            continue
        try:
            values = [decode(key, r["value_json"]) for r in rows]
            # Exact JSON-type/value agreement, not normalized equivalence.
            canonical = [json.dumps(strict_json(r["value_json"]), sort_keys=True, ensure_ascii=False) for r in rows]
            if len(set(canonical)) != 1:
                continue
        except (ValueError, TypeError, RecursionError):
            continue
        result.setdefault(item, {})[key] = _metadata(eligible[0], values[0], "pending", None)
    return result


def load(root, review_path, *, include_pending=False):
    if review_path is None:
        return Snapshot("disabled")
    try:
        path = Path(review_path).expanduser()
        if not path.is_file() or path.is_symlink():
            return Snapshot("unavailable")
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=1)) as con:
            con.row_factory = sqlite3.Row
            con.execute("PRAGMA query_only=ON")
            con.execute("PRAGMA trusted_schema=OFF")
            con.execute("BEGIN")
            if con.execute("PRAGMA user_version").fetchone()[0] != 2:
                raise ValueError("Wrong review schema")
            meta = con.execute("SELECT review_schema_version, revision FROM review_meta WHERE meta_id=1").fetchone()
            if meta is None or meta[0] != 2 or type(meta[1]) is not int or meta[1] < 0:
                raise ValueError("Wrong review metadata")
            revision = meta[1]
            run_id, digest = _inventory_hash(con)
            mapping = _mapping(con, root, run_id, digest)
            effective = {}
            invalid = {}
            for r in con.execute("""
                SELECT v.*, p.decision_status AS proposal_status, c.decision_status AS candidate_status
                FROM v_effective_with_provenance v
                LEFT JOIN metadata_proposals p ON p.proposal_id=v.proposal_id
                    AND p.candidate_id=v.candidate_id AND p.field_key=v.field_key AND p.value_json=v.value_json
                LEFT JOIN candidate_decisions c ON c.candidate_id=v.candidate_id AND c.item_id=v.item_id
                LEFT JOIN source_candidates sc ON sc.candidate_id=v.candidate_id
                LEFT JOIN source_results sr ON sr.result_id=sc.result_id AND sr.item_id=v.item_id
                WHERE v.origin='user' OR (sr.item_id IS NOT NULL AND
                   NOT (sr.provider='launchbox' AND sc.candidate_role='review' AND sc.external_id=''))
            """):
                item = mapping.get(r["item_id"])
                key = r["field_key"]
                if item is None or key not in FIELDS:
                    continue
                try:
                    if not 1 <= r["revision"] <= revision:
                        raise ValueError("Wrong field revision")
                    if r["origin"] != "user" and not (
                        r["origin"] == "external" and r["proposal_status"] == "accepted"
                        and r["candidate_status"] == "accepted" and scope_allowed(r["decision_scope"], key)
                    ):
                        raise ValueError("Wrong field provenance")
                    value = decode(key, r["value_json"])
                except (ValueError, TypeError, RecursionError) as exc:
                    invalid.setdefault(item, {})[key] = str(exc)
                    continue
                effective.setdefault(item, {})[key] = _metadata(r, value, r["origin"], r["revision"])
            occupied = {(mapping[r["item_id"]], r["field_key"]) for r in
                        con.execute("SELECT item_id,field_key FROM effective_metadata")
                        if r["item_id"] in mapping} if include_pending else set()
            pending = _pending(con, mapping, occupied, revision) if include_pending else {}
            return Snapshot("ready", effective, pending, invalid, revision)
    except (OSError, sqlite3.Error, ValueError, TypeError, RecursionError):
        return Snapshot("unavailable")
