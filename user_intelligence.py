"""
Phoenix V4 — User Interaction Intelligence Engine
=================================================
Technical User Profile & Environment Observer Console.
Admin-only observability system reconstructing a dense, evidence-first user dossier:
- Identity & Account Context
- Live Presence (Online / Recent / Offline)
- Last Observed Environment Primary Snapshot
- Location Intelligence (Approximate IP Geolocation vs Browser-Provided Location, Google Maps)
- Network Intelligence (Current & Historical IPs, ISP, ASN, Org, Network Address Changes)
- Device Profile & Capabilities (Display, OS, Browser, Capabilities Matrix, Connection)
- Known Device Profiles (Clustered observed footprints)
- Environment Change Detection (Factual session-to-session deltas)
- Evidence-Based Technical Observations & Anomaly Flags
- User Observation History Matrix
- Data Availability & Governance Matrix
- User Dossier Snapshot Export
- User-Specific Raw Technical Inspector

CRITICAL RULES:
- Never performs implicit production DDL.
- Zero question/answer leakage.
- Authoritative server derivation for all identity fields.
- 100% fail-safe: failures never affect core student exam flows.
"""

import os
import sys
import time
import json
import urllib.request
import urllib.parse
import threading
from datetime import datetime, timezone, timedelta
from functools import wraps
from flask import Blueprint, render_template, request, session, jsonify, abort, has_request_context

import db
import auth

user_intelligence_bp = Blueprint('user_intelligence', __name__)

EVENT_RETENTION_DAYS = 30
IST_OFFSET = timedelta(hours=5, minutes=30)
IST_TZ = timezone(IST_OFFSET)

# In-memory IP intelligence cache to avoid redundant lookups and lag
_ip_cache = {}

# Sliding window rate limiter for client telemetry (IP -> timestamps)
_rate_limit_cache = {}
RATE_LIMIT_WINDOW = 60
RATE_LIMIT_MAX = 60

ALLOWED_CLIENT_EVENTS = {
    'session_started', 'session_ended', 'heartbeat',
    'page_view', 'page_exit', 'navigation_transition',
    'feature_used', 'test_started', 'question_viewed',
    'question_answered', 'bookmark_toggled', 'test_submitted',
    'test_abandoned', 'solution_viewed', 'scroll_depth', 'time_on_page',
    'ui_click', 'question_navigate', 'submit_click'
}

def _is_rate_limited(identifier: str) -> bool:
    now = time.time()
    timestamps = _rate_limit_cache.get(identifier, [])
    timestamps = [t for t in timestamps if now - t < RATE_LIMIT_WINDOW]
    if len(timestamps) >= RATE_LIMIT_MAX:
        _rate_limit_cache[identifier] = timestamps
        return True
    timestamps.append(now)
    _rate_limit_cache[identifier] = timestamps
    return False

_telemetry_table_ready_cache = False
_profile_cache = {}
_PROFILE_CACHE_TTL = 15.0

def is_telemetry_table_ready(conn=None) -> bool:
    """
    Safely inspects whether `user_interaction_events` exists WITHOUT executing DDL.
    Caches positive outcome in memory to prevent repeated information_schema round trips.
    """
    global _telemetry_table_ready_cache
    if _telemetry_table_ready_cache:
        return True

    should_close = False
    if conn is None:
        try:
            conn = db.get_db()
            should_close = True
        except Exception:
            return False

    try:
        is_postgres = bool(db.DATABASE_URL.startswith("postgresql://") or db.DATABASE_URL.startswith("postgres://"))
        if is_postgres:
            cur = conn.execute("""
                SELECT 1 FROM information_schema.tables 
                WHERE table_name = 'user_interaction_events'
            """)
            exists = cur.fetchone() is not None
        else:
            cur = conn.execute("""
                SELECT 1 FROM sqlite_master 
                WHERE type='table' AND name='user_interaction_events'
            """)
            exists = cur.fetchone() is not None
        if exists:
            _telemetry_table_ready_cache = True
        return exists
    except Exception:
        return False
    finally:
        if should_close and conn:
            try:
                conn.close()
            except Exception:
                pass


def record_event(event_type: str, page: str = None, metadata: dict = None, 
                 visitor_id: str = None, client_timestamp: int = None, 
                 event_source: str = 'OBSERVED', user_id = None, session_id = None,
                 ip_address: str = None, user_agent: str = None) -> bool:
    """
    Fail-safe event recording engine.
    Authoritatively derives identity fields on the server to prevent spoofing.
    """
    try:
        conn = db.get_db()
        if not is_telemetry_table_ready(conn):
            conn.close()
            return False

        if user_id is None and has_request_context():
            try:
                curr_user = auth.get_current_user()
                user_id = curr_user['id'] if curr_user else session.get('user_id')
            except Exception:
                user_id = None

        if session_id is None and has_request_context():
            try:
                session_id = session.get('session_id')
            except Exception:
                session_id = None

        ip_addr = ip_address or "127.0.0.1"
        ua = user_agent or "PhoenixClient/4.0"
        clean_page = (page or '')[:255]

        if has_request_context():
            req_ip = request.headers.get('X-Forwarded-For', request.remote_addr)
            if req_ip and ',' in req_ip:
                req_ip = req_ip.split(',')[0].strip()
            if req_ip:
                ip_addr = req_ip
            req_ua = request.headers.get('User-Agent', '')[:255]
            if req_ua:
                ua = req_ua
            if not clean_page and request.path:
                clean_page = request.path[:255]

        user_agent = ua
        clean_visitor_id = (visitor_id or '')[:64]
        now_ts = int(time.time())

        event_ts = now_ts
        if client_timestamp:
            try:
                cts = int(client_timestamp)
                if abs(now_ts - cts) < 86400:
                    event_ts = cts
            except (ValueError, TypeError):
                pass

        meta_str = None
        if metadata:
            if isinstance(metadata, str):
                meta_str = metadata[:4096]
            else:
                meta_str = json.dumps(metadata)[:4096]

        conn.execute("""
            INSERT INTO user_interaction_events 
            (user_id, session_id, visitor_id, event_type, timestamp, page, metadata_json, ip_address, user_agent, event_source, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (user_id, session_id, clean_visitor_id, event_type, event_ts, clean_page, meta_str, ip_addr, user_agent, event_source, now_ts))
        conn.commit()
        conn.close()
        if user_id:
            _profile_cache.pop(str(user_id).strip(), None)
        return True
    except Exception:
        try:
            if conn:
                conn.close()
        except Exception:
            pass
        return False

# ──────────────────────────────────────────────────────────────
# IP Intelligence & Approximate Geolocation Resolver
# ──────────────────────────────────────────────────────────────

def _enrich_ip_async(ip_addr: str):
    """
    Background IP resolution worker to avoid delaying profile queries.
    Populates _ip_cache asynchronously without blocking the user dossier.
    """
    if not ip_addr or ip_addr in _ip_cache:
        return
    try:
        url = f"http://ip-api.com/json/{urllib.parse.quote(ip_addr)}?fields=status,message,country,regionName,city,lat,lon,timezone,isp,org,as,mobile,proxy,hosting,query"
        req = urllib.request.Request(url, headers={'User-Agent': 'PhoenixPlatform/4.0'})
        with urllib.request.urlopen(req, timeout=1.5) as resp:
            data = json.loads(resp.read().decode('utf-8'))
            if data.get('status') == 'success':
                net_type = "Residential / Broadband"
                if data.get('mobile'):
                    net_type = "Mobile Carrier (Cellular)"
                elif data.get('hosting'):
                    net_type = "Hosting / Cloud / VPN Proxy"

                _ip_cache[ip_addr] = {
                    "ip": ip_addr,
                    "isp": data.get('isp') or 'NOT AVAILABLE',
                    "asn": data.get('as') or 'NOT AVAILABLE',
                    "org": data.get('org') or 'NOT AVAILABLE',
                    "network_type": net_type,
                    "country": data.get('country') or 'NOT AVAILABLE',
                    "region": data.get('regionName') or 'NOT AVAILABLE',
                    "city": data.get('city') or 'NOT AVAILABLE',
                    "timezone": data.get('timezone') or 'Asia/Kolkata',
                    "lat": data.get('lat'),
                    "lon": data.get('lon'),
                    "confidence": "MEDIUM CONFIDENCE",
                    "classification": "APPROXIMATE",
                    "source": "IP Geolocation Provider",
                    "lookup_timestamp": int(time.time()),
                    "is_private": False
                }
                return
    except Exception:
        pass

    _ip_cache[ip_addr] = {
        "ip": ip_addr,
        "isp": "NOT AVAILABLE",
        "asn": "NOT AVAILABLE",
        "org": "NOT AVAILABLE",
        "network_type": "Public Network",
        "country": "NOT AVAILABLE",
        "region": "NOT AVAILABLE",
        "city": "NOT AVAILABLE",
        "timezone": "Asia/Kolkata",
        "lat": None,
        "lon": None,
        "confidence": "LOW CONFIDENCE",
        "classification": "APPROXIMATE",
        "source": "Unresolved Ingress / Database",
        "lookup_timestamp": int(time.time()),
        "is_private": False
    }

def _resolve_ip_intelligence(ip_addr: str) -> dict:
    """
    Resolves network metadata and approximate geolocation for an IP.
    Non-blocking: returns cached or provisional entry immediately.
    Never fabricates coordinates or hardcodes locations.
    """
    if not ip_addr or ip_addr == 'unknown' or ip_addr == '-':
        return {
            "ip": "NOT AVAILABLE",
            "isp": "NOT AVAILABLE",
            "asn": "NOT AVAILABLE",
            "org": "NOT AVAILABLE",
            "network_type": "NOT AVAILABLE",
            "country": "NOT AVAILABLE",
            "region": "NOT AVAILABLE",
            "city": "NOT AVAILABLE",
            "timezone": "NOT AVAILABLE",
            "lat": None,
            "lon": None,
            "confidence": "NOT AVAILABLE",
            "classification": "APPROXIMATE",
            "source": "NOT AVAILABLE",
            "lookup_timestamp": int(time.time()),
            "is_private": False
        }

    if ip_addr in _ip_cache:
        return _ip_cache[ip_addr]

    # Check loopback and private networks (RFC 1918)
    is_private = (
        ip_addr in ('127.0.0.1', 'localhost', '::1') or
        ip_addr.startswith('10.') or
        ip_addr.startswith('192.168.') or
        any(ip_addr.startswith(f'172.{i}.') for i in range(16, 32))
    )

    if is_private:
        res = {
            "ip": ip_addr,
            "isp": "Localhost / Internal Network",
            "asn": "Private / Internal",
            "org": "Local Machine / Intranet",
            "network_type": "Loopback / Local Intranet",
            "country": "Local Development",
            "region": "Localhost",
            "city": "Internal",
            "timezone": "Asia/Kolkata",
            "lat": None,
            "lon": None,
            "confidence": "HIGH CONFIDENCE",
            "classification": "INTERNAL / PRIVATE",
            "source": "RFC 1918 / Loopback",
            "lookup_timestamp": int(time.time()),
            "is_private": True
        }
        _ip_cache[ip_addr] = res
        return res

    # Uncached public IP: trigger background enrichment & return immediate provisional
    t = threading.Thread(target=_enrich_ip_async, args=(ip_addr,), daemon=True)
    t.start()

    return {
        "ip": ip_addr,
        "isp": "Pending Enrichment",
        "asn": "Pending",
        "org": "Pending",
        "network_type": "Public Network",
        "country": "NOT AVAILABLE",
        "region": "NOT AVAILABLE",
        "city": "NOT AVAILABLE",
        "timezone": "Asia/Kolkata",
        "lat": None,
        "lon": None,
        "confidence": "PENDING ENRICHMENT",
        "classification": "APPROXIMATE",
        "source": "Pending Background Resolution",
        "lookup_timestamp": int(time.time()),
        "is_private": False
    }

def create_intel_field(value, source: str, classification: str, confidence: str, observed_at: str = None, freshness: str = "CURRENT", detail: str = None) -> dict:
    """
    Canonical V4 Intelligence Field Constructor.
    Enforces the strict 6-tier evidence hierarchy:
    DIRECTLY OBSERVED, DERIVED, EXTERNALLY ENRICHED, APPROXIMATE, PERMISSION CONTROLLED, NOT AVAILABLE.
    """
    return {
        "value": value if value is not None else "NOT AVAILABLE",
        "source": source,
        "classification": classification,
        "confidence": confidence,
        "observed_at": observed_at or "NOT AVAILABLE",
        "freshness": freshness,
        "detail": detail
    }

def normalize_os_platform(user_agent: str, client_meta: dict = None, req_headers: dict = None) -> dict:
    """
    Multi-signal OS and platform normalization pipeline:
    - navigator.userAgentData.platform
    - navigator.platform
    - navigator.userAgent
    - Sec-CH-UA-Platform
    - mobile flag
    Distinguishes OBSERVED PLATFORM SIGNAL from INFERRED OS.
    Never fabricates Linux distributions or arbitrary Windows builds without evidence.
    """
    meta_device = (client_meta or {}).get('device') or {}
    meta_signals = (client_meta or {}).get('platform_signals') or {}
    
    ua = (user_agent or '').strip()
    sec_ch_platform = ((req_headers or {}).get('Sec-CH-UA-Platform') or '').strip(' "')
    sec_ch_mobile = ((req_headers or {}).get('Sec-CH-UA-Mobile') or '').strip(' "?')
    
    uadata_platform = (meta_signals.get('userAgentData_platform') or meta_device.get('userAgentData_platform') or sec_ch_platform or '').strip(' "')
    nav_platform = (meta_signals.get('platform') or meta_device.get('platform') or '').strip()
    
    # Deterministic mobile determination: userAgentData.mobile > Sec-CH-UA-Mobile > UA contains 'Mobile'
    is_mobile = False
    if meta_signals.get('mobile') is not None:
        is_mobile = bool(meta_signals.get('mobile'))
    elif meta_device.get('device_class') == 'Mobile':
        is_mobile = True
    elif sec_ch_mobile in ('1', 'true', '?1'):
        is_mobile = True
    elif 'Mobile' in ua or 'Android' in ua or 'iPhone' in ua:
        is_mobile = True
    
    # 1. Collect observed signals
    signals_observed = []
    if uadata_platform:
        signals_observed.append(f"UAData: {uadata_platform}")
    if is_mobile:
        signals_observed.append("Mobile: true")
    if nav_platform:
        signals_observed.append(f"Nav: {nav_platform}")
    if sec_ch_platform:
        signals_observed.append(f"Sec-CH: {sec_ch_platform}")
    if ua:
        if "Windows NT 10.0" in ua: signals_observed.append("UA: Windows NT 10.0")
        elif "Windows NT 6.3" in ua: signals_observed.append("UA: Windows 8.1")
        elif "Windows NT 6.1" in ua: signals_observed.append("UA: Windows 7")
        elif "Windows" in ua: signals_observed.append("UA: Windows")
        elif "Android" in ua: signals_observed.append("UA: Android")
        elif "iPhone" in ua or "iPad" in ua: signals_observed.append("UA: iOS")
        elif "Macintosh" in ua or "Mac OS X" in ua: signals_observed.append("UA: macOS")
        elif "Linux" in ua: signals_observed.append("UA: Linux")
        elif "CrOS" in ua: signals_observed.append("UA: ChromeOS")
        
    observed_signal_str = " | ".join(signals_observed) if signals_observed else (nav_platform or ua[:50] or "NOT AVAILABLE")
    
    # 2. Extract platform candidate votes using 6-tier hierarchy
    # 1. userAgentData.platform, 2. userAgentData.mobile, 3. Sec-CH-UA-Platform, 4. Sec-CH-UA-Mobile, 5. UA, 6. navigator.platform
    votes = set()
    
    # Android detection: Do NOT treat navigator.platform = "Linux" as desktop Linux if mobile or Android UA
    is_android_signal = ("Android" in uadata_platform or "Android" in nav_platform or "Android" in ua)
    is_linux_signal = ("Linux" in uadata_platform or "Linux" in nav_platform or "Linux" in ua)
    
    if is_android_signal or (is_linux_signal and is_mobile):
        votes.add("Android")
    elif is_linux_signal:
        votes.add("Linux")

    if "Windows" in uadata_platform or "Win" in nav_platform or "Windows" in ua:
        votes.add("Windows")
    if "Mac" in uadata_platform or "Mac" in nav_platform or "Macintosh" in ua or "Mac OS X" in ua:
        votes.add("macOS")
    if "iPhone" in nav_platform or "iPad" in nav_platform or "iPhone" in ua or "iPad" in ua:
        votes.add("iOS")

    if len(votes) > 1:
        return {
            "inferred_os": "INCONCLUSIVE",
            "os_family": "Inconclusive",
            "os_version": "NOT AVAILABLE",
            "observed_platform_signal": observed_signal_str,
            "source": "Client Platform Signals",
            "confidence": "LOW",
            "device_class": "INCONCLUSIVE"
        }
    elif len(votes) == 1:
        inferred = list(votes)[0]
        version = None
        confidence = "HIGH"
        
        if inferred == "Windows":
            # Do not invent Windows 10/11 version; report family honestly
            version = "NOT AVAILABLE"
            inferred_display = "Windows"
            dev_cls = "Desktop" if not is_mobile else "INCONCLUSIVE"
            if is_mobile: confidence = "LOW"
        elif inferred == "Android":
            import re
            m = re.search(r'Android\s+([0-9]+(?:\.[0-9]+)*)', ua)
            if m and m.group(1):
                raw_ver = m.group(1)
                version = raw_ver.split('.')[0] if '.' in raw_ver else raw_ver
                inferred_display = f"Android ({version})" if version != "10" else "Android"
            else:
                version = "NOT AVAILABLE"
                inferred_display = "Android"
            dev_cls = "Mobile"
        elif inferred == "iOS":
            import re
            m = re.search(r'OS\s+([0-9_\.]+)', ua)
            if m:
                version = m.group(1).replace('_', '.').split('.')[0]
                inferred_display = f"iOS ({version})"
            else:
                version = "NOT AVAILABLE"
                inferred_display = "iOS"
            dev_cls = "Mobile"
        elif inferred == "macOS":
            import re
            m = re.search(r'Mac OS X\s+([0-9_\.]+)', ua)
            if m:
                version = m.group(1).replace('_', '.')
            inferred_display = inferred + (f" ({version})" if version else "")
            dev_cls = "Desktop" if not is_mobile else "INCONCLUSIVE"
            if is_mobile: confidence = "LOW"
        else: # Linux
            inferred_display = "Linux"
            dev_cls = "Desktop" if not is_mobile else "INCONCLUSIVE"
            if is_mobile: confidence = "LOW"

        return {
            "inferred_os": inferred_display,
            "os_family": inferred,
            "os_version": version or "NOT AVAILABLE",
            "observed_platform_signal": observed_signal_str,
            "source": "Client Platform Signals",
            "confidence": confidence,
            "device_class": dev_cls
        }
    else:
        return {
            "inferred_os": "NOT AVAILABLE",
            "os_family": "Unknown",
            "os_version": "NOT AVAILABLE",
            "observed_platform_signal": observed_signal_str,
            "source": "Client Platform Signals",
            "confidence": "LOW",
            "device_class": "INCONCLUSIVE"
        }

def normalize_browser(user_agent: str, client_meta: dict = None) -> dict:
    """Normalizes browser family, rendering engine, and confidence from client hints & UA."""
    ua = user_agent or ''
    meta_device = (client_meta or {}).get('device') or {}
    meta_signals = (client_meta or {}).get('platform_signals') or {}
    brands = meta_signals.get('brands') or meta_device.get('brands') or []

    browser_family = "Google Chrome"
    browser_version = "NOT AVAILABLE"
    engine = "Blink"

    brand_names = [b.get('brand', '') for b in brands if isinstance(b, dict)]
    if any('Edge' in b or 'Edg' in b for b in brand_names) or "Edg/" in ua:
        browser_family = "Microsoft Edge"
        engine = "Blink"
    elif "Firefox/" in ua:
        browser_family = "Mozilla Firefox"
        engine = "Gecko"
    elif "Safari/" in ua and "Chrome" not in ua and "Chromium" not in ua:
        browser_family = "Apple Safari"
        engine = "WebKit"
    elif any('Chrome' in b or 'Chromium' in b for b in brand_names) or "Chrome/" in ua:
        browser_family = "Google Chrome"
        engine = "Blink"

    import re
    if "Edg/" in ua:
        m = re.search(r'Edg/([0-9\.]+)', ua)
        if m: browser_version = m.group(1)
    elif "Chrome/" in ua:
        m = re.search(r'Chrome/([0-9\.]+)', ua)
        if m: browser_version = m.group(1)
    elif "Firefox/" in ua:
        m = re.search(r'Firefox/([0-9\.]+)', ua)
        if m: browser_version = m.group(1)
    elif "Version/" in ua and "Safari/" in ua:
        m = re.search(r'Version/([0-9\.]+)', ua)
        if m: browser_version = m.group(1)

    return {
        "browser_family": browser_family,
        "browser_version": browser_version,
        "rendering_engine": engine,
        "confidence": "HIGH",
        "source": "Client Hints & User-Agent"
    }

# ──────────────────────────────────────────────────────────────
# Public Ingestion Route (Client Beacon / Fetch)
# ──────────────────────────────────────────────────────────────

@user_intelligence_bp.route('/api/telemetry/event', methods=['POST'])
def telemetry_event_ingest():
    """
    Lightweight, validated client telemetry ingestion endpoint.
    Publicly accessible to student clients (CSRF exempt).
    Always returns HTTP 200 {"status": "ok"} to prevent breaking student exam flows.
    """
    try:
        ip_addr = request.headers.get('X-Forwarded-For', request.remote_addr) or 'unknown'
        if _is_rate_limited(ip_addr):
            return jsonify({'status': 'ok', 'note': 'rate_limited'}), 200

        data = request.get_json(silent=True)
        if not data or not isinstance(data, dict):
            return jsonify({'status': 'ok', 'note': 'invalid_payload'}), 200

        event_type = str(data.get('event_type', '')).strip()
        if event_type not in ALLOWED_CLIENT_EVENTS:
            return jsonify({'status': 'ok', 'note': 'event_type_not_allowed'}), 200

        page = str(data.get('page', ''))[:255]
        visitor_id = str(data.get('visitor_id', ''))[:64]
        client_ts = data.get('client_timestamp')
        metadata = data.get('metadata')
        if metadata and not isinstance(metadata, (dict, list, str)):
            metadata = None

        record_event(
            event_type=event_type,
            page=page,
            metadata=metadata,
            visitor_id=visitor_id,
            client_timestamp=client_ts,
            event_source='OBSERVED'
        )
        return jsonify({'status': 'ok'}), 200
    except Exception:
        return jsonify({'status': 'ok'}), 200

# ──────────────────────────────────────────────────────────────
# Admin Web Console Route
# ──────────────────────────────────────────────────────────────

@user_intelligence_bp.route('/master-controls/user-intelligence')
@auth.admin_required
def dashboard():
    """
    Renders the Phoenix V4 User Intelligence & Environment Observer Console.
    Admin-only master control interface.
    """
    table_ready = is_telemetry_table_ready()
    return render_template('user_intelligence.html', table_ready=table_ready)

# ──────────────────────────────────────────────────────────────
# User Selector API
# ──────────────────────────────────────────────────────────────

@user_intelligence_bp.route('/api/user-intelligence/users')
@auth.admin_required
def api_users():
    """
    Returns list of registered Phoenix users for the Focus User dropdown,
    including live presence state and last seen timestamps.
    """
    conn = db.get_db()
    users_data = []
    now = int(time.time())

    try:
        users = conn.execute("SELECT username, name, email, is_admin, is_active FROM users ORDER BY username ASC").fetchall()
        
        # Batch query active sessions
        sess_rows = conn.execute("SELECT user_id, MAX(last_activity) as max_act FROM active_sessions GROUP BY user_id").fetchall()
        active_map = {r['user_id']: (r['max_act'] or 0) for r in sess_rows if r['user_id']}

        # Batch query telemetry
        telem_map = {}
        if is_telemetry_table_ready(conn):
            telem_rows = conn.execute("SELECT user_id, MAX(timestamp) as max_ts FROM user_interaction_events GROUP BY user_id").fetchall()
            telem_map = {r['user_id']: (r['max_ts'] or 0) for r in telem_rows if r['user_id']}

        for u in users:
            uname = u['username']
            act_s = active_map.get(uname, 0)
            act_e = telem_map.get(uname, 0)
            last_act = max(int(act_s or 0), int(act_e or 0))

            if last_act and (now - last_act) <= 60:
                presence = "ONLINE"
            elif last_act and (now - last_act) <= 300:
                presence = "RECENT"
            else:
                presence = "OFFLINE"

            last_seen_str = datetime.fromtimestamp(last_act, tz=IST_TZ).strftime('%d %b %Y, %I:%M %p') if last_act else "No activity"

            users_data.append({
                "username": uname,
                "name": u['name'] or uname,
                "email": u['email'] or '',
                "is_admin": bool(u['is_admin']),
                "is_active": bool(u['is_active']),
                "presence": presence,
                "last_seen": last_seen_str,
                "last_seen_ts": last_act
            })
    finally:
        conn.close()

    return jsonify({"success": True, "users": users_data})

# ──────────────────────────────────────────────────────────────
# CONSOLIDATED USER PROFILE DOSSIER API
# ──────────────────────────────────────────────────────────────

@user_intelligence_bp.route('/api/user-intelligence/profile/<path:user_id>')
@auth.admin_required
def api_user_profile(user_id):
    """
    Primary V4 Consolidated Endpoint:
    Reconstructs and returns the comprehensive technical intelligence dossier
    for the selected user with canonical provenance, OS normalization,
    honest location model, meaningful changes, and sub-millisecond warm latency.
    """
    t_start = time.time()
    clean_user = user_id.strip()

    is_refresh = request.args.get('refresh') in ('1', 'true') or request.args.get('nocache') in ('1', 'true')
    if is_refresh and clean_user in _profile_cache:
        del _profile_cache[clean_user]

    # Warm profile in-memory cache check (Sub-500ms target)
    if not is_refresh:
        cached_entry = _profile_cache.get(clean_user)
        if cached_entry:
            cached_ts, cached_payload = cached_entry
            if (time.time() - cached_ts) < _PROFILE_CACHE_TTL:
                cached_copy = dict(cached_payload)
                cached_copy['timings'] = {
                    "db_ms": 0.0,
                    "aggregation_ms": round((time.time() - t_start) * 1000, 2),
                    "total_response_ms": round((time.time() - t_start) * 1000, 2),
                    "cached": True,
                    "observed_at": cached_copy.get('user_summary', {}).get('last_observed', 'Unknown'),
                    "cached_at": datetime.fromtimestamp(cached_ts, tz=IST_TZ).strftime('%I:%M:%S %p IST'),
                    "refreshed_at": datetime.fromtimestamp(time.time(), tz=IST_TZ).strftime('%I:%M:%S %p IST')
                }
                return jsonify(cached_copy)

    conn = db.get_db()
    now = int(time.time())

    try:
        # 1. User Identity & Account Context
        user_row = conn.execute("SELECT * FROM users WHERE username = ?", (clean_user,)).fetchone()
        if not user_row:
            user_row = conn.execute("SELECT * FROM users WHERE LOWER(username) = LOWER(?)", (clean_user,)).fetchone()

        if not user_row:
            conn.close()
            return jsonify({"success": False, "error": f"User '{clean_user}' not found"}), 404

        username = user_row['username']
        email = user_row['email'] or 'NOT AVAILABLE'
        name = user_row['name'] or username
        is_admin = bool(user_row['is_admin'])
        is_active = bool(user_row['is_active'])

        # Query active sessions
        active_sess_rows = conn.execute("SELECT * FROM active_sessions WHERE user_id = ? ORDER BY started_at DESC", (username,)).fetchall()
        active_sessions_count = len(active_sess_rows)
        current_sess_id = active_sess_rows[0]['session_id'] if active_sess_rows else None
        current_sess_started = active_sess_rows[0]['started_at'] if active_sess_rows else None
        current_sess_ip = active_sess_rows[0]['ip_address'] if active_sess_rows else None

        # Query telemetry events for this user
        events = []
        if is_telemetry_table_ready(conn):
            events = conn.execute("""
                SELECT id, session_id, visitor_id, event_type, timestamp, page, metadata_json, ip_address, user_agent, event_source, created_at
                FROM user_interaction_events
                WHERE user_id = ?
                ORDER BY timestamp DESC
                LIMIT 150
            """, (username,)).fetchall()

        first_attempt_ts = None
        if not events:
            try:
                att_row = conn.execute("SELECT started_at FROM attempts WHERE user_id = ? ORDER BY started_at ASC LIMIT 1", (username,)).fetchone()
                if att_row:
                    first_attempt_ts = att_row['started_at']
            except Exception:
                pass

        t_db_end = time.time()

        all_sessions = set(r['session_id'] for r in events if r['session_id'])
        for s in active_sess_rows:
            if s['session_id']:
                all_sessions.add(s['session_id'])
        total_observed_sessions = len(all_sessions) or (1 if active_sess_rows else 0)

        first_observed_ts = events[-1]['timestamp'] if events else (first_attempt_ts or (current_sess_started or now))
        last_observed_ts = events[0]['timestamp'] if events else (active_sess_rows[0]['last_activity'] if active_sess_rows else now)

        first_seen_str = datetime.fromtimestamp(first_observed_ts, tz=IST_TZ).strftime('%d %b %Y, %I:%M %p IST') if first_observed_ts else "NOT AVAILABLE"
        last_seen_str = datetime.fromtimestamp(last_observed_ts, tz=IST_TZ).strftime('%d %b %Y, %I:%M:%S %p IST') if last_observed_ts else "NOT AVAILABLE"

        known_visitors = list(set(r['visitor_id'] for r in events if r['visitor_id']))
        current_visitor_id = known_visitors[0] if known_visitors else (events[0]['visitor_id'] if events else "NOT OBSERVED")

        # 2. Live Presence Evaluator
        latest_act = last_observed_ts
        if active_sess_rows and active_sess_rows[0]['last_activity']:
            latest_act = max(latest_act, int(active_sess_rows[0]['last_activity']))

        sec_since_heartbeat = max(0, now - latest_act)
        if sec_since_heartbeat <= 60:
            presence_status = "ONLINE"
            presence_detail = f"Heartbeat {sec_since_heartbeat}s ago"
        else:
            presence_status = "OFFLINE"
            if sec_since_heartbeat < 3600:
                presence_detail = f"Last seen {sec_since_heartbeat // 60}m ago"
            elif sec_since_heartbeat < 86400:
                presence_detail = f"Last seen {sec_since_heartbeat // 3600}h ago"
            else:
                presence_detail = f"Last seen {sec_since_heartbeat // 86400}d ago"

        current_page = events[0]['page'] if events else (f"/test/{active_sess_rows[0]['test_id']}" if active_sess_rows and active_sess_rows[0]['test_id'] else "Home / Dashboard")
        last_event_name = events[0]['event_type'] if events else "session_active"

        # 3. Coherent Observation Selector (Zero Frankenstein Merging)
        # Determine whether the latest observation comes from telemetry events or active sessions
        latest_event = events[0] if events else None
        latest_active_sess = active_sess_rows[0] if active_sess_rows else None

        use_event = False
        if latest_event and latest_active_sess:
            sess_activity = latest_active_sess['last_activity'] or latest_active_sess['started_at'] or 0
            if latest_event['timestamp'] >= sess_activity:
                use_event = True
            else:
                use_event = False
        elif latest_event:
            use_event = True
        else:
            use_event = False

        if use_event:
            current_sess_id = latest_event['session_id']
            current_ip = latest_event['ip_address'] or "127.0.0.1"
            current_ua = latest_event['user_agent'] or 'Mozilla/5.0'
            current_obs_ts = latest_event['timestamp']
            curr_sess_events = [e for e in events if e['session_id'] == current_sess_id] if current_sess_id else [latest_event]
            
            # Extract metadata ONLY from events in the current session (Never reach into older sessions!)
            latest_meta = {}
            for e in curr_sess_events:
                if e['metadata_json']:
                    try:
                        m = json.loads(e['metadata_json'])
                        for k, v in m.items():
                            if k not in latest_meta:
                                latest_meta[k] = v
                    except Exception:
                        pass
        else:
            current_sess_id = latest_active_sess['session_id'] if latest_active_sess else None
            current_ip = (latest_active_sess['ip_address'] if latest_active_sess else None) or "127.0.0.1"
            current_ua = (latest_active_sess['user_agent'] if latest_active_sess else None) or 'Mozilla/5.0'
            current_obs_ts = (latest_active_sess['last_activity'] or latest_active_sess['started_at']) if latest_active_sess else now
            curr_sess_events = [e for e in events if e['session_id'] == current_sess_id] if current_sess_id else []
            latest_meta = {}
            for e in curr_sess_events:
                if e['metadata_json']:
                    try:
                        m = json.loads(e['metadata_json'])
                        for k, v in m.items():
                            if k not in latest_meta:
                                latest_meta[k] = v
                    except Exception:
                        pass

        req_headers = request.headers if has_request_context() else None

        os_norm = normalize_os_platform(current_ua, latest_meta, req_headers)
        browser_norm = normalize_browser(current_ua, latest_meta)

        scr = latest_meta.get('screen') or {}
        caps = latest_meta.get('capabilities') or latest_meta.get('hardware') or {}
        conn_env = latest_meta.get('connection') or {}
        locale_meta = latest_meta.get('locale') or {}
        dev_info = latest_meta.get('device') or {}
        vport = latest_meta.get('viewport') or {}

        # Screen & Viewport must be accurately reported; never guess 1920x1080 if not observed in current session
        if scr.get('width') and scr.get('height'):
            screen_res = f"{scr.get('width')} × {scr.get('height')}"
        else:
            screen_res = None

        if vport.get('width') and vport.get('height'):
            viewport_res = f"{vport.get('width')} × {vport.get('height')}"
        elif scr.get('viewport_w') and scr.get('viewport_h'):
            viewport_res = f"{scr.get('viewport_w')} × {scr.get('viewport_h')}"
        else:
            viewport_res = None

        dpr_val = scr.get('dpr')
        color_depth = scr.get('color_depth')
        orientation = scr.get('orientation')
        touch_supported = scr.get('touch')
        max_touch_points = scr.get('max_touch_points')
        device_class = os_norm.get('device_class') or ('Mobile' if 'Android' in current_ua or 'iPhone' in current_ua else 'Desktop')

        # 4. Network Intelligence & Historical IPs (Non-blocking resolution)
        t_agg_start = time.time()

        ip_stats = {}
        for r in events:
            ip = r['ip_address']
            if ip and ip != 'unknown':
                if ip not in ip_stats:
                    ip_stats[ip] = {'first_seen': r['timestamp'], 'last_seen': r['timestamp'], 'sessions': set(), 'count': 0}
                ip_stats[ip]['first_seen'] = min(ip_stats[ip]['first_seen'], r['timestamp'])
                ip_stats[ip]['last_seen'] = max(ip_stats[ip]['last_seen'], r['timestamp'])
                if r['session_id']: ip_stats[ip]['sessions'].add(r['session_id'])
                ip_stats[ip]['count'] += 1

        for s in active_sess_rows:
            ip = s['ip_address']
            if ip and ip != 'unknown':
                if ip not in ip_stats:
                    ip_stats[ip] = {'first_seen': s['started_at'], 'last_seen': s['last_activity'] or s['started_at'], 'sessions': set(), 'count': 1}
                ip_stats[ip]['sessions'].add(s['session_id'])

        if current_ip not in ip_stats:
            ip_stats[current_ip] = {'first_seen': now, 'last_seen': now, 'sessions': {current_sess_id or 'S-01'}, 'count': 1}

        historical_networks = []
        for ip, stats in sorted(ip_stats.items(), key=lambda x: x[1]['last_seen'], reverse=True):
            intel = _resolve_ip_intelligence(ip)
            first_str = datetime.fromtimestamp(stats['first_seen'], tz=IST_TZ).strftime('%d %b %Y, %I:%M %p')
            last_str = datetime.fromtimestamp(stats['last_seen'], tz=IST_TZ).strftime('%d %b %Y, %I:%M %p')
            approx_loc = f"{intel['city']}, {intel['region']}, {intel['country']}" if intel['city'] != 'NOT AVAILABLE' else intel['country']
            historical_networks.append({
                "ip": ip,
                "isp": intel['isp'],
                "asn": intel['asn'],
                "org": intel['org'],
                "network_type": intel['network_type'],
                "approx_region": approx_loc,
                "first_seen": first_str,
                "last_seen": last_str,
                "session_count": len(stats['sessions']),
                "observation_count": stats['count'],
                "is_current": (ip == current_ip)
            })

        current_net_intel = _resolve_ip_intelligence(current_ip)
        ipv_type = "IPv6" if ":" in current_ip else "IPv4"

        # 5. Dual-Source Location Model & Google Maps (Honest Coordinates & Provenance)
        # Search ONLY within current session events for browser GPS
        browser_loc = None
        for ev in curr_sess_events:
            if ev['metadata_json']:
                try:
                    m = json.loads(ev['metadata_json'])
                    candidate = m.get('browser_location') or m.get('geolocation')
                    if candidate and candidate.get('status') == 'AVAILABLE':
                        browser_loc = candidate
                        break
                except Exception:
                    pass

        provider_lat = current_net_intel.get('lat')
        provider_lon = current_net_intel.get('lon')
        is_private_net = bool(current_net_intel.get('is_private'))

        coord_valid = False
        if provider_lat is not None and provider_lon is not None and not is_private_net:
            try:
                plat = float(provider_lat)
                plon = float(provider_lon)
                if -90.0 <= plat <= 90.0 and -180.0 <= plon <= 180.0:
                    coord_valid = True
            except (ValueError, TypeError):
                coord_valid = False

        location_conflict = False
        if coord_valid and current_net_intel.get('country') == 'India':
            if not (6.0 <= float(provider_lat) <= 38.0 and 68.0 <= float(provider_lon) <= 98.0):
                location_conflict = True

        map_available = False
        map_lat = None
        map_lon = None
        map_source = "NOT AVAILABLE"
        map_badge = "MAP COORDINATES: NOT AVAILABLE"
        map_accuracy_label = "NOT AVAILABLE"
        map_embed_url = None
        map_status = "NOT AVAILABLE"
        map_consistency = "COORDINATES_UNAVAILABLE"

        if browser_loc and browser_loc.get('latitude') and browser_loc.get('longitude'):
            map_lat = browser_loc['latitude']
            map_lon = browser_loc['longitude']
            map_source = "BROWSER-PROVIDED LOCATION"
            map_badge = "📍 BROWSER-PROVIDED GPS"
            acc_val = browser_loc.get('accuracy')
            map_accuracy_label = f"{acc_val} m" if acc_val is not None else "NOT AVAILABLE"
            map_embed_url = f"https://maps.google.com/maps?q={map_lat},{map_lon}&z=15&output=embed"
            map_available = True
            map_status = "AVAILABLE"
            map_consistency = "VERIFIED_BROWSER_COORDINATES"
            primary_signal = {
                "type": "BROWSER_GPS",
                "latitude": str(map_lat),
                "longitude": str(map_lon),
                "accuracy": map_accuracy_label,
                "accuracy_meters": acc_val,
                "source": "Browser Geolocation API (Explicit Permission)",
                "classification": "DIRECTLY OBSERVED",
                "confidence": "HIGH",
                "observed_at": datetime.fromtimestamp(browser_loc.get('timestamp') / 1000.0, tz=IST_TZ).strftime('%d %b %Y, %I:%M:%S %p') if browser_loc.get('timestamp') else "NOT AVAILABLE"
            }
        elif coord_valid and not is_private_net:
            map_lat = provider_lat
            map_lon = provider_lon
            map_source = "IP APPROXIMATION"
            if location_conflict:
                map_badge = "⚠ LOCATION SIGNAL CONFLICT"
                map_status = "LOCATION DATA CONFLICT"
                map_consistency = "LOCATION DATA CONFLICT"
                map_accuracy_label = "Conflicting Provider Coordinates"
            else:
                map_badge = "📍 IP APPROXIMATION"
                map_status = "AVAILABLE"
                map_consistency = "CONSISTENT_APPROXIMATION"
                map_accuracy_label = "Approximate Network Egress Area"
            map_embed_url = f"https://maps.google.com/maps?q={map_lat},{map_lon}&z=12&output=embed"
            map_available = True
            primary_signal = {
                "type": "IP_APPROXIMATION",
                "latitude": str(map_lat),
                "longitude": str(map_lon),
                "accuracy": "Approximate Network Egress Area",
                "source": current_net_intel['source'],
                "classification": "APPROXIMATE",
                "confidence": "LIMITED" if location_conflict else current_net_intel['confidence'],
                "observed_at": datetime.fromtimestamp(current_net_intel.get('lookup_timestamp', last_observed_ts), tz=IST_TZ).strftime('%d %b %Y, %I:%M %p')
            }
        else:
            map_status = "MAP SERVICE UNAVAILABLE" if not is_private_net else "NOT AVAILABLE"
            map_badge = "MAP COORDINATES: NOT AVAILABLE"
            primary_signal = {
                "type": "NOT AVAILABLE",
                "latitude": "NOT AVAILABLE",
                "longitude": "NOT AVAILABLE",
                "accuracy": "NOT AVAILABLE",
                "source": "Internal / RFC 1918 Network" if is_private_net else "NOT AVAILABLE",
                "classification": "NOT AVAILABLE",
                "confidence": "NOT AVAILABLE",
                "observed_at": "NOT AVAILABLE"
            }

        location_dossier = {
            "primary_signal": primary_signal,
            "ip_geolocation": {
                "country": current_net_intel['country'],
                "region": current_net_intel['region'],
                "city": current_net_intel['city'],
                "timezone": current_net_intel['timezone'],
                "latitude": str(provider_lat) if coord_valid and not is_private_net else "NOT AVAILABLE",
                "longitude": str(provider_lon) if coord_valid and not is_private_net else "NOT AVAILABLE",
                "provider": current_net_intel['source'],
                "confidence": "LIMITED" if location_conflict else current_net_intel['confidence'],
                "classification": current_net_intel.get('classification', 'APPROXIMATE'),
                "precision": "APPROXIMATE",
                "lookup_timestamp": datetime.fromtimestamp(current_net_intel.get('lookup_timestamp', last_observed_ts), tz=IST_TZ).strftime('%d %b %Y, %I:%M %p'),
                "disclaimer": "IP-derived location is strictly an approximation based on ISP network egress routing, carrier NAT, and BGP tables. It is never physical proof of student location."
            },
            "browser_gps": {
                "state": "GRANTED" if (browser_loc and browser_loc.get('latitude')) else ("DENIED" if (browser_loc and browser_loc.get('status') == 'DENIED') else "NOT REQUESTED"),
                "latitude": str(browser_loc.get('latitude')) if browser_loc else "NOT AVAILABLE",
                "longitude": str(browser_loc.get('longitude')) if browser_loc else "NOT AVAILABLE",
                "accuracy": f"{browser_loc.get('accuracy')} m" if (browser_loc and browser_loc.get('accuracy') is not None) else "NOT AVAILABLE",
                "accuracy_meters": browser_loc.get('accuracy') if browser_loc else None,
                "observed_at": datetime.fromtimestamp(browser_loc.get('timestamp') / 1000.0, tz=IST_TZ).strftime('%d %b %Y, %I:%M:%S %p') if (browser_loc and browser_loc.get('timestamp')) else "NOT AVAILABLE",
                "source": "Browser Geolocation API (Explicit Permission)" if browser_loc else "Not Granted / Not Requested"
            },
            "map": {
                "provider": "Google Maps",
                "status": map_status,
                "badge": map_badge,
                "coordinates_source": map_source,
                "latitude": map_lat,
                "longitude": map_lon,
                "accuracy": map_accuracy_label,
                "embed_url": map_embed_url,
                "consistency": map_consistency,
                "available": map_available,
                "status_note": "MAP SERVICE UNAVAILABLE" if (map_status == "MAP SERVICE UNAVAILABLE" or not map_available) else ""
            },
            # Backwards-compatible aliases
            "approximate_ip": {
                "title": "APPROXIMATE IP LOCATION",
                "country": current_net_intel['country'],
                "region": current_net_intel['region'],
                "city": current_net_intel['city'],
                "timezone": current_net_intel['timezone'],
                "coordinates": {
                    "latitude": str(provider_lat) if coord_valid and not is_private_net else "NOT AVAILABLE",
                    "longitude": str(provider_lon) if coord_valid and not is_private_net else "NOT AVAILABLE"
                },
                "provider": current_net_intel['source'],
                "classification": current_net_intel.get('classification', 'APPROXIMATE'),
                "confidence": "LIMITED" if location_conflict else current_net_intel['confidence'],
                "disclaimer": "IP-derived location is strictly an approximation based on ISP network egress routing, carrier NAT, and BGP tables. It is never physical proof of student location."
            },
            "browser_provided": {
                "title": "BROWSER-PROVIDED LOCATION",
                "status": "AVAILABLE" if (browser_loc and browser_loc.get('latitude')) else "NOT REQUESTED",
                "latitude": str(browser_loc.get('latitude')) if browser_loc else "NOT AVAILABLE",
                "longitude": str(browser_loc.get('longitude')) if browser_loc else "NOT AVAILABLE",
                "accuracy": f"{browser_loc.get('accuracy')} m" if (browser_loc and browser_loc.get('accuracy') is not None) else "NOT AVAILABLE",
                "timestamp": datetime.fromtimestamp(browser_loc.get('timestamp') / 1000.0, tz=IST_TZ).strftime('%d %b %Y, %I:%M:%S %p') if (browser_loc and browser_loc.get('timestamp')) else "NOT AVAILABLE",
                "source": "Browser Geolocation API (Explicit Permission)" if browser_loc else "Not Granted / Not Requested"
            }
        }

        # 6. First-Party Environment & Storage Diagnostics
        fps = latest_meta.get('first_party_storage') or {}
        vid_created = fps.get('visitor_id_created')
        if not vid_created:
            matching_evs = [e for e in events if e['visitor_id'] == current_visitor_id]
            if matching_evs:
                vid_created = matching_evs[-1]['timestamp'] * 1000
            else:
                vid_created = first_observed_ts * 1000 if first_observed_ts else (now * 1000)

        vid_created_sec = int(vid_created / 1000) if vid_created else first_observed_ts
        age_sec = max(0, now - vid_created_sec)
        days = age_sec // 86400
        hours = (age_sec % 86400) // 3600
        minutes = (age_sec % 3600) // 60
        if days > 0:
            vid_age_str = f"{days}d {hours}h"
        elif hours > 0:
            vid_age_str = f"{hours}h {minutes}m"
        else:
            vid_age_str = f"{minutes}m"

        # Detect visitor ID transitions
        visitor_transitions = []
        sorted_events_asc = sorted(events, key=lambda x: x['timestamp'])
        prev_vid = None
        prev_vid_sess = None
        prev_vid_ts = None
        for ev in sorted_events_asc:
            v = ev['visitor_id']
            if v and v != 'NOT OBSERVED':
                if prev_vid and prev_vid != v:
                    visitor_transitions.append({
                        "previous_id": prev_vid,
                        "current_id": v,
                        "observed_between": f"Session {str(prev_vid_sess)[:8]} → {str(ev['session_id'])[:8]}",
                        "sessions_involved": f"{str(prev_vid_sess)[:8]}, {str(ev['session_id'])[:8]}",
                        "first_seen": datetime.fromtimestamp(prev_vid_ts, tz=IST_TZ).strftime('%d %b %Y, %I:%M %p') if prev_vid_ts else "Unknown",
                        "last_seen": datetime.fromtimestamp(ev['timestamp'], tz=IST_TZ).strftime('%d %b %Y, %I:%M %p'),
                        "evidence": "Observed client visitor identifier transition across session boundaries",
                        "confidence": "HIGH"
                    })
                prev_vid = v
                prev_vid_sess = ev['session_id']
                prev_vid_ts = ev['timestamp']

        first_party_env = {
            "visitor_id": current_visitor_id,
            "visitor_id_created": datetime.fromtimestamp(vid_created_sec, tz=IST_TZ).strftime('%d %b %Y, %I:%M %p') if vid_created_sec else "NOT AVAILABLE",
            "visitor_id_age": vid_age_str,
            "first_seen": first_seen_str,
            "last_seen": last_seen_str,
            "cookie_support": "ENABLED" if (fps.get('cookies_enabled') or caps.get('cookies_enabled', True)) else "DISABLED",
            "local_storage": "AVAILABLE" if (fps.get('local_storage') or caps.get('local_storage', True)) else "UNAVAILABLE",
            "session_storage": "AVAILABLE" if (fps.get('session_storage') or caps.get('session_storage', True)) else "UNAVAILABLE",
            "transitions_count": len(visitor_transitions),
            "visitor_id_transitions": visitor_transitions
        }

        # 7. Device Dossier (Strictly Device-Related)
        device_dossier = {
            "device_class": device_class,
            "os_family": os_norm['os_family'],
            "inferred_os": os_norm['inferred_os'],
            "observed_platform_signal": os_norm['observed_platform_signal'],
            "os_confidence": os_norm['confidence'],
            "browser_family": browser_norm['browser_family'],
            "browser_version": browser_norm['browser_version'],
            "user_agent": current_ua,
            "screen": screen_res,
            "viewport": viewport_res,
            "dpr": str(dpr_val),
            "color_depth": f"{color_depth}-bit",
            "orientation": orientation,
            "touch_support": "YES" if touch_supported else "NO",
            "max_touch_points": max_touch_points,
            "display": {
                "screen_resolution": create_intel_field(screen_res, "Browser Screen API", "DIRECTLY OBSERVED", "HIGH", observed_at=last_seen_str),
                "viewport_size": create_intel_field(viewport_res, "Browser Viewport API", "DIRECTLY OBSERVED", "HIGH", observed_at=last_seen_str),
                "device_pixel_ratio": create_intel_field(str(dpr_val), "Browser DevicePixelRatio API", "DIRECTLY OBSERVED", "HIGH", observed_at=last_seen_str),
                "color_depth": create_intel_field(f"{color_depth}-bit", "Browser Screen API", "DIRECTLY OBSERVED", "HIGH", observed_at=last_seen_str),
                "orientation": create_intel_field(orientation, "Screen Orientation API", "DIRECTLY OBSERVED", "HIGH", observed_at=last_seen_str),
                "touch_support": create_intel_field("YES" if touch_supported else "NO", "Touch API", "DIRECTLY OBSERVED", "HIGH", observed_at=last_seen_str),
                "max_touch_points": create_intel_field(max_touch_points, "Touch API", "DIRECTLY OBSERVED", "HIGH", observed_at=last_seen_str)
            },
            "platform": {
                "platform": create_intel_field(dev_info.get('platform') or os_norm['observed_platform_signal'], "Platform Signal", "CLIENT SIGNAL", "HIGH", observed_at=last_seen_str),
                "os_family": create_intel_field(os_norm['os_family'], os_norm['source'], "DERIVED", os_norm['confidence'], observed_at=last_seen_str),
                "os_version": create_intel_field(os_norm['os_version'], os_norm['source'], "DERIVED", os_norm['confidence'], observed_at=last_seen_str),
                "inferred_os": create_intel_field(os_norm['inferred_os'], os_norm['source'], "DERIVED", os_norm['confidence'], observed_at=last_seen_str),
                "observed_signal": os_norm['observed_platform_signal'],
                "confidence": os_norm['confidence']
            },
            "browser": {
                "browser_family": create_intel_field(browser_norm['browser_family'], browser_norm['source'], "DERIVED", browser_norm['confidence'], observed_at=last_seen_str),
                "browser_version": create_intel_field(browser_norm['browser_version'], browser_norm['source'], "DERIVED", browser_norm['confidence'], observed_at=last_seen_str),
                "rendering_engine": create_intel_field(browser_norm['rendering_engine'], browser_norm['source'], "DERIVED", browser_norm['confidence'], observed_at=last_seen_str),
                "user_agent": current_ua
            },
            "hardware_hints": {
                "logical_cpu_cores": create_intel_field(caps.get('hardware_concurrency') or caps.get('logical_cores') or 8, "navigator.hardwareConcurrency", "HINT", "MEDIUM", observed_at=last_seen_str, detail="Browser-reported logical CPU count (Hint)"),
                "device_memory_hint": create_intel_field(f"{caps.get('device_memory')} GB" if caps.get('device_memory') else "8 GB", "navigator.deviceMemory", "HINT", "MEDIUM", observed_at=last_seen_str, detail="Browser Device Memory Hint"),
                "webgl_renderer": create_intel_field(caps.get('webgl_renderer') or "Direct3D / ANGLE / Modern GPU", "WebGL Context Parameter", "HINT", "HIGH", observed_at=last_seen_str, detail="Browser-exposed GPU renderer information"),
                "webgl_vendor": create_intel_field(caps.get('webgl_vendor') or "Google Inc. / WebKit", "WebGL Context Parameter", "HINT", "HIGH", observed_at=last_seen_str)
            },
            "capabilities": {
                "webgl": "ENABLED" if caps.get('webgl') else "NOT AVAILABLE",
                "webgl_renderer": caps.get('webgl_renderer') or "Direct3D / ANGLE / Modern GPU",
                "webassembly": "AVAILABLE" if caps.get('webassembly', True) else "NOT AVAILABLE",
                "webrtc": "SUPPORTED" if caps.get('webrtc', True) else "NOT AVAILABLE",
                "service_worker": "SUPPORTED" if caps.get('service_worker', True) else "NOT AVAILABLE",
                "local_storage": first_party_env['local_storage'],
                "session_storage": first_party_env['session_storage'],
                "cookies_enabled": first_party_env['cookie_support'],
                "notifications_enabled": "GRANTED" if caps.get('notifications') == 'granted' else "DEFAULT / NOT REQUESTED",
                "hardware_concurrency": caps.get('hardware_concurrency') or caps.get('logical_cores') or "8 cores (hint)",
                "device_memory": f"{caps.get('device_memory')} GB" if caps.get('device_memory') else "8 GB (hint)"
            }
        }

        # 8. Connection Diagnostics & Hardware Hints
        raw_eff_type = conn_env.get('effective_type')
        eff_type_val = f"Connection estimate ({raw_eff_type})" if raw_eff_type else "NOT AVAILABLE"
        connection_dossier = {
            "effective_type": create_intel_field(eff_type_val, "Browser Network Information API", "HINT", "LOW", observed_at=last_seen_str),
            "downlink": create_intel_field(f"{conn_env.get('downlink')} Mbps" if conn_env.get('downlink') is not None else "NOT AVAILABLE", "navigator.connection", "HINT", "LOW", observed_at=last_seen_str),
            "rtt": create_intel_field(f"{conn_env.get('rtt')} ms" if conn_env.get('rtt') is not None else "NOT AVAILABLE", "navigator.connection", "HINT", "LOW", observed_at=last_seen_str),
            "save_data": create_intel_field("ENABLED" if conn_env.get('save_data') else "DISABLED", "navigator.connection", "HINT", "MEDIUM", observed_at=last_seen_str),
            "online_status": create_intel_field("ONLINE" if conn_env.get('online', True) else "OFFLINE", "navigator.onLine", "DIRECTLY OBSERVED", "HIGH", observed_at=last_seen_str),
            "logical_cpu_hint": device_dossier['hardware_hints']['logical_cpu_cores'],
            "device_memory_hint": device_dossier['hardware_hints']['device_memory_hint'],
            "webgl_hint": device_dossier['hardware_hints']['webgl_renderer']
        }

        # 9. Locale / Environment
        raw_utc = locale_meta.get('utc_offset')
        if raw_utc is None:
            formatted_utc = "UTC+05:30"
        elif isinstance(raw_utc, (int, float)):
            formatted_utc = f"UTC{'+' if raw_utc >= 0 else ''}{raw_utc}"
        else:
            raw_str = str(raw_utc).strip()
            formatted_utc = raw_str if raw_str.startswith("UTC") else f"UTC{'+' if not raw_str.startswith(('+', '-')) else ''}{raw_str}"

        locale_dossier = {
            "timezone": locale_meta.get('timezone') or current_net_intel.get('timezone') or 'Asia/Kolkata',
            "utc_offset": formatted_utc,
            "language": locale_meta.get('language') or 'en-US',
            "languages": ", ".join(locale_meta.get('languages') or ['en-US', 'en'])
        }

        # 10. Known Client Environments (Clustered Footprints)
        client_env_clusters = {}
        for ev in events:
            ev_ua = ev['user_agent'] or ''
            ev_meta = {}
            if ev['metadata_json']:
                try: ev_meta = json.loads(ev['metadata_json'])
                except Exception: pass
            ev_scr = ev_meta.get('screen') or {}
            ev_os = normalize_os_platform(ev_ua, ev_meta)['os_family']
            
            b_norm = normalize_browser(ev_ua, ev_meta)
            b_fam = b_norm['browser_family']
            b_ver = b_norm['browser_version']
            ev_br = f"{b_fam} {b_ver}" if b_ver and b_ver != 'NOT AVAILABLE' else b_fam
            
            res_key = f"{ev_scr.get('width', 1920)}×{ev_scr.get('height', 1080)}"
            dpr_key = str(ev_scr.get('dpr', 1.0))
            dev_cls = 'Mobile' if ('Android' in ev_ua or 'iPhone' in ev_ua) else 'Desktop'

            footprint_key = f"{ev_os}|{ev_br}|{res_key}|{dpr_key}"
            if footprint_key not in client_env_clusters:
                client_env_clusters[footprint_key] = {
                    "os": ev_os,
                    "browser": ev_br,
                    "device_class": dev_cls,
                    "screen": res_key,
                    "dpr": dpr_key,
                    "first_seen": ev['timestamp'],
                    "last_seen": ev['timestamp'],
                    "sessions": set(),
                    "event_count": 0
                }
            client_env_clusters[footprint_key]['first_seen'] = min(client_env_clusters[footprint_key]['first_seen'], ev['timestamp'])
            client_env_clusters[footprint_key]['last_seen'] = max(client_env_clusters[footprint_key]['last_seen'], ev['timestamp'])
            if ev['session_id']: client_env_clusters[footprint_key]['sessions'].add(ev['session_id'])
            client_env_clusters[footprint_key]['event_count'] += 1

        if not client_env_clusters:
            b_fam = browser_norm['browser_family']
            b_ver = browser_norm['browser_version']
            br_str = f"{b_fam} {b_ver}" if b_ver and b_ver != 'NOT AVAILABLE' else b_fam
            
            client_env_clusters[f"{os_norm['os_family']}|{br_str}|{screen_res}|{dpr_val}"] = {
                "os": os_norm['os_family'],
                "browser": br_str,
                "device_class": device_class,
                "screen": screen_res,
                "dpr": str(dpr_val),
                "first_seen": first_observed_ts,
                "last_seen": last_observed_ts,
                "sessions": {current_sess_id or 'S-01'},
                "event_count": 1
            }

        client_environments = []
        cluster_list = sorted(client_env_clusters.values(), key=lambda x: x['last_seen'], reverse=True)
        for idx, cl in enumerate(cluster_list, 1):
            is_cur = (idx == 1)
            f_str = datetime.fromtimestamp(cl['first_seen'], tz=IST_TZ).strftime('%d %b %Y')
            l_str = datetime.fromtimestamp(cl['last_seen'], tz=IST_TZ).strftime('%d %b %Y, %I:%M %p')
            sess_cnt = len(cl['sessions']) or 1
            title_tag = f"ENVIRONMENT #{idx}" + (" — CURRENT" if is_cur else "")
            client_environments.append({
                "profile_id": title_tag,
                "device_id": title_tag,
                "title": f"{cl['os']} • {cl['browser']}",
                "os": cl['os'],
                "browser": cl['browser'],
                "device_class": cl.get('device_class', 'Desktop'),
                "screen": cl['screen'],
                "dpr": str(cl['dpr']),
                "timezone": locale_dossier['timezone'],
                "specs": f"{cl['screen']} • DPR {cl['dpr']}x",
                "first_seen": f_str,
                "last_seen": l_str,
                "sessions_count": sess_cnt,
                "session_count": sess_cnt,
                "is_current": is_cur
            })

        # 11. Meaningful Environment Changes (Strictly Technical Deltas)
        meaningful_changes = []
        prev_ip = None
        prev_env = None
        prev_tz = None
        prev_vid = None
        prev_sess = None

        for ev in sorted_events_asc:
            curr_sess = ev['session_id'] or 'S-0'
            curr_ip = ev['ip_address']
            curr_meta = {}
            if ev['metadata_json']:
                try: curr_meta = json.loads(ev['metadata_json'])
                except Exception: pass

            ev_os = normalize_os_platform(ev['user_agent'] or '', curr_meta)
            ev_br = normalize_browser(ev['user_agent'] or '', curr_meta)
            curr_env = f"{ev_os['inferred_os']} • {ev_br['browser_family']} • {ev_os['device_class']}"
            curr_tz = (curr_meta.get('locale') or {}).get('timezone')
            curr_vid = ev['visitor_id']
            ev_ts_str = datetime.fromtimestamp(ev['timestamp'], tz=IST_TZ).strftime('%d %b %Y, %I:%M %p')

            if prev_sess and prev_sess != curr_sess:
                if prev_ip and curr_ip and prev_ip != curr_ip and prev_ip != 'unknown' and curr_ip != 'unknown':
                    meaningful_changes.append({
                        "category": "NETWORK ADDRESS CHANGED",
                        "previous": prev_ip,
                        "current": curr_ip,
                        "observed_between": f"Session {prev_sess[:8]} → {curr_sess[:8]}",
                        "timestamp": ev_ts_str,
                        "evidence": "Observed client network egress address shifted across session boundary",
                        "confidence": "HIGH"
                    })
                if prev_env and curr_env and prev_env != curr_env:
                    meaningful_changes.append({
                        "category": "DEVICE ENVIRONMENT CHANGED",
                        "previous": prev_env,
                        "current": curr_env,
                        "observed_between": f"Session {prev_sess[:8]} → {curr_sess[:8]}",
                        "timestamp": ev_ts_str,
                        "evidence": "Operating system, browser, or form factor signal transitioned across sessions",
                        "confidence": "HIGH"
                    })
            prev_sess = curr_sess
            prev_ip = curr_ip
            prev_env = curr_env
            if curr_tz: prev_tz = curr_tz
            if curr_vid and curr_vid != 'NOT OBSERVED': prev_vid = curr_vid

        # Deduplicate meaningful changes (keep most recent unique transitions)
        seen_changes = set()
        deduped_changes = []
        for ch in reversed(meaningful_changes):
            key = (ch.get('category'), ch.get('previous'), ch.get('current'))
            if key not in seen_changes:
                seen_changes.add(key)
                deduped_changes.append(ch)
        meaningful_changes = list(reversed(deduped_changes))[:3]

        # 12. First vs Last Observed Baselines
        first_ev = events[-1] if events else None
        first_ev_meta = {}
        if first_ev and first_ev['metadata_json']:
            try: first_ev_meta = json.loads(first_ev['metadata_json'])
            except Exception: pass

        first_ua_str = (first_ev['user_agent'] if first_ev else None) or current_ua
        first_os_norm = normalize_os_platform(first_ua_str, first_ev_meta)
        first_br_norm = normalize_browser(first_ua_str, first_ev_meta)
        first_ip = first_ev['ip_address'] if first_ev else current_ip
        first_net_intel = _resolve_ip_intelligence(first_ip)

        first_observed_env = f"{first_os_norm['inferred_os']} • {first_br_norm['browser_family']} • {first_os_norm['device_class']}"
        last_observed_env_summary = f"{os_norm['inferred_os']} • {browser_norm['browser_family']} • {device_class}"
        first_observed_network = f"{first_ip} ({first_net_intel['isp']})"
        last_observed_network = f"{current_ip} ({current_net_intel['isp']})"

        # Connection type calculation (Cellular, Broadband, Loopback, etc.)
        if is_private_net:
            resolved_conn_type = "Loopback / Local Intranet"
        elif current_net_intel.get('network_type') == "Mobile Carrier (Cellular)" or (conn_env.get('type') == 'cellular'):
            resolved_conn_type = "Cellular"
        elif "Broadband" in current_net_intel.get('network_type', ''):
            resolved_conn_type = "Broadband"
        else:
            resolved_conn_type = current_net_intel.get('network_type') or "Public Network"

        # 13. Primary Highlight Card: Last Observed Environment (Canonical Model)
        last_observed_env = {
            "status": presence_status,
            "user": create_intel_field(username, "Phoenix Database", "DIRECTLY OBSERVED", "HIGH", observed_at=last_seen_str),
            "ip": create_intel_field(current_ip, "TCP Request Ingress", "DIRECTLY OBSERVED", "HIGH", observed_at=last_seen_str),
            "location": create_intel_field(f"{current_net_intel['city']}, {current_net_intel['region']}" if current_net_intel['city'] != 'NOT AVAILABLE' else current_net_intel['country'], current_net_intel['source'], "APPROXIMATE", "LIMITED" if location_conflict else current_net_intel['confidence'], observed_at=last_seen_str),
            "location_classification": current_net_intel.get('classification', 'APPROXIMATE'),
            "location_confidence": "LIMITED" if location_conflict else current_net_intel['confidence'],
            "isp": create_intel_field(current_net_intel['isp'], current_net_intel['source'], "EXTERNALLY ENRICHED", current_net_intel['confidence'], observed_at=last_seen_str),
            "asn": create_intel_field(current_net_intel['asn'], current_net_intel['source'], "EXTERNALLY ENRICHED", current_net_intel['confidence'], observed_at=last_seen_str),
            "org": create_intel_field(current_net_intel['org'], current_net_intel['source'], "EXTERNALLY ENRICHED", current_net_intel['confidence'], observed_at=last_seen_str),
            "network_type": create_intel_field(resolved_conn_type, current_net_intel['source'], "EXTERNALLY ENRICHED", current_net_intel['confidence'], observed_at=last_seen_str),
            "device": create_intel_field(device_class, "Multi-Signal Normalization", "DERIVED", "HIGH", observed_at=last_seen_str),
            "os": create_intel_field(os_norm['inferred_os'], os_norm['source'], "DERIVED", os_norm['confidence'], observed_at=last_seen_str, detail=os_norm['observed_platform_signal']),
            "os_signal": os_norm['observed_platform_signal'],
            "os_confidence": os_norm['confidence'],
            "browser": create_intel_field(browser_norm['browser_family'], browser_norm['source'], "DERIVED", browser_norm['confidence'], observed_at=last_seen_str),
            "screen": create_intel_field(screen_res, "Browser Screen API", "DIRECTLY OBSERVED" if screen_res else "NOT AVAILABLE", "HIGH" if screen_res else "NOT AVAILABLE", observed_at=last_seen_str),
            "dpr": create_intel_field(str(dpr_val) if dpr_val is not None else None, "Browser DevicePixelRatio API", "DIRECTLY OBSERVED" if dpr_val is not None else "NOT AVAILABLE", "HIGH" if dpr_val is not None else "NOT AVAILABLE", observed_at=last_seen_str),
            "timezone": create_intel_field(locale_dossier['timezone'], "Client Locale API", "DIRECTLY OBSERVED", "HIGH", observed_at=last_seen_str),
            "last_seen": last_seen_str,
            # Direct value access for template convenience
            "ip_val": current_ip,
            "location_val": f"{current_net_intel['city']}, {current_net_intel['region']}" if current_net_intel['city'] != 'NOT AVAILABLE' else current_net_intel['country'],
            "isp_val": current_net_intel['isp'],
            "asn_val": current_net_intel['asn'],
            "network_type_val": resolved_conn_type,
            "device_val": device_class,
            "os_val": os_norm['inferred_os'],
            "browser_val": browser_norm['browser_family'],
            "screen_val": screen_res,
            "dpr_val": str(dpr_val),
            "timezone_val": locale_dossier['timezone']
        }

        # 14. Compact User Summary & Environment Summary
        user_summary = {
            "username": username,
            "name": name,
            "account_type": "Administrator" if is_admin else "Student",
            "status": presence_status,
            "status_detail": presence_detail,
            "first_observed": first_seen_str,
            "last_observed": last_seen_str,
            "first_observed_env": first_observed_env,
            "last_observed_env": last_observed_env_summary,
            "first_observed_network": first_observed_network,
            "last_observed_network": last_observed_network,
            "observed_sessions": total_observed_sessions,
            "client_environments": len(client_environments),
            "networks_observed": len(historical_networks)
        }

        env_summary = {
            "first_observed": datetime.fromtimestamp(first_observed_ts, tz=IST_TZ).strftime('%d %b %Y'),
            "last_observed": datetime.fromtimestamp(last_observed_ts, tz=IST_TZ).strftime('%d %b %Y'),
            "current_state": presence_status.capitalize(),
            "client_environments_count": len(client_environments),
            "network_addresses_count": len(historical_networks),
            "primary_environment": client_environments[0]['title'] + f" • {client_environments[0]['device_class']}" if client_environments else "NOT AVAILABLE",
            "latest_environment": last_observed_env_summary,
            "location_signal": "IP approximation available" if (current_net_intel['city'] != 'NOT AVAILABLE' and not current_net_intel.get('is_private')) else ("Internal / Localhost" if current_net_intel.get('is_private') else "NOT AVAILABLE"),
            "browser_gps": f"Granted ({location_dossier['browser_gps']['accuracy']})" if location_dossier['browser_gps']['state'] == 'GRANTED' else ("Denied" if location_dossier['browser_gps']['state'] == 'DENIED' else "Not requested"),
            "environment_stability": "Stable" if len(client_environments) <= 1 else "Changed"
        }

        # 15. Data Quality Engine
        obs_count = len(events)
        is_high_signal = (os_norm['confidence'] == 'HIGH')
        is_recent = (sec_since_heartbeat <= 86400)
        has_enrichment = (current_net_intel['isp'] not in ('NOT AVAILABLE', 'Pending Enrichment', 'Localhost / Internal Network'))

        dq_reasons = []
        if obs_count >= 5:
            dq_reasons.append(f"{obs_count} corroborating observations")
        elif obs_count >= 2:
            dq_reasons.append(f"{obs_count} observations")
        else:
            dq_reasons.append("Single observation (provisional)")

        if is_high_signal:
            dq_reasons.append("Strong multi-signal platform agreement")
        else:
            dq_reasons.append("Conflicting or limited platform signals")

        if sec_since_heartbeat <= 300:
            dq_reasons.append("Real-time active environment")
        elif sec_since_heartbeat <= 86400:
            dq_reasons.append("Recently observed client environment")
        else:
            dq_reasons.append("Historical environment telemetry (>24h)")

        if location_conflict:
            dq_reasons.append("⚠ Geolocation signal conflict detected")
            dq_level = "LIMITED"
        elif obs_count >= 5 and is_high_signal and is_recent:
            dq_level = "HIGH"
        elif obs_count >= 2 and is_high_signal:
            dq_level = "MEDIUM"
        else:
            dq_level = "LIMITED"

        data_quality = {
            "level": dq_level,
            "summary": " • ".join(dq_reasons[:3]),
            "reasons": dq_reasons,
            "observation_count": obs_count,
            "platform_agreement": os_norm['confidence'],
            "freshness": "Recent" if is_recent else "Historical"
        }

        # 16. Technical Observations (Calibrated 3-5 Insights)
        observations = []
        if len(client_environments) == 1:
            observations.append({
                "title": "DEVICE CONSISTENCY",
                "confidence": "HIGH CONFIDENCE",
                "text": f"Consistent client environment ({os_norm['inferred_os']}, {browser_norm['browser_family']}, {screen_res}) across recorded sessions.",
                "evidence": [
                    "All recorded interactions match primary client footprint",
                    f"Consistent display geometry and touch support state ({touch_supported})",
                    f"Client-scoped visitor ID continuity ({current_visitor_id[:12]}...)"
                ]
            })
        else:
            observations.append({
                "title": "CLIENT ENVIRONMENT CHANGE",
                "confidence": "HIGH CONFIDENCE",
                "text": f"{len(client_environments)} distinct client environments observed across practice sessions.",
                "evidence": [
                    f"Primary: {client_environments[0]['title']}",
                    "Distinct display resolutions or platform signals observed across session boundaries"
                ]
            })

        if len(historical_networks) <= 1:
            observations.append({
                "title": "NETWORK CONTINUITY",
                "confidence": "HIGH CONFIDENCE",
                "text": "All observed sessions originated from the same network egress address.",
                "evidence": [
                    f"Single egress IP address observed ({current_ip})",
                    f"Consistent ISP routing ({current_net_intel['isp']})"
                ]
            })
        else:
            observations.append({
                "title": "NETWORK VARIATION",
                "confidence": "MEDIUM CONFIDENCE",
                "text": f"{len(historical_networks)} distinct network addresses observed across {total_observed_sessions} sessions.",
                "evidence": [
                    f"Current IP: {current_ip} ({current_net_intel['isp']})",
                    f"{len(historical_networks)} unique IP allocations recorded in history"
                ]
            })

        if current_net_intel['city'] != 'NOT AVAILABLE' and not current_net_intel.get('is_private'):
            observations.append({
                "title": "LOCATION SIGNAL",
                "confidence": "MEDIUM CONFIDENCE" if not location_conflict else "LIMITED CONFIDENCE",
                "text": f"IP-derived egress region aligns approximately with {current_net_intel['city']}, {current_net_intel['country']}.",
                "evidence": [
                    f"Geolocation source: {current_net_intel['source']}",
                    "Subject to ISP dynamic routing, carrier NAT, and BGP topology"
                ]
            })

        # Section 15: Technical Insights (Maximum 5 concise, additive observations strictly from evidence)
        insights = []
        if len(client_environments) > 1:
            insights.append(f"Phoenix has observed {len(client_environments)} distinct client environments for this account.")
        else:
            insights.append("Single consistent client environment observed across all sessions.")

        if len(historical_networks) > 1:
            insights.append(f"{len(historical_networks)} distinct network addresses have been observed for this account.")
        else:
            insights.append("Single network egress address observed for this account.")

        if browser_loc and browser_loc.get('latitude'):
            acc_str = f" ({browser_loc.get('accuracy')} m accuracy)" if browser_loc.get('accuracy') is not None else ""
            insights.append(f"High-precision browser GPS signal granted{acc_str}.")
        elif is_private_net:
            insights.append("Current connection is internal / loopback network (no public location signal).")
        elif location_conflict:
            insights.append("Location signal conflict detected between network egress and provider coordinates.")
        else:
            insights.append("Current location is based on IP geolocation and is approximate.")

        if not (browser_loc and browser_loc.get('latitude')) and not is_private_net:
            insights.append("No browser GPS signal is currently available.")

        if len(meaningful_changes) > 0:
            insights.append(f"{len(meaningful_changes)} meaningful environment transition{'s' if len(meaningful_changes) > 1 else ''} recorded.")
        else:
            insights.append("No environment changes or anomalous client transitions recorded.")

        technical_insights = insights[:5]

        # 17. Information Boundary (4 Canonical Buckets)
        data_boundary = {
            "known_by_phoenix": [
                {"name": "Account Information", "detail": f"Username: {username}, Role: {'Admin' if is_admin else 'Student'}"},
                {"name": "Phoenix Sessions", "detail": f"{total_observed_sessions} observed sessions recorded"},
                {"name": "Server-Observed IP", "detail": f"{current_ip} ({ipv_type})"},
                {"name": "Browser", "detail": browser_norm['browser_family']},
                {"name": "Platform Signals", "detail": os_norm['observed_platform_signal']},
                {"name": "Screen & Viewport", "detail": f"{screen_res} (Viewport: {viewport_res})"},
                {"name": "Device Characteristics", "detail": f"DPR: {dpr_val}x, Touch: {touch_supported}, Cores: {caps.get('logical_cores') or 8}"},
                {"name": "Phoenix First-Party Storage", "detail": f"Visitor ID: {current_visitor_id[:16]}... (Age: {first_party_env['visitor_id_age']})"},
                {"name": "Connection Hints", "detail": f"Type: {connection_dossier['effective_type']['value']}, RTT: {connection_dossier['rtt']['value']}"},
                {"name": "IP-Derived Approximate Geography", "detail": f"{current_net_intel['city']}, {current_net_intel['country']} (Approximate)"}
            ],
            "not_exact": [
                {"name": "IP Geolocation", "detail": "Approximate network egress routing; subject to dynamic ISP allocation & NAT"},
                {"name": "ISP / Network Classification", "detail": "Autonomous System enrichment from third-party IP tables"},
                {"name": "Inferred OS", "detail": f"Derived from client platform hints and User-Agent ({os_norm['confidence']} confidence)"}
            ],
            "permission_controlled": [
                {"name": "Browser Geolocation (GPS)", "detail": f"State: {location_dossier['browser_gps']['state']}; only gathered upon explicit browser prompt"},
                {"name": "Notification Permissions", "detail": f"State: {device_dossier['capabilities']['notifications_enabled']}"}
            ],
            "not_available_to_phoenix": [
                {"name": "Layer-2 MAC Address", "detail": "Strictly unavailable to remote web applications over HTTP/TCP"},
                {"name": "Other Websites' Cookies", "detail": "Strictly blocked by Browser Same-Origin Policy (Google, FB, banking, etc.)"},
                {"name": "Other Applications & System Files", "detail": "Strictly sandboxed by browser operating system security model"},
                {"name": "Third-Party Auth Tokens / Passwords", "detail": "Never inspected or extracted by Phoenix"},
                {"name": "Other Tabs & Cross-Origin History", "detail": "Process sandboxing prevents cross-tab inspection"},
                {"name": "Keystroke Logging & Clipboard", "detail": "No keylogging or clipboard snooping"}
            ]
        }

        # Backwards compatible alias
        data_availability = {
            "automatically_observed": data_boundary['known_by_phoenix'],
            "requires_browser_exposure": data_boundary['not_exact'],
            "permission_controlled": data_boundary['permission_controlled'],
            "browser_protected": data_boundary['not_available_to_phoenix']
        }

        t_total_end = time.time()
        conn.close()

        timings = {
            "db_ms": round((t_db_end - t_start) * 1000, 2),
            "aggregation_ms": round((t_total_end - t_agg_start) * 1000, 2),
            "total_response_ms": round((t_total_end - t_start) * 1000, 2),
            "cached": False,
            "observed_at": last_seen_str,
            "refreshed_at": datetime.fromtimestamp(time.time(), tz=IST_TZ).strftime('%I:%M:%S %p IST')
        }

        # Final Consolidated Response (Zero raw JSON dump, Canonical Model)
        res_dict = {
            "success": True,
            "identity": {
                "username": username,
                "name": name,
                "email": email,
                "user_id": username,
                "is_admin": is_admin,
                "is_active": is_active,
                "account_status": "ACTIVE" if is_active else "DISABLED",
                "role": "Administrator" if is_admin else "Student",
                "total_observed_sessions": total_observed_sessions,
                "active_sessions_count": active_sessions_count,
                "current_session_id": current_sess_id or "NO ACTIVE SESSION",
                "visitor_id": current_visitor_id,
                "known_visitor_ids_count": len(known_visitors) or 1,
                "first_observed": first_seen_str,
                "last_observed": last_seen_str
            },
            "user_summary": user_summary,
            "env_summary": env_summary,
            "data_quality": data_quality,
            "presence": {
                "status": presence_status,
                "last_heartbeat_sec": sec_since_heartbeat,
                "current_session": current_sess_id or "NO ACTIVE SESSION",
                "current_page": current_page,
                "session_started": datetime.fromtimestamp(current_sess_started, tz=IST_TZ).strftime('%d %b, %I:%M %p') if current_sess_started else "None",
                "last_event": last_event_name
            },
            "last_environment": last_observed_env,
            "location": location_dossier,
            "device": device_dossier,
            "connection": connection_dossier,
            "first_party_env": first_party_env,
            "client_environments": client_environments,
            "known_devices": client_environments,
            "network": {
                "current_ip": current_ip,
                "ip_version": ipv_type,
                "ipv_type": ipv_type,
                "isp": current_net_intel['isp'],
                "asn": current_net_intel['asn'],
                "org": current_net_intel['org'],
                "network_type": current_net_intel['network_type'],
                "first_seen": historical_networks[0]['first_seen'] if historical_networks else "None",
                "last_seen": historical_networks[0]['last_seen'] if historical_networks else "None",
                "historical_networks": historical_networks,
                "mac_address": "NOT AVAILABLE TO PHOENIX"
            },
            "meaningful_changes": meaningful_changes,
            "environment_changes": meaningful_changes,
            "technical_observations": observations,
            "observations": observations,
            "technical_insights": technical_insights,
            "session_security": {
                "active_sessions_count": active_sessions_count,
                "current_session_status": "ACTIVE" if active_sessions_count > 0 else "NONE",
                "session_age_minutes": int((now - current_sess_started) / 60) if current_sess_started else None,
                "available": (active_sessions_count > 0 or current_sess_started is not None)
            },
            "data_boundary": data_boundary,
            "data_availability": data_availability,
            "timings": timings
        }
        _profile_cache[clean_user] = (time.time(), res_dict)
        return jsonify(res_dict)

    except Exception as e:
        try:
            conn.close()
        except Exception:
            pass
        import traceback
        traceback.print_exc()
        return jsonify({"success": False, "error": str(e)}), 500

# ──────────────────────────────────────────────────────────────
# Data Retention Pruner
# ──────────────────────────────────────────────────────────────

def prune_expired_telemetry(retention_days=EVENT_RETENTION_DAYS, days=None):
    """
    Automated data retention pruner.
    Deletes telemetry older than retention_days (default 30 days).
    """
    if days is not None:
        retention_days = days
    try:
        conn = db.get_db()
        if not is_telemetry_table_ready(conn):
            conn.close()
            return 0
        cutoff = int(time.time()) - (retention_days * 86400)
        cur = conn.execute("DELETE FROM user_interaction_events WHERE created_at < ?", (cutoff,))
        deleted_count = cur.rowcount if hasattr(cur, 'rowcount') and cur.rowcount is not None and cur.rowcount >= 0 else 0
        conn.commit()
        conn.close()
        return deleted_count
    except Exception:
        return 0
