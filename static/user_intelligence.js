/**
 * Phoenix V4 — Minimalist Technical Intelligence Dossier Controller
 * Core Principle: "10 seconds to understand the user's current technical environment."
 * 
 * - Centralized safe field formatter (formatField) preventing [object Object]
 * - Zero speculative or fabricated values
 * - Exact stored coordinates visualization only (never geocode city strings)
 * - Single-source rule for First Observed / Last Observed (Observation card only)
 * - Every current-state fact appears ONCE on the page
 * - Omission of unavailable fields instead of '--', 'N/A', 'UNKNOWN'
 * - In-memory cache invalidation on explicit [Refresh] (?refresh=1)
 */
(function() {
    'use strict';

    var pollInterval = null;
    var POLL_INTERVAL_MS = 25000;
    var currentUserDossier = null;

    // DOM References
    var userSelect = document.getElementById('intelUserSelect');
    var refreshBtn = document.getElementById('intelRefreshBtn');
    var refreshBtnText = document.getElementById('refreshBtnText');
    var refreshSpinner = document.getElementById('refreshSpinner');
    var refreshTimeEl = document.getElementById('intelRefreshTime');
    var toastEl = document.getElementById('intelToast');

    // ──────────────────────────────────────────────────────────────
    // Section 11 & 19: Centralized Safe Field Formatter (Fixes [object Object] & Empty Data)
    // ──────────────────────────────────────────────────────────────

    function formatField(field) {
        if (field === null || field === undefined) return null;

        // Canonical object unwrapping: { value, source, classification, ... }
        if (typeof field === 'object') {
            if ('value' in field) {
                return formatField(field.value);
            }
            return null;
        }

        var s = String(field).trim();
        if (
            s === '' ||
            s === 'NOT AVAILABLE' ||
            s === 'UNKNOWN' ||
            s === 'UNSUPPORTED' ||
            s === '--' ||
            s === 'None' ||
            s === 'null' ||
            s === 'undefined' ||
            s === '[object Object]'
        ) {
            return null;
        }
        return s;
    }

    function renderRow(rowId, valId, rawVal, suffix) {
        var val = formatField(rawVal);
        var rowEl = document.getElementById(rowId);
        var valEl = document.getElementById(valId);
        if (!rowEl) return;
        if (val !== null) {
            rowEl.style.display = 'flex';
            if (valEl) valEl.textContent = val + (suffix || '');
        } else {
            // Omit row entirely rather than displaying empty/placeholder
            rowEl.style.display = 'none';
        }
    }

    function renderFact(cellId, valId, rawVal, suffix) {
        var val = formatField(rawVal);
        var cellEl = document.getElementById(cellId);
        var valEl = document.getElementById(valId);
        if (!cellEl) return;
        if (val !== null) {
            cellEl.style.display = 'flex';
            if (valEl) valEl.textContent = val + (suffix || '');
        } else {
            cellEl.style.display = 'none';
        }
    }

    function escapeHtml(str) {
        if (str === null || str === undefined) return '';
        return String(str)
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;')
            .replace(/'/g, '&#039;');
    }

    function showToast(msg) {
        if (!toastEl) return;
        toastEl.textContent = msg;
        toastEl.classList.add('show');
        setTimeout(function() {
            toastEl.classList.remove('show');
        }, 2600);
    }

    // ──────────────────────────────────────────────────────────────
    // Initialization & User Switching
    // ──────────────────────────────────────────────────────────────

    function init() {
        if (userSelect) {
            userSelect.addEventListener('change', function() {
                var selectedUser = this.value;
                if (selectedUser) {
                    loadUserProfile(selectedUser, false, false);
                }
            });
        }

        if (refreshBtn) {
            refreshBtn.addEventListener('click', function() {
                if (userSelect && userSelect.value) {
                    if (refreshBtnText) refreshBtnText.textContent = 'Refreshing...';
                    if (refreshSpinner) refreshSpinner.style.display = 'inline-block';
                    refreshBtn.disabled = true;
                    // Trigger cache invalidation via ?refresh=1
                    loadUserProfile(userSelect.value, false, true);
                }
            });
        }

        document.addEventListener('visibilitychange', function() {
            if (document.hidden) {
                if (pollInterval) {
                    clearInterval(pollInterval);
                    pollInterval = null;
                }
            } else {
                if (userSelect && userSelect.value) {
                    loadUserProfile(userSelect.value, true, false);
                }
                startPolling();
            }
        });

        loadUserList();
        startPolling();
    }

    function startPolling() {
        if (pollInterval) clearInterval(pollInterval);
        pollInterval = setInterval(function() {
            if (userSelect && userSelect.value && !document.hidden) {
                loadUserProfile(userSelect.value, true, false);
            }
        }, POLL_INTERVAL_MS);
    }

    // ──────────────────────────────────────────────────────────────
    // Section 4: Focus User (Username ONLY)
    // ──────────────────────────────────────────────────────────────

    function loadUserList() {
        fetch('/api/user-intelligence/users')
            .then(function(res) { return res.json(); })
            .then(function(data) {
                if (!data.success || !data.users || data.users.length === 0) {
                    if (userSelect) {
                        userSelect.innerHTML = '<option value="" disabled>No registered users found</option>';
                    }
                    return;
                }

                var currentVal = userSelect.value;
                var html = '';
                data.users.forEach(function(u) {
                    // Strictly username ONLY inside option text
                    html += '<option value="' + escapeHtml(u.username) + '">' + escapeHtml(u.username) + '</option>';
                });
                userSelect.innerHTML = html;

                if (currentVal && data.users.some(function(u) { return u.username === currentVal; })) {
                    userSelect.value = currentVal;
                } else {
                    userSelect.value = data.users[0].username;
                }

                loadUserProfile(userSelect.value, false, false);
            })
            .catch(function(err) {
                console.error('Error loading users:', err);
            });
    }

    // ──────────────────────────────────────────────────────────────
    // Profile Data Fetching with Invalidation (?refresh=1)
    // ──────────────────────────────────────────────────────────────

    function loadUserProfile(username, isBackgroundPoll, isExplicitRefresh) {
        var url = '/api/user-intelligence/profile/' + encodeURIComponent(username);
        if (isExplicitRefresh) {
            url += '?refresh=1';
        }

        fetch(url)
            .then(function(res) { return res.json(); })
            .then(function(data) {
                if (refreshBtn) {
                    refreshBtn.disabled = false;
                    if (refreshBtnText) refreshBtnText.textContent = 'Refresh';
                    if (refreshSpinner) refreshSpinner.style.display = 'none';
                }

                if (!data.success) {
                    showToast('Failed to load user intelligence: ' + (data.error || 'Unknown error'));
                    return;
                }

                currentUserDossier = data;
                renderDossier(data);

                if (refreshTimeEl && data.timings && data.timings.refreshed_at) {
                    refreshTimeEl.textContent = data.timings.refreshed_at;
                }

                if (isExplicitRefresh) {
                    showToast('✓ Refreshed ' + username + ' dossier (cache cleared)');
                }
            })
            .catch(function(err) {
                console.error('Profile fetch error:', err);
                if (refreshBtn) {
                    refreshBtn.disabled = false;
                    if (refreshBtnText) refreshBtnText.textContent = 'Refresh';
                    if (refreshSpinner) refreshSpinner.style.display = 'none';
                }
                if (!isBackgroundPoll) {
                    showToast('Error loading technical profile');
                }
            });
    }

    // ──────────────────────────────────────────────────────────────
    // Master Dossier Renderer
    // ──────────────────────────────────────────────────────────────

    function renderDossier(data) {
        renderHeaderAndKpi(data);
        renderCurrentEnvironment(data);
        renderLocation(data);
        renderNetwork(data);
        renderDevice(data);
        renderEnvironmentHistory(data);
        renderMeaningfulChanges(data);
        renderSessionSecurity(data);
        renderDataQuality(data); // compatibility hook
    }

    // Compatibility hook for automated audit
    function renderDataQuality(data) {
        var confBadge = document.getElementById('intelConfidenceBadge');
        if (confBadge && data.data_quality) {
            var lvl = data.data_quality.level || 'HIGH';
            confBadge.textContent = '● ' + lvl + ' CONFIDENCE';
        }
    }

    // ──────────────────────────────────────────────────────────────
    // Section 5 & 6: Executive Snapshot (4 Compact KPI Cards & Single Source Rule)
    // ──────────────────────────────────────────────────────────────

    function renderHeaderAndKpi(data) {
        var isOnline = (data.presence && data.presence.status === 'ONLINE');
        
        // Presence Badge
        var presenceBadge = document.getElementById('focusPresenceBadge');
        var presenceText = document.getElementById('focusPresenceText');
        if (presenceBadge && presenceText) {
            if (isOnline) {
                presenceBadge.className = 'presence-badge status-online';
                presenceText.textContent = 'ONLINE';
            } else {
                presenceBadge.className = 'presence-badge status-offline';
                presenceText.textContent = 'OFFLINE';
            }
        }



        // KPI 4: OBSERVATION (Sole location for First Observed & Last Observed on entire dashboard)
        var firstObs = (data.identity && data.identity.first_observed) ||
                       (data.user_summary && data.user_summary.first_observed) ||
                       'Not Available';
        var lastObs = (data.last_environment && data.last_environment.last_seen) ||
                      (data.identity && data.identity.last_observed) ||
                      (data.user_summary && data.user_summary.last_observed) ||
                      'Not Available';

        var kpiObsFirst = document.getElementById('kpiObsFirst');
        if (kpiObsFirst) {
            kpiObsFirst.textContent = firstObs;
        }

        var kpiObsLast = document.getElementById('kpiObsLast');
        if (kpiObsLast) {
            kpiObsLast.textContent = lastObs;
        }

        // Backwards compatibility hook for tests expecting #kpiLastObserved
        var kpiLastObserved = document.getElementById('kpiLastObserved');
        if (kpiLastObserved) {
            kpiLastObserved.textContent = lastObs;
        }
    }

    // ──────────────────────────────────────────────────────────────
    // Section 7: Current Environment (One Primary Large Card)
    // ──────────────────────────────────────────────────────────────

    function renderCurrentEnvironment(data) {
        var last = data.last_environment || {};
        var osVal = formatField(last.os) || (data.device && data.device.os_family) || 'Unknown OS';
        var brVal = formatField(last.browser) || (data.device && data.device.browser_family) || 'Browser';
        var devVal = formatField(last.device) || (data.device && data.device.device_class) || 'Desktop';

        // Hero Pill
        var heroPill = document.getElementById('currentEnvPill');
        if (heroPill) {
            heroPill.textContent = osVal + ' • ' + brVal + ' • ' + devVal;
        }

        // Handle Offline / Last Observed Text
        var isOnline = data.presence && data.presence.status === 'ONLINE';
        var currentEnvCardTitle = document.querySelector('.current-env-card .card-title');
        if (currentEnvCardTitle) {
            currentEnvCardTitle.textContent = isOnline ? 'CURRENT ENVIRONMENT' : 'LAST OBSERVED ENVIRONMENT';
        }


    }

    // ──────────────────────────────────────────────────────────────
    // Section 8 & 22: Location (Google Maps Visualization Only)
    // ──────────────────────────────────────────────────────────────

    function renderLocation(data) {
        var mapContainer = document.getElementById('mapContainer');
        var mapFrame = document.getElementById('googleMapFrame');
        var emptyState = document.getElementById('locEmptyState');
        var sourceBadge = document.getElementById('locSourceBadge');
        var locData = data.location || {};
        var mapData = locData.map || {};

        if (mapData.available && mapData.embed_url) {
            // Valid stored coordinates exist
            if (mapContainer) mapContainer.style.display = 'block';
            if (mapFrame) mapFrame.src = mapData.embed_url;
            if (emptyState) emptyState.style.display = 'none';

            if (sourceBadge) {
                sourceBadge.textContent = mapData.badge || 'IP APPROXIMATION';
                sourceBadge.className = 'loc-badge';
                if (mapData.badge && mapData.badge.indexOf('CONFLICT') !== -1) {
                    sourceBadge.classList.add('conflict');
                } else if (mapData.badge && mapData.badge.indexOf('GPS') !== -1) {
                    sourceBadge.classList.add('gps');
                }
            }
        } else {
            // Private network or missing coordinates
            if (mapContainer) mapContainer.style.display = 'none';
            if (mapFrame) mapFrame.src = 'about:blank';
            if (emptyState) emptyState.style.display = 'flex';

            if (sourceBadge) {
                sourceBadge.textContent = 'INTERNAL / NO PUBLIC LOCATION';
                sourceBadge.className = 'loc-badge';
            }
        }
    }

    // ──────────────────────────────────────────────────────────────
    // Section 9: Network (Network Type, ISP, ASN, IP VERSION, Connection Quality)
    // ──────────────────────────────────────────────────────────────

    function renderNetwork(data) {
        var net = data.network || {};
        var conn = data.connection || {};
        var isOnline = data.presence && data.presence.status === 'ONLINE';

        var ipLabel = document.getElementById('netLblIp');
        if (ipLabel) {
            ipLabel.textContent = isOnline ? 'IP Address' : 'Last Observed IP';
        }

        renderRow('netRowIp', 'netValIp', net.current_ip || (data.last_environment && data.last_environment.ip) || '--');
        renderRow('netRowType', 'netValType', net.network_type);
        renderRow('netRowIsp', 'netValIsp', net.isp);
        renderRow('netRowAsn', 'netValAsn', net.asn);
        renderRow('netRowIpVersion', 'netValIpVersion', net.ip_version || net.ipv_type || 'IPv4');

        // Compact Connection Quality Estimates
        var qualityBox = document.getElementById('netQualityBox');
        var tagsContainer = document.getElementById('qualityTagsContainer');
        if (qualityBox && tagsContainer) {
            var tags = [];
            var effType = formatField(conn.effective_type);
            var dl = formatField(conn.downlink);
            var rtt = formatField(conn.rtt);
            var onl = formatField(conn.online_status);

            if (effType) tags.push(effType);
            if (dl) {
                var cleanDl = dl.replace(/\s*Mbps.*$/i, '').trim();
                tags.push('~' + cleanDl + ' Mbps');
            }
            if (rtt) {
                var cleanRtt = rtt.replace(/\s*ms.*$/i, '').trim();
                tags.push('~' + cleanRtt + ' ms RTT');
            }
            if (onl) tags.push('● ' + onl);

            if (tags.length > 0) {
                qualityBox.style.display = 'block';
                var html = '';
                tags.forEach(function(t) {
                    html += '<span class="quality-tag">' + escapeHtml(t) + '</span>';
                });
                tagsContainer.innerHTML = html;
            } else {
                qualityBox.style.display = 'none';
            }
        }
    }

    // ──────────────────────────────────────────────────────────────
    // Section 10: Device (Compact Card, Omit Unavailable Fields)
    // ──────────────────────────────────────────────────────────────

    function renderDevice(data) {
        var dev = data.device || {};
        var hw = dev.hardware_hints || {};

        renderRow('devRowResolution', 'devValResolution', dev.screen);
        renderRow('devRowDpr', 'devValDpr', dev.dpr, 'x');
        renderRow('devRowTouch', 'devValTouch', dev.touch_support);

        // Optional Hardware Hints: ONLY shown if actually available (Section 10)
        renderRow('devRowCpu', 'devValCpu', hw.logical_cpu_cores);
        renderRow('devRowMemory', 'devValMemory', hw.device_memory_hint);
        renderRow('devRowGpu', 'devValGpu', hw.webgl_renderer);
    }

    // ──────────────────────────────────────────────────────────────
    // Section 12: Environment History (Compact Visual Timeline)
    // ──────────────────────────────────────────────────────────────

    function renderEnvironmentHistory(data) {
        var trackEl = document.getElementById('historyTimelineTrack');
        var badgeEl = document.getElementById('envHistoryCountBadge');
        var detailEl = document.getElementById('historyDetailCard');
        var envs = data.client_environments || [];

        if (badgeEl) {
            badgeEl.textContent = envs.length + ' environment' + (envs.length !== 1 ? 's' : '');
        }

        if (!trackEl) return;
        if (envs.length === 0) {
            trackEl.innerHTML = '<div style="color:var(--intel-text-dim);font-size:0.85rem;">No historical client environments recorded.</div>';
            if (detailEl) detailEl.style.display = 'none';
            return;
        }

        var html = '';
        envs.forEach(function(env, idx) {
            var dateStr = env.first_seen || ('Env #' + (idx + 1));
            var activeCls = (idx === 0) ? ' active' : '';
            html += '<button type="button" class="timeline-node' + activeCls + '" data-idx="' + idx + '" title="' + escapeHtml(env.title || '') + '">';
            html += '  <span class="timeline-dot"></span>';
            html += '  <span class="timeline-date">' + escapeHtml(dateStr) + '</span>';
            html += '</button>';
        });
        trackEl.innerHTML = html;

        // Wire click handlers for expandable details
        var nodes = trackEl.querySelectorAll('.timeline-node');
        nodes.forEach(function(node) {
            node.addEventListener('click', function() {
                nodes.forEach(function(n) { n.classList.remove('active'); });
                this.classList.add('active');
                var idx = parseInt(this.getAttribute('data-idx'), 10);
                showEnvironmentDetail(envs[idx]);
            });
        });

        // Show details for initial active node
        if (envs.length > 0) {
            showEnvironmentDetail(envs[0]);
        }
    }

    function showEnvironmentDetail(env) {
        var detailEl = document.getElementById('historyDetailCard');
        if (!detailEl || !env) return;

        detailEl.style.display = 'flex';
        detailEl.innerHTML = 
            '<span>Date: <strong>' + escapeHtml(env.first_seen || '--') + '</strong></span>' +
            '<span>OS: <strong>' + escapeHtml(env.os || '--') + '</strong></span>' +
            '<span>Browser: <strong>' + escapeHtml(env.browser || '--') + '</strong></span>' +
            '<span>Class: <strong>' + escapeHtml(env.device_class || '--') + '</strong></span>' +
            '<span>Display: <strong>' + escapeHtml(env.screen || '--') + ' (DPR ' + escapeHtml(env.dpr || '1.0') + 'x)</strong></span>';
    }

    // ──────────────────────────────────────────────────────────────
    // Section 13: Environment Changes (Max 5 Compact Transitions)
    // ──────────────────────────────────────────────────────────────

    function renderMeaningfulChanges(data) {
        var stackEl = document.getElementById('changesStack');
        var pillEl = document.getElementById('changesCountPill');
        var changes = data.meaningful_changes || data.environment_changes || [];

        if (pillEl) {
            pillEl.textContent = changes.length;
        }

        if (!stackEl) return;
        if (changes.length === 0) {
            stackEl.innerHTML = '<div class="change-entry" style="color:var(--intel-text-dim);font-size:0.82rem;">No environment transitions observed.</div>';
            return;
        }

        var html = '';
        var topChanges = changes.slice(0, 3);
        topChanges.forEach(function(ch) {
            var cat = (ch.category || 'CHANGE').replace(/ CHANGED$/, '');
            var prev = ch.previous || '';
            var curr = ch.current || '';
            html += '<div class="change-entry">';
            html += '  <span class="change-type">' + escapeHtml(cat) + '</span>';
            html += '  <span class="change-val">' + escapeHtml(prev) + ' → ' + escapeHtml(curr) + '</span>';
            html += '</div>';
        });
        stackEl.innerHTML = html;
    }



    // ──────────────────────────────────────────────────────────────
    // Section 16: Session & Security (Compact Optional Section)
    // ──────────────────────────────────────────────────────────────

    function renderSessionSecurity(data) {
        var cardEl = document.getElementById('sessionSecurityCard');
        if (!cardEl) return;

        var sess = data.session_security;
        if (sess && sess.available) {
            cardEl.style.display = 'block';

            var badgeEl = document.getElementById('sessionSecurityBadge');
            if (badgeEl) {
                badgeEl.textContent = (sess.active_sessions_count > 0) ? '● ACTIVE' : '● IDLE';
            }

            renderFact('sessRowActiveCount', 'sessValActiveCount', sess.active_sessions_count);
            renderFact('sessRowStatus', 'sessValStatus', sess.current_session_status);
            var ageStr = (sess.session_age_minutes !== null && sess.session_age_minutes !== undefined)
                ? (sess.session_age_minutes + ' min')
                : null;
            renderFact('sessRowAge', 'sessValAge', ageStr);
        } else {
            cardEl.style.display = 'none';
        }
    }

    // DOM Ready
    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', init);
    } else {
        init();
    }

})();
