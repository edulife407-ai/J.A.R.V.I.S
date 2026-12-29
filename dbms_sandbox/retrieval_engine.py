# dbms_sandbox/retrieval_engine.py
"""
JARVIS DBMS PHASE 3 — ZERO-RAM SQLITE FTS5 RETRIEVAL & WEIGHTED RANKING ENGINE.
- Searches memories (memories_fts) and episodic transcripts (messages_fts)
- Applies hard SQL filters (status, sensitivity, expiry, kind, time range) BEFORE ranking
- Transparent weighted scoring: BM25 + token coverage + confidence + recency + provenance
- Rebuildable derived index: rebuild_indexes() & check_index_integrity()
- Fallback Switch: ENABLE_FTS5_SEARCH -> drops cleanly to parameterized SQL LIKE/recent lookup
"""
import re
import time
import sqlite3
from datetime import datetime, timezone

from db_engine import JarvisDB, utc_now

STOP_WORDS = {
    "a", "an", "and", "are", "as", "at", "be", "been", "being", "by", "can", "could",
    "did", "do", "does", "for", "from", "had", "has", "have", "how", "i", "if", "in",
    "into", "is", "it", "its", "just", "me", "my", "near", "not", "of", "on", "or",
    "our", "should", "so", "that", "the", "their", "them", "there", "these", "they",
    "this", "to", "us", "was", "we", "were", "what", "when", "where", "which", "who",
    "why", "will", "with", "would", "you", "your",
    "up", "down", "out", "off", "over", "more", "some", "very",
    "also", "then", "than", "here", "tell", "about", "please",
}


def extract_query_tokens(raw_query: str) -> list[str]:
    """Splits a natural-language query into clean alphanumeric tokens safe for FTS5."""
    raw_tokens = re.findall(r"[a-zA-Z0-9]+", (raw_query or "").lower())
    filtered = [t for t in raw_tokens if len(t) >= 2 and t not in STOP_WORDS]
    if not filtered:
        filtered = [t for t in raw_tokens if t not in {"and", "or", "not", "near"}]
    seen = set()
    out = []
    for tok in filtered:
        if tok not in seen:
            seen.add(tok)
            out.append(tok)
    return out[:12]


def build_fts5_match_expr(tokens: list[str]) -> str:
    """
    Quotes every token safely so paths (D:\\Jarvis_Files), versions (X2.6-4B),
    and punctuation never cause FTS5 syntax errors. Uses prefix matching for 3+ char words.
    """
    parts = []
    for tok in tokens:
        if len(tok) >= 3:
            parts.append(f'"{tok}"*')
        else:
            parts.append(f'"{tok}"')
    return " OR ".join(parts)


def _recency_score(iso_ts: str | None, now_dt: datetime) -> float:
    if not iso_ts:
        return 0.5
    try:
        dt = datetime.fromisoformat(iso_ts.replace("Z", "+00:00"))
        age_days = max(0.0, (now_dt - dt).total_seconds() / 86400.0)
        return 1.0 / (1.0 + (age_days / 30.0))
    except Exception:
        return 0.5


def _source_quality_score(source_msg_id: str | None, source_evt_id: str | None) -> float:
    if source_msg_id and source_evt_id:
        return 1.0
    if source_msg_id or source_evt_id:
        return 0.85
    return 0.50


class RetrievalEngine:
    def __init__(self, db: JarvisDB):
        self.db = db
        self.switchboard = db.switchboard

    def _can_read_db(self) -> bool:
        return (
            self.switchboard.is_enabled("ENABLE_DB_PERSISTENCE")
            and self.switchboard.is_enabled("ENABLE_LONG_TERM_MEMORY")
        )

    # -----------------------------------------------------------------
    # 1. MEMORY SEARCH (FTS5 PRIMARY -> SQL FALLBACK)
    # -----------------------------------------------------------------
    def search_memories(
        self,
        query: str,
        limit: int = 8,
        candidate_pool: int = 30,
        kinds: tuple[str, ...] | None = None,
        statuses: tuple[str, ...] = ("active",),
        include_sensitive: bool = False,
        since_iso: str | None = None,
        until_iso: str | None = None,
    ) -> dict:
        t0 = time.perf_counter()

        if not self._can_read_db():
            return {
                "engine": "disabled",
                "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2),
                "query_tokens": [],
                "results": [],
            }

        tokens = extract_query_tokens(query)
        now_iso = utc_now()
        now_dt = datetime.now(timezone.utc)

        if not tokens:
            rows = self._sql_fallback_memories(
                tokens=[],
                limit=limit,
                kinds=kinds,
                statuses=statuses,
                include_sensitive=include_sensitive,
                since_iso=since_iso,
                until_iso=until_iso,
                now_iso=now_iso,
            )
            return {
                "engine": "sql_recent",
                "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2),
                "query_tokens": [],
                "results": rows,
            }

        if self.switchboard.is_enabled("ENABLE_FTS5_SEARCH"):
            try:
                match_expr = build_fts5_match_expr(tokens)
                where_clauses, params = self._build_memory_hard_filters(
                    kinds=kinds,
                    statuses=statuses,
                    include_sensitive=include_sensitive,
                    since_iso=since_iso,
                    until_iso=until_iso,
                    now_iso=now_iso,
                )
                sql = f"""
                    SELECT
                        m.id, m.kind, m.subject, m.content, m.normalized_key,
                        m.confidence, m.sensitivity, m.status,
                        m.source_message_id, m.source_event_id,
                        m.expires_at, m.created_at, m.updated_at,
                        bm25(memories_fts, 2.0, 1.0, 1.5) AS bm25_score
                    FROM memories_fts
                    JOIN memories m ON m.rowid = memories_fts.rowid
                    WHERE memories_fts MATCH ?
                      AND {' AND '.join(where_clauses)}
                    ORDER BY bm25_score ASC
                    LIMIT ?
                """
                with self.db.connect() as conn:
                    raw_rows = conn.execute(sql, [match_expr] + params + [int(candidate_pool)]).fetchall()

                self.switchboard.record_success("ENABLE_FTS5_SEARCH")
                ranked = self._rank_candidates([dict(r) for r in raw_rows], tokens, now_dt)[: int(limit)]
                return {
                    "engine": "fts5",
                    "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2),
                    "query_tokens": tokens,
                    "results": ranked,
                }
            except sqlite3.Error as e:
                self.switchboard.record_failure("ENABLE_FTS5_SEARCH", str(e))

        fallback_rows = self._sql_fallback_memories(
            tokens=tokens,
            limit=limit,
            kinds=kinds,
            statuses=statuses,
            include_sensitive=include_sensitive,
            since_iso=since_iso,
            until_iso=until_iso,
            now_iso=now_iso,
        )
        ranked_fb = self._rank_candidates(fallback_rows, tokens, now_dt)[: int(limit)]
        return {
            "engine": "sql_fallback",
            "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2),
            "query_tokens": tokens,
            "results": ranked_fb,
        }

    def _build_memory_hard_filters(
        self,
        kinds: tuple[str, ...] | None,
        statuses: tuple[str, ...],
        include_sensitive: bool,
        since_iso: str | None,
        until_iso: str | None,
        now_iso: str,
    ) -> tuple[list[str], list]:
        clauses = []
        params: list = []

        if statuses:
            st_placeholders = ",".join("?" for _ in statuses)
            clauses.append(f"m.status IN ({st_placeholders})")
            params.extend(statuses)
        else:
            clauses.append("1 = 0")

        # Never leak expired memories even before the next sweep runs
        clauses.append("(m.expires_at IS NULL OR m.expires_at > ?)")
        params.append(now_iso)

        if not include_sensitive:
            clauses.append("m.sensitivity = 'normal'")

        if kinds:
            k_placeholders = ",".join("?" for _ in kinds)
            clauses.append(f"m.kind IN ({k_placeholders})")
            params.extend(kinds)

        if since_iso:
            clauses.append("m.created_at >= ?")
            params.append(since_iso)
        if until_iso:
            clauses.append("m.created_at <= ?")
            params.append(until_iso)

        return clauses, params

    def _sql_fallback_memories(
        self,
        tokens: list[str],
        limit: int,
        kinds: tuple[str, ...] | None,
        statuses: tuple[str, ...],
        include_sensitive: bool,
        since_iso: str | None,
        until_iso: str | None,
        now_iso: str,
    ) -> list[dict]:
        where_clauses, params = self._build_memory_hard_filters(
            kinds=kinds,
            statuses=statuses,
            include_sensitive=include_sensitive,
            since_iso=since_iso,
            until_iso=until_iso,
            now_iso=now_iso,
        )

        if tokens:
            like_parts = []
            for tok in tokens[:6]:
                like_parts.append(
                    "(LOWER(COALESCE(m.subject,'')) LIKE ? OR LOWER(m.content) LIKE ? OR LOWER(COALESCE(m.normalized_key,'')) LIKE ?)"
                )
                pat = f"%{tok}%"
                params.extend([pat, pat, pat])
            where_clauses.append("(" + " OR ".join(like_parts) + ")")

        sql = f"""
            SELECT
                m.id, m.kind, m.subject, m.content, m.normalized_key,
                m.confidence, m.sensitivity, m.status,
                m.source_message_id, m.source_event_id,
                m.expires_at, m.created_at, m.updated_at,
                0.0 AS bm25_score
            FROM memories m
            WHERE {' AND '.join(where_clauses)}
            ORDER BY m.updated_at DESC
            LIMIT ?
        """
        try:
            with self.db.connect() as conn:
                rows = conn.execute(sql, params + [max(int(limit) * 3, 25)]).fetchall()
            return [dict(r) for r in rows]
        except sqlite3.Error:
            return []

    def _rank_candidates(self, rows: list[dict], tokens: list[str], now_dt: datetime) -> list[dict]:
        if not rows:
            return []

        # SQLite FTS5 bm25() is negative (more negative = stronger match)
        raw_bm25 = [max(0.0, -float(r.get("bm25_score") or 0.0)) for r in rows]
        max_bm25 = max(raw_bm25) if raw_bm25 else 0.0

        scored = []
        for row, rel in zip(rows, raw_bm25):
            haystack = f"{row.get('subject') or ''} {row.get('content') or ''} {row.get('normalized_key') or ''}".lower()
            if tokens:
                hits = sum(
                    1 for t in tokens
                    if (t in haystack) or (len(t) >= 4 and t[:4] in haystack)
                )
                overlap = hits / len(tokens)
                # Only drop 0-hit rows on plain SQL fallback; preserve FTS5 Porter-stemmed hits when max_bm25 > 0
                if max_bm25 == 0 and hits == 0:
                    continue
                if max_bm25 == 0 and len(tokens) >= 2 and overlap < 0.34 and hits < 2:
                    continue
            else:
                overlap = 0.0

            bm25_norm = (rel / max_bm25) if max_bm25 > 0 else 0.0
            kw_score = (0.60 * bm25_norm + 0.40 * overlap) if max_bm25 > 0 else overlap

            conf_score = max(0.0, min(1.0, float(row.get("confidence") or 0.5)))
            rec_score = _recency_score(row.get("updated_at") or row.get("created_at"), now_dt)
            src_score = _source_quality_score(row.get("source_message_id"), row.get("source_event_id"))

            final_score = round(
                0.55 * kw_score
                + 0.20 * conf_score
                + 0.15 * rec_score
                + 0.10 * src_score,
                4,
            )

            item = dict(row)
            item["score"] = final_score
            item["score_breakdown"] = {
                "keyword": round(kw_score, 3),
                "confidence": round(conf_score, 3),
                "recency": round(rec_score, 3),
                "source_quality": round(src_score, 3),
            }
            scored.append(item)

        scored.sort(key=lambda x: (-x["score"], -(x.get("confidence") or 0.0)))
        return scored

    # -----------------------------------------------------------------
    # 2. EPISODIC TRANSCRIPT SEARCH (messages_fts -> SQL FALLBACK)
    # -----------------------------------------------------------------
    def search_messages(
        self,
        query: str,
        conversation_id: str | None = None,
        limit: int = 10,
    ) -> dict:
        t0 = time.perf_counter()
        if not self.switchboard.is_enabled("ENABLE_DB_PERSISTENCE"):
            return {"engine": "disabled", "latency_ms": 0.0, "results": []}

        tokens = extract_query_tokens(query)
        if not tokens:
            return {"engine": "empty_query", "latency_ms": 0.0, "results": []}

        if self.switchboard.is_enabled("ENABLE_FTS5_SEARCH"):
            try:
                match_expr = build_fts5_match_expr(tokens)
                params: list = [match_expr]
                conv_clause = ""
                if conversation_id:
                    conv_clause = "AND msg.conversation_id = ?"
                    params.append(conversation_id)
                params.append(int(limit))

                sql = f"""
                    SELECT
                        msg.id, msg.conversation_id, msg.role, msg.content, msg.created_at,
                        bm25(messages_fts) AS bm25_score
                    FROM messages_fts
                    JOIN messages msg ON msg.rowid = messages_fts.rowid
                    WHERE messages_fts MATCH ?
                      {conv_clause}
                    ORDER BY bm25_score ASC
                    LIMIT ?
                """
                with self.db.connect() as conn:
                    rows = conn.execute(sql, params).fetchall()
                self.switchboard.record_success("ENABLE_FTS5_SEARCH")
                return {
                    "engine": "fts5",
                    "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2),
                    "results": [dict(r) for r in rows],
                }
            except sqlite3.Error as e:
                self.switchboard.record_failure("ENABLE_FTS5_SEARCH", str(e))

        # Parameterized SQL fallback
        like_clauses = ["LOWER(content) LIKE ?" for _ in tokens[:6]]
        params = [f"%{t}%" for t in tokens[:6]]
        conv_clause = ""
        if conversation_id:
            conv_clause = "AND conversation_id = ?"
            params.append(conversation_id)
        params.append(int(limit))

        try:
            with self.db.connect() as conn:
                rows = conn.execute(
                    f"""
                    SELECT id, conversation_id, role, content, created_at
                    FROM messages
                    WHERE ({' OR '.join(like_clauses)}) {conv_clause}
                    ORDER BY created_at DESC
                    LIMIT ?
                    """,
                    params,
                ).fetchall()
            return {
                "engine": "sql_fallback",
                "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2),
                "results": [dict(r) for r in rows],
            }
        except sqlite3.Error:
            return {
                "engine": "sql_fallback_error",
                "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2),
                "results": [],
            }

    # -----------------------------------------------------------------
    # 3. REBUILDABLE DERIVED INDEX OPERATIONS
    # -----------------------------------------------------------------
    def rebuild_indexes(self) -> bool:
        with self.db.connect() as conn:
            conn.execute("INSERT INTO memories_fts(memories_fts) VALUES('rebuild');")
            conn.execute("INSERT INTO messages_fts(messages_fts) VALUES('rebuild');")
        return True

    def check_index_integrity(self) -> bool:
        try:
            with self.db.connect() as conn:
                conn.execute("INSERT INTO memories_fts(memories_fts) VALUES('integrity-check');")
                conn.execute("INSERT INTO messages_fts(messages_fts) VALUES('integrity-check');")
            return True
        except sqlite3.Error:
            return False
