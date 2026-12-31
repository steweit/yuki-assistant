-- Yuki Games 0.7.0 - schema 1; eseguito soltanto dall’importatore su DB nuovo.
-- Yuki Games 0.7.0, schema 1. Solo SQLite; nessun dato della collezione.
-- Eseguire esclusivamente su un nuovo database (non yuki_core.db).
PRAGMA foreign_keys=ON;
BEGIN;
PRAGMA application_id=1498762055; -- YUKG
PRAGMA user_version=1;

CREATE TABLE schema_migrations (
    version INTEGER PRIMARY KEY,
    applied_at TEXT NOT NULL
) STRICT;
INSERT INTO schema_migrations VALUES(1, strftime('%Y-%m-%dT%H:%M:%fZ','now'));

CREATE TABLE import_batches (
    id INTEGER PRIMARY KEY,
    sha256 TEXT NOT NULL UNIQUE CHECK(length(sha256)=64 AND sha256 NOT GLOB '*[^0-9a-f]*'),
    original_name TEXT NOT NULL,
    relative_path TEXT NOT NULL UNIQUE,
    byte_count INTEGER NOT NULL CHECK(byte_count>=0),
    row_count INTEGER NOT NULL CHECK(row_count>=0),
    imported_at TEXT NOT NULL
) STRICT;
CREATE TABLE import_rows (
    batch_id INTEGER NOT NULL REFERENCES import_batches(id),
    row_no INTEGER NOT NULL CHECK(row_no>0), -- numero logico del record, senza intestazione
    personal_id_raw TEXT NOT NULL,
    code_raw TEXT NOT NULL,
    platform_raw TEXT NOT NULL,
    title_en_raw TEXT NOT NULL,
    title_ja_raw TEXT NOT NULL,
    genre_raw TEXT NOT NULL,
    languages_raw TEXT NOT NULL,
    PRIMARY KEY(batch_id,row_no),
    UNIQUE(batch_id,personal_id_raw)
) STRICT;

CREATE TABLE platforms (
    id TEXT PRIMARY KEY, -- es. ps2, ps2_jp, epic_pc
    label TEXT NOT NULL UNIQUE,
    family TEXT NOT NULL, -- es. ps2, pc; unknown se non accertata
    note TEXT NOT NULL DEFAULT ''
) STRICT;
CREATE TABLE platform_aliases (
    alias_norm TEXT PRIMARY KEY,
    platform_id TEXT NOT NULL REFERENCES platforms(id),
    label TEXT NOT NULL
) STRICT;

CREATE TABLE collection_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT CHECK(id>0),
    initial_batch_id INTEGER,
    initial_row_no INTEGER,
    platform_id TEXT NOT NULL REFERENCES platforms(id),
    code TEXT,
    title_en TEXT,
    title_ja TEXT,
    code_norm TEXT NOT NULL DEFAULT '',
    title_en_norm TEXT NOT NULL DEFAULT '',
    title_ja_norm TEXT NOT NULL DEFAULT '',
    -- Confermare solo manualmente; altrimenti unknown; il CSV produce indizi separati.
    medium_confirmed TEXT NOT NULL DEFAULT 'unknown'
        CHECK(medium_confirmed IN ('unknown','physical','digital')),
    state TEXT NOT NULL DEFAULT 'owned' CHECK(state IN ('owned','archived')),
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    CHECK(coalesce(length(trim(title_en)),0)>0 OR coalesce(length(trim(title_ja)),0)>0),
    CHECK((initial_batch_id IS NULL)=(initial_row_no IS NULL)),
    FOREIGN KEY(initial_batch_id,initial_row_no) REFERENCES import_rows(batch_id,row_no),
    UNIQUE(initial_batch_id,initial_row_no)
) STRICT;
CREATE INDEX items_platform ON collection_items(state,platform_id);
CREATE INDEX items_code ON collection_items(code_norm);
CREATE INDEX items_title_en ON collection_items(title_en_norm);
CREATE INDEX items_title_ja ON collection_items(title_ja_norm);

-- Alias verificati/approvati, non sinonimi dedotti automaticamente.
CREATE TABLE title_aliases (
    id INTEGER PRIMARY KEY,
    item_id INTEGER NOT NULL REFERENCES collection_items(id),
    alias TEXT NOT NULL,
    alias_norm TEXT NOT NULL,
    provenance TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(item_id,alias_norm)
) STRICT;
CREATE INDEX aliases_lookup ON title_aliases(alias_norm);

-- Vocabolario comune, da costruire dopo la revisione delle 392 etichette.
CREATE TABLE metadata_terms (
    kind TEXT NOT NULL CHECK(kind IN ('genre','language')),
    term_key TEXT NOT NULL,
    label TEXT NOT NULL,
    PRIMARY KEY(kind,term_key)
) STRICT;
CREATE TABLE metadata_claims (
    id INTEGER PRIMARY KEY,
    item_id INTEGER NOT NULL REFERENCES collection_items(id),
    kind TEXT NOT NULL,
    term_key TEXT NOT NULL,
    scope TEXT NOT NULL CHECK(scope IN ('genre','availability','text','audio','unknown')),
    state TEXT NOT NULL CHECK(state IN ('proposed','confirmed','rejected','superseded')),
    source_kind TEXT NOT NULL CHECK(source_kind IN ('legacy','manual','web','external_catalog')),
    source_ref TEXT NOT NULL CHECK(length(trim(source_ref))>0),
    created_at TEXT NOT NULL,
    confirmed_at TEXT,
    confirmed_by TEXT,
    note TEXT NOT NULL DEFAULT '',
    FOREIGN KEY(kind,term_key) REFERENCES metadata_terms(kind,term_key),
    CHECK((kind='genre' AND scope='genre') OR (kind='language' AND scope<>'genre')),
    CHECK(state<>'confirmed' OR (confirmed_at IS NOT NULL AND confirmed_by IS NOT NULL))
) STRICT;
CREATE UNIQUE INDEX one_live_claim ON metadata_claims(item_id,kind,term_key,scope)
    WHERE state IN ('proposed','confirmed');
CREATE INDEX claim_query ON metadata_claims(kind,term_key,scope,state,item_id);

-- Foto e copertine: solo metadati in SQLite. File locali esterni.
CREATE TABLE item_assets (
    id INTEGER PRIMARY KEY,
    item_id INTEGER NOT NULL REFERENCES collection_items(id),
    role TEXT NOT NULL CHECK(role IN ('cover','personal_photo','screenshot','other')),
    relative_path TEXT NOT NULL UNIQUE,
    sha256 TEXT NOT NULL CHECK(length(sha256)=64 AND sha256 NOT GLOB '*[^0-9a-f]*'),
    media_type TEXT NOT NULL,
    byte_count INTEGER NOT NULL CHECK(byte_count>=0),
    provenance TEXT NOT NULL,
    created_at TEXT NOT NULL
) STRICT;
CREATE INDEX assets_item ON item_assets(item_id);

CREATE TABLE audit_log (
    id INTEGER PRIMARY KEY,
    at TEXT NOT NULL,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    item_id INTEGER REFERENCES collection_items(id),
    batch_id INTEGER REFERENCES import_batches(id),
    details_json TEXT NOT NULL CHECK(json_valid(details_json))
) STRICT;
CREATE INDEX audit_item ON audit_log(item_id,at);
-- L'applicazione scrive l'audit nello stesso TX delle mutazioni; la GUI è in sola lettura.
CREATE TRIGGER raw_rows_no_update BEFORE UPDATE ON import_rows
BEGIN SELECT RAISE(ABORT,'Import originale immutabile'); END;
CREATE TRIGGER raw_rows_no_delete BEFORE DELETE ON import_rows
BEGIN SELECT RAISE(ABORT,'Import originale immutabile'); END;
CREATE TRIGGER raw_batch_no_update BEFORE UPDATE ON import_batches
BEGIN SELECT RAISE(ABORT,'Lotto originale immutabile'); END;
CREATE TRIGGER raw_batch_no_delete BEFORE DELETE ON import_batches
BEGIN SELECT RAISE(ABORT,'Lotto originale immutabile'); END;
CREATE TRIGGER item_no_delete BEFORE DELETE ON collection_items
BEGIN SELECT RAISE(ABORT,'Archiviare, non cancellare'); END;
CREATE TRIGGER item_identity_immutable BEFORE UPDATE OF id,initial_batch_id,initial_row_no ON collection_items
WHEN OLD.id IS NOT NEW.id OR OLD.initial_batch_id IS NOT NEW.initial_batch_id OR OLD.initial_row_no IS NOT NEW.initial_row_no
BEGIN SELECT RAISE(ABORT,'Identita e origine immutabili'); END;
CREATE TRIGGER audit_no_update BEFORE UPDATE ON audit_log
BEGIN SELECT RAISE(ABORT,'Registro immutabile'); END;
CREATE TRIGGER audit_no_delete BEFORE DELETE ON audit_log
BEGIN SELECT RAISE(ABORT,'Registro immutabile'); END;

CREATE VIEW v_collection AS
SELECT i.id, i.code, p.label AS platform, p.family, i.title_en, i.title_ja,
       i.state, i.medium_confirmed,
       CASE WHEN i.medium_confirmed<>'unknown' THEN i.medium_confirmed
            WHEN i.code_norm IN ('online only','store ita','store jp') THEN 'digital_hint'
            ELSE 'unknown' END AS medium_status,
       r.genre_raw AS legacy_genre, r.languages_raw AS legacy_languages,
       r.platform_raw AS original_platform, i.note,
       i.initial_batch_id,i.initial_row_no,i.created_at,i.updated_at
FROM collection_items i JOIN platforms p ON p.id=i.platform_id
LEFT JOIN import_rows r ON r.batch_id=i.initial_batch_id AND r.row_no=i.initial_row_no;
CREATE VIEW v_owned AS SELECT * FROM v_collection WHERE state='owned';

-- Regole di validazione di percorso, indici normalizzati e audit sono
-- responsabilità del servizio Python. Nessuna funzione globale SQLite custom:
-- il DB resta consultabile con DB Browser. Nessuna scrittura SQL da Qwen.
COMMIT;
